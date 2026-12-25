# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Links for a running app: a FIFO from the host into the jail, and the relay inside the jail that reads it.

An app granted URL `schemes` runs under a small supervisor, written in Python and run inside the jail by the system
interpreter (like linger.py). It starts the app as its child and reads one link per line from a FIFO. For each link it
starts `AppRun LINK` in the jail, so the app's own single-instance handover finds the running instance (a second jail
could not: every jail has its own pid namespace). Why: docs/decisions/desktop/url-handlers.md.

The FIFO is a node in appjail's private run directory and only that node is bound into the jail, so the app never sees a
directory it could swap. The launcher holds the FIFO open for the whole launch: a client that can open it for writing
knows an appjail launch is alive, a link written while the app starts waits in the pipe, and a FIFO left by a launcher
that was killed has no reader and is replaced. A line is at most LINE_MAX bytes, which a pipe writes atomically.
"""

import contextlib
import errno
import fcntl
import os
import stat
import time

from . import grants, store
from .errors import RunError
from .valid import ManifestError

PYTHON = "/usr/bin/python3"
JAIL_FIFO = "/run/appjail-link"
JAIL_APPRUN = "/app/AppRun"
LINE_MAX = grants.MAX_LINK_BYTES + 1  # the link and its newline; PIPE_BUF is 4096 on Linux
HELPERS_BURST = 50  # helpers the relay starts at once, from idle
HELPERS_PER_SECOND = 20  # and, once those are used, how many more a second
LOCK_WAIT = 5.0  # seconds to wait for the lock on the link queues' directory, held for a few system calls at a time
STARTING_WAIT = 30.0  # seconds a link waits for a launch that holds the FIFO but has not finished starting

RELAY = ('''\
import os, signal, subprocess, sys, threading, time

fifo, helper, schemes = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
cmd = sys.argv[4:]
MAX, SETTLE, RATE, BURST = @MAX@, 1.0, @RATE@, @BURST@
fd = os.open(fifo, os.O_RDWR)
app = subprocess.Popen(cmd)
born = time.monotonic()
for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(sig, lambda n, _f: app.poll() is None and app.send_signal(n))

def good(link):
    scheme, colon, _ = link.partition(":")
    return (colon and 0 < len(link.encode("utf-8", "surrogateescape")) <= MAX and scheme.lower() in schemes
            and not any(ord(c) < 32 or ord(c) == 127 for c in link))

tokens, stamp = float(BURST), time.monotonic()

def take():
    """Wait for permission to start one more helper: at most BURST at once, then RATE a second. While it waits the relay reads
    nothing, so the pipe fills and the sender is told the queue is full, instead of the jail filling with processes."""
    global tokens, stamp
    while True:
        now = time.monotonic()
        tokens, stamp = min(float(BURST), tokens + (now - stamp) * RATE), now
        if tokens >= 1:
            tokens -= 1
            return
        time.sleep((1 - tokens) / RATE)

def deliver(link):
    """Start the app's handover for one link. A limit of the jail (tasks_max, a full process table) can refuse the fork: wait
    for the helpers that run to finish and try again, for a while, instead of ending the relay."""
    for _ in range(60):
        try:
            p = subprocess.Popen([helper, link], stdin=subprocess.DEVNULL)
        except OSError:
            time.sleep(0.25)
            continue
        try:
            threading.Thread(target=p.wait, daemon=True).start()
        except RuntimeError:  # no task left for a thread: reap it here, which also holds the next link back
            p.wait()
        return
    print("appjail: a link could not be delivered: no process could be started", file=sys.stderr)

def serve():
    buf, rest_of_long = b"", False
    while True:
        data = os.read(fd, 65536)
        if not data:
            return
        buf += data
        while b"\\n" in buf:
            line, _, buf = buf.partition(b"\\n")
            if rest_of_long:  # the end of a line already refused as too long, not a link of its own
                rest_of_long = False
                continue
            link = line.decode("utf-8", "surrogateescape")  # the bytes open accepted, given to the app as they are
            if len(line) > MAX or not good(link):
                print("appjail: a link was refused", file=sys.stderr)
                continue
            time.sleep(max(0.0, born + SETTLE - time.monotonic()))
            take()
            deliver(link)
        if len(buf) > MAX:
            if not rest_of_long:
                print("appjail: a link was refused", file=sys.stderr)
            buf, rest_of_long = b"", True

threading.Thread(target=serve, daemon=True).start()
code = app.wait()
sys.exit(code if code >= 0 else 128 - code)
'''.replace("@MAX@", str(grants.MAX_LINK_BYTES))
         .replace("@RATE@", str(HELPERS_PER_SECOND)).replace("@BURST@", str(HELPERS_BURST)))


def wrap(command, schemes):
    """The command run under the relay, which reads JAIL_FIFO and checks each link against `schemes` again."""
    if not os.access(PYTHON, os.X_OK):
        raise RunError("URL schemes need python3 in /usr/bin")
    return [PYTHON, "-I", "-c", RELAY, JAIL_FIFO, JAIL_APPRUN, ",".join(schemes), *command]


def fifo_path(name):
    return store.data_dir() / "run" / f"{name}.link"


def _reader_alive(path):
    """Whether something has the FIFO open for reading (a write end can be opened only then); None if there is no FIFO."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as e:
        if e.errno == errno.ENXIO:
            return False
        raise
    os.close(fd)
    return True


