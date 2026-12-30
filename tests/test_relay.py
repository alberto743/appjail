# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The link relay: the host FIFO, the supervisor that reads it, and a single-instance app in a real jail."""

import contextlib
import errno
import os
import signal
import subprocess
import sys
import threading
import time
import types

import pytest

from appjail import jail, relay, runtimejail, seccomp
from appjail.errors import RunError

from .helpers import build, integration, wait_for


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("APPJAIL_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


# -- the host side ---------------------------------------------------------------------


def test_nothing_runs_means_no_delivery(data):
    assert relay.send("app", ["gemini://x/"]) is False


def test_a_launch_holds_a_fifo_that_clients_can_write_to_and_removes_it(data):
    with relay.serving("app") as path:
        assert path == relay.fifo_path("app") and path.parent.stat().st_mode & 0o777 == 0o700
        assert relay.send("app", ["gemini://x/a b", "gemini://x/2"]) is True
        assert os.read(os.open(path, os.O_RDONLY | os.O_NONBLOCK), 100) == b"gemini://x/a b\ngemini://x/2\n"
    assert not path.exists() and relay.send("app", ["gemini://x/"]) is False


def test_a_second_launch_does_not_take_over_a_live_fifo(data):
    with relay.serving("app") as first, relay.serving("app") as second:
        assert first is not None and second is None
        assert relay.fifo_path("app").exists()
    assert not relay.fifo_path("app").exists()


def test_a_launch_ending_does_not_remove_the_fifo_of_the_launch_after_it(data):
    """The next launch can replace the FIFO between this one's close and its removal: that FIFO is not this one's."""
    path = relay.fifo_path("app")
    with relay.serving("app"):
        path.unlink()
        os.mkfifo(path, 0o600)  # what a launch that replaced it has
        theirs = path.stat().st_ino
    assert path.exists() and path.stat().st_ino == theirs


def test_a_fifo_nobody_reads_is_stale_and_replaced(data):
    path = relay.fifo_path("app")
    path.parent.mkdir(parents=True)
    os.mkfifo(path)
    assert relay.send("app", ["gemini://x/"]) is False
    with relay.serving("app") as got:
        assert got == path and relay.send("app", ["gemini://x/"]) is True


def test_something_that_is_not_a_fifo_is_never_written_to(data):
    path = relay.fifo_path("app")
    path.parent.mkdir(parents=True)
    path.write_text("x")
    with pytest.raises(RunError):
        relay.send("app", ["gemini://x/"])
    assert path.read_text() == "x"


def test_a_full_queue_is_reported(data):
    with relay.serving("app"), pytest.raises(RunError, match="queue is full"):
        for _ in range(100):
            relay.send("app", ["gemini://x/" + "a" * 3900])


@pytest.fixture
def waiting(monkeypatch):
    """Set once a sender has found a launch that is starting and waits for it."""
    event = threading.Event()

    def sleep(seconds):
        event.set()
        time.sleep(seconds)
    monkeypatch.setattr(relay, "time", types.SimpleNamespace(monotonic=time.monotonic, sleep=sleep))
    return event


def test_a_link_waits_for_a_starting_launch_and_goes_to_it_once_it_is_ready(data, waiting):
    """A launch reserves the FIFO before its helpers start: a link is handed over only once it is marked ready."""
    got = []

    def queued(path):
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            return os.read(fd, 100)
        except BlockingIOError:  # empty, with the launch's own descriptor as a writer
            return b""
        finally:
            os.close(fd)
    with relay.serving("app", ready=False) as path:
        sender = threading.Thread(target=lambda: got.append(relay.send("app", ["gemini://x/"], wait=10)))
        sender.start()
        assert waiting.wait(10)
        assert not got and queued(path) == b"", "handed over too early"
        relay.mark_ready("app")
        sender.join(10)
        assert got == [True]
        assert queued(path) == b"gemini://x/\n"
    assert not relay.fifo_path("app").exists() and not relay.fifo_path("app").with_suffix(".starting").exists()


def test_a_launch_that_fails_to_start_returns_the_link_to_its_sender(data, waiting):
    """If the reserving launch ends before it is ready, the sender gets False and starts the app with the link."""
    got = []
    with relay.serving("app", ready=False):
        sender = threading.Thread(target=lambda: got.append(relay.send("app", ["gemini://x/"], wait=10)))
        sender.start()
        assert waiting.wait(10)
    sender.join(10)
    assert got == [False]


@pytest.mark.parametrize("starts", [True, False])
@pytest.mark.parametrize("changed", [True, False])
def test_what_the_sender_checked_is_checked_again_after_a_wait(data, monkeypatch, starts, changed):
    """Whether the launch it waited for starts or fails: either way the sender acts on what it knew before."""
    asked = []

    def recheck():
        asked.append(1)
        if changed:
            raise RunError("app was changed")
    holder = relay.serving("app", ready=False)
    path = holder.__enter__()

    def meanwhile(_seconds):  # the sender saw the starting mark, and waits
        if starts:
            relay.mark_ready("app")
        else:
            holder.__exit__(None, None, None)
    monkeypatch.setattr(relay, "time", types.SimpleNamespace(monotonic=time.monotonic, sleep=meanwhile))
    try:
        if changed:
            with pytest.raises(RunError, match="was changed"):
                relay.send("app", ["gemini://x/"], wait=10, recheck=recheck)
        else:
            assert relay.send("app", ["gemini://x/"], wait=10, recheck=recheck) is starts
        assert asked == [1]
        if starts:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                if changed:
                    with pytest.raises(BlockingIOError):
                        os.read(fd, 100)
                else:
                    assert os.read(fd, 100) == b"gemini://x/\n"
            finally:
                os.close(fd)
    finally:
        if starts:
            holder.__exit__(None, None, None)


def test_a_launch_that_stays_unready_is_reported_after_the_wait(data):
    with relay.serving("app", ready=False), pytest.raises(RunError, match="still starting"):
        relay.send("app", ["gemini://x/"], wait=0.3)


def test_a_mark_left_by_a_launch_killed_while_starting_does_not_hold_up_the_next_one(data):
    path = relay.fifo_path("app")
    path.parent.mkdir(parents=True)
    os.mkfifo(path)
    path.with_suffix(".starting").write_text("")  # left behind with the FIFO nobody reads
    assert relay.send("app", ["gemini://x/"], wait=0.3) is False  # nobody reads: not running, not starting
    with relay.serving("app"):
        assert relay.send("app", ["gemini://x/"], wait=0.3) is True


def test_a_launch_of_an_older_appjail_without_a_mark_counts_as_ready(data):
    """An app started before an upgrade keeps its launcher, which makes no mark: links still reach it."""
    path = relay.fifo_path("app")
    path.parent.mkdir(parents=True, mode=0o700)
    os.mkfifo(path, 0o600)
    held = os.open(path, os.O_RDWR)  # the older launcher holds it, as launches always did
    try:
        assert relay.send("app", ["gemini://x/"], wait=0.3) is True
    finally:
        os.close(held)


def test_a_stuck_directory_lock_fails_setup_and_cleanup_still_closes(data, monkeypatch):
    import fcntl
    monkeypatch.setattr(relay, "LOCK_WAIT", 0.2)
    path = relay.fifo_path("app")
    path.parent.mkdir(parents=True, mode=0o700)
    holder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)  # a process stopped while it held the lock
        with pytest.raises(RunError, match="does not finish"), relay.serving("app"):
            pass
        fcntl.flock(holder, fcntl.LOCK_UN)
        before = set(os.listdir("/proc/self/fd"))
        with relay.serving("app") as fifo:
            fcntl.flock(holder, fcntl.LOCK_EX)  # stuck again by the time the launch ends
        assert set(os.listdir("/proc/self/fd")) <= before, "the launch's FIFO descriptor stayed open"
        assert fifo.exists()  # left for the next launch, which replaces a FIFO nobody reads
    finally:
        os.close(holder)