@contextlib.contextmanager
def _dir_lock(path):
    """The lock on the FIFO's directory that setup and removal take, so neither runs in the middle of the other. Each
    holds it for a few system calls: one that waits LOCK_WAIT for it meets a stopped process, and gets TimeoutError."""
    lock = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"the link queues in {path.parent} are locked by a process that does not finish") from None
                time.sleep(0.02)
        yield
    finally:
        os.close(lock)


def _acquire(path, starting):
    """The open FIFO of a new launch (read-write: a launch is its own reader), or None when another launch holds one. Setup
    runs under a lock on the directory, so two launches starting together cannot replace each other's FIFO between the
    `mkfifo` and the open. starting: mark the launch as starting before the FIFO has a reader, so no sender sees it
    otherwise."""
    store.make_private(path.parent)
    try:
        with _dir_lock(path):
            for _ in range(2):
                alive = _reader_alive(path)
                if alive:
                    return None
                if alive is False:
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(path)
                try:
                    os.mkfifo(path, 0o600)
                    break
                except FileExistsError:
                    continue
            else:
                return None
            if starting:
                store.atomic_write(_starting_path(path), "", mode=0o600)
            else:  # the mark of a launch that held the name before and was killed while it started
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(_starting_path(path))
            return os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    except TimeoutError as e:
        raise RunError(str(e)) from None


def _starting_path(path):
    return path.with_suffix(".starting")


def mark_ready(name):
    """The launch holding the app's FIFO has passed its startup checks: from now on links are handed to it. Before, a
    sender waits (see send), so a link is never acknowledged by a launch that then fails to start. The mark is of a
    launch still starting (not of one that is ready), so a launch of an older appjail, which makes none, counts as ready."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(_starting_path(fifo_path(name)))


@contextlib.contextmanager
def serving(name, ready=True):
    """Create the app's link FIFO and hold it open until the launch ends; yields its path, or None when another launch of
    the app already holds one (that launch's relay serves the links). A FIFO nobody reads, left by a killed launcher, is
    replaced. ready=False: the FIFO only reserves the name (a second launch finds it taken) until mark_ready."""
    path = fifo_path(name)
    fd = _acquire(path, starting=not ready)
    if fd is None:
        yield None
        return
    try:
        yield path
    finally:
        mine = os.fstat(fd)
        try:
            # under the setup lock, and only while the name is still this launch's FIFO: once it is closed, another
            # launch may replace it, and that one's FIFO must not be removed by name
            with _dir_lock(path):
                os.close(fd)
                fd = None
                with contextlib.suppress(FileNotFoundError):
                    now = os.stat(path, follow_symlinks=False)
                    if (now.st_dev, now.st_ino) == (mine.st_dev, mine.st_ino):
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(_starting_path(path))
                        os.unlink(path)
        except (FileNotFoundError, TimeoutError):
            pass  # the directory is gone, or locked by a stopped process: a FIFO left behind is replaced by the next launch
        finally:
            if fd is not None:
                os.close(fd)


def send(name, links, wait=STARTING_WAIT, schemes=None):
    """Write each link to the running app's FIFO. False when no launch of the app is running (or it ended before the first
    link); RunError when it is but cannot take the link. A launch still starting (its FIFO not yet marked ready) is waited
    for, `wait` seconds at most: if it fails to start, the result is False and the caller starts the app with the links.
    schemes(): the schemes granted now, asked again after such a wait: one revoked meanwhile is refused."""
    path = fifo_path(name)
    deadline = time.monotonic() + wait
    waited = False
    while True:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
        except FileNotFoundError:
            return False
        except OSError as e:
            if e.errno == errno.ENXIO:
                return False
            raise RunError(f"cannot reach the running {name}: {e.strerror}") from e
        info = os.fstat(fd)
        if not stat.S_ISFIFO(info.st_mode) or info.st_uid != os.getuid():
            os.close(fd)
            raise RunError(f"{path} is not the link queue of {name}")
        if not os.path.lexists(_starting_path(path)):
            break
        os.close(fd)
        if time.monotonic() >= deadline:
            raise RunError(f"{name} is still starting; open the link again once it is up")
        waited = True
        time.sleep(0.1)
    try:
        if waited and schemes:
            granted = schemes()
            for link in links:
                try:
                    grants.check_link(link, granted)
                except ManifestError as e:
                    raise RunError(f"refused link: {e}") from e
        for sent, link in enumerate(links):
            try:
                data = link.encode("utf-8", "surrogateescape") + b"\n"
            except UnicodeEncodeError:
                raise RunError("the link is not valid text") from None
            if len(data) > LINE_MAX:
                raise RunError("the link is too long")
            try:
                os.write(fd, data)
            except BlockingIOError:
                raise RunError(f"{name} is not taking links (its queue is full)") from None
            except BrokenPipeError:  # the launch ended between the open and the write: nothing reads any more
                if not sent:
                    return False  # nothing was delivered, so the caller can start the app with the links
                raise RunError(f"{name} ended before it took every link") from None
    finally:
        os.close(fd)
    return True