# -- the supervisor (run here with plain python; the jail test below runs it for real) --------------------------------


HELPER = "#!/bin/sh\nprintf '%s\\n' \"$1\" >> \"$LOG\"\n"


@pytest.fixture
def start(tmp_path):
    """Start a supervisor; what it started is stopped at the end, also when the test fails."""
    procs = []

    def start(schemes, command, helper=None):
        proc, fifo = _start(tmp_path, schemes, command, helper)
        procs.append(proc)
        return proc, fifo
    yield start
    for proc in procs:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=10)
        proc.stderr.close()


def _start(tmp_path, schemes, command, helper=None):
    helper = helper or tmp_path / "helper.sh"
    if not helper.exists():
        helper.write_text(HELPER)
        helper.chmod(0o755)
    fifo = tmp_path / "fifo"
    if not fifo.exists():
        os.mkfifo(fifo)
    argv = [sys.executable, "-I", "-c", relay.RELAY, str(fifo), str(helper), ",".join(schemes), *command]
    proc = subprocess.Popen(argv, env={"LOG": str(tmp_path / "log"), "PATH": "/usr/bin:/bin"}, stderr=subprocess.PIPE,
                            start_new_session=True)
    return proc, fifo


def open_writer(fifo, timeout=10):
    """The FIFO's write end, once the supervisor has opened it for reading: a bounded wait, so a supervisor that
    died before opening it fails the test instead of blocking it."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            if e.errno != errno.ENXIO or time.monotonic() > deadline:  # ENXIO: no reader yet
                raise
            time.sleep(0.02)
            continue
        os.set_blocking(fd, True)
        return fd


def push(fifo, *lines):
    fd = open_writer(fifo)
    for line in lines:
        os.write(fd, line if isinstance(line, bytes) else line.encode() + b"\n")
    os.close(fd)


def test_the_supervisor_runs_the_helper_for_each_good_link_and_drops_the_rest(tmp_path, start):
    proc, fifo = start(["gemini"], ["/bin/sleep", "30"])
    link = 'GEMINI://x/a b?q="1"&z=%20'
    push(fifo, link, "gopher://x/", "gemini://x/\x01bad", b"\xff\xfe\n", "gemini://" + "a" * 4000, "gemini://x/second")
    log = tmp_path / "log"
    assert wait_for(lambda: log.exists() and len(log.read_text().splitlines()) == 2, 10)
    # one helper per link, each started without waiting for the last: under load the second may write first
    assert sorted(log.read_text().splitlines()) == sorted([link, "gemini://x/second"])
    proc.terminate()
    proc.wait(timeout=10)
    assert proc.stderr.read().count(b"refused") == 4


def test_a_link_reaches_the_app_with_the_bytes_open_accepted(tmp_path, start):
    """open accepts a link that is not UTF-8 (argv bytes): the relay must not replace the byte with U+FFFD."""
    proc, fifo = start(["gemini"], ["/bin/sleep", "30"])
    push(fifo, b"gemini://x/\xff\n")
    log = tmp_path / "log"
    assert wait_for(lambda: log.exists() and log.read_bytes(), 10)
    proc.terminate()
    proc.wait(timeout=10)
    assert log.read_bytes() == b"gemini://x/\xff\n"


def test_the_end_of_a_line_too_long_to_hold_is_not_read_as_a_link(tmp_path, start):
    proc, fifo = start(["gemini"], ["/bin/sleep", "30"])
    fd = open_writer(fifo)
    os.write(fd, b"x" * 5000)  # no newline: the relay drops what it holds
    time.sleep(0.5)
    os.write(fd, b"gemini://x/end-of-the-long-line\ngemini://x/next\n")
    os.close(fd)
    log = tmp_path / "log"
    assert wait_for(lambda: log.exists() and log.read_text(), 10)
    time.sleep(0.5)
    assert log.read_text().splitlines() == ["gemini://x/next"]
    proc.terminate()
    proc.wait(timeout=10)
    assert proc.stderr.read().count(b"refused") == 1


def test_the_supervisor_passes_the_exit_status_and_forwards_the_stop_signal(tmp_path, start):
    proc, _ = start(["gemini"], ["/bin/sh", "-c", "exit 7"])
    assert proc.wait(timeout=10) == 7
    proc, _ = start(["gemini"], ["/bin/sh", "-c", "trap 'exit 9' TERM; while :; do sleep 0.1; done"])
    time.sleep(0.5)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=10) == 9


def test_runtime_args_run_the_command_under_the_supervisor_with_the_fifo_bound_in(sandbox, runtime, data):
    kw = build(sandbox, runtime, schemes=("gemini", "gopher"))
    with relay.serving("app") as fifo:
        args = runtimejail.runtime_args(**kw, link_fifo=fifo)
    assert ("--bind", str(fifo), relay.JAIL_FIFO) in [tuple(args[i:i + 3]) for i in range(len(args))]
    assert args[args.index("--") + 1:] == [relay.PYTHON, "-I", "-c", relay.RELAY, relay.JAIL_FIFO, "/app/AppRun",
                                           "gemini,gopher", "/app/AppRun"]
    plain = runtimejail.runtime_args(**build(sandbox, runtime))
    assert plain[plain.index("--") + 1:] == ["/app/AppRun"] and relay.JAIL_FIFO not in plain


def test_the_supervisor_needs_python_in_the_jail(monkeypatch):
    monkeypatch.setattr(relay, "PYTHON", "/nonexistent/python3")
    with pytest.raises(RunError, match="python3"):
        relay.wrap(["/app/AppRun"], ("gemini",))


# -- a single-instance app in a real jail -----------------------------------------------------


# The first instance leaves a marker in the jail's /tmp and stays; a later process finds it and records its argument,
# as a single-instance app hands a link to the running one (it waits for the marker, so a slow machine changes nothing).
# Nothing else is shared between them.
SINGLE_INSTANCE = """#!/bin/sh
if [ -n "$1" ]; then
  while [ ! -e /tmp/running ]; do sleep 0.05; done
  echo "$1" >> /home/app/links.log
  exit 0
fi
while [ ! -e /home/app/go ]; do sleep 0.05; done
touch /tmp/running
echo started > /home/app/started
while [ ! -e /home/app/stop ]; do sleep 0.1; done
"""


@integration
def test_links_reach_the_running_app_through_the_relay(sandbox, runtime):
    kw = build(sandbox, runtime, schemes=("gemini",))
    (kw["root"] / "AppRun").write_text(SINGLE_INSTANCE)
    (kw["root"] / "AppRun").chmod(0o755)
    fd = seccomp.open_fd(kw["perms"].userns)
    result = {}
    try:
        with relay.serving("app") as fifo:
            argv = [jail.find_bwrap(), *runtimejail.runtime_args(**kw, seccomp_fd=fd, link_fifo=fifo)]
            thread = threading.Thread(target=lambda: result.update(proc=jail.supervise(argv, timeout=60, pass_fds=(fd,))))
            thread.start()
            assert relay.send("app", ["gemini://localhost/early"])  # queued while the app is still starting
            assert not (kw["home"] / "started").exists(), "the app was running before the early link was sent"
            (kw["home"] / "go").write_text("")  # what the app waits for: the early link always comes first
            assert wait_for(lambda: (kw["home"] / "started").exists(), 20)
            assert relay.send("app", ["gemini://localhost/a b?x=1&y=\"q\"", "gopher://localhost/refused"])
            log = kw["home"] / "links.log"
            assert wait_for(lambda: log.exists() and len(log.read_text().splitlines()) == 2, 20)
            (kw["home"] / "stop").write_text("")
            thread.join(30)
    finally:
        os.close(fd)
    assert result["proc"].returncode == 0, result["proc"].stderr
    assert sorted((kw["home"] / "links.log").read_text().splitlines()) == ['gemini://localhost/a b?x=1&y="q"', "gemini://localhost/early"]
    assert not relay.fifo_path("app").exists()
