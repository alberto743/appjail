# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Synthetic Wayland peers that exercise the filtering proxy (src/appjail/wlproxy.py and the C++ prototype,
native/wlfilter/): a server that speaks the wire protocol and can be told what to do, raw and protocol-aware clients,
and a launcher that runs a proxy implementation and measures it.

* `Server` answers wl_display.get_registry with its globals, wl_display.sync with done and delete_id, records every
  bind, and records every byte and file descriptor it receives (with the position in the stream it arrived at). Requests
  to an object from COMMAND_BASE up are commands (echo bytes and fds back, flood events, announce or remove a global,
  free an id with delete_id, post an error, hang up, stop reading for a while); requests to an object from SINK_BASE up
  are only recorded. It runs in a thread, or as a process: `python3 -m tests.wlsynth serve PATH GLOBALS_JSON`.
* `Peer` is a raw client: bytes and fds in and out, framing, round trips.
* `Protocol` and `WlClient` read the protocol XML and speak it to a real compositor: registry, shm buffers in a memfd
  pool, xdg_toplevel windows drawing frames, ids reused after delete_id, as libwayland does.
* `ProxyProcess` runs one implementation the way `run` does (listening socket, close pipe, ready fd) without the jail, or
  in it through `wayland.FilteringProxy`, and reads its CPU time, memory and open descriptors from /proc.
"""

import array
import collections
import contextlib
import json
import os
import select
import selectors
import socket
import struct
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from appjail import wayland, wlproxy

message, string = wlproxy.message, wlproxy.string
HEADER = struct.Struct("=II")
U32 = struct.Struct("=I")

COMMAND_BASE = 0x00100000  # requests to these objects are commands to the server
SINK_BASE = 0x00200000  # requests to these objects are only recorded
# command opcodes (requests on a command object) and the events they make
ECHO, FLOOD, ANNOUNCE, REMOVE, DELETE, ERROR, HANGUP, PAUSE = range(8)
FLOOD_EVENT = 9

NATIVE = ROOT / "native" / "wlfilter"
WLPROXY = ROOT / "src" / "appjail" / "wlproxy.py"


def u32(*values):
    return b"".join(U32.pack(v) for v in values)


def frames(data):
    """[(object, opcode, body)] of the whole messages in data (a trailing part is ignored)."""
    out, pos = [], 0
    while len(data) - pos >= 8:
        obj, word = HEADER.unpack_from(data, pos)
        size = word >> 16
        if size < 8 or len(data) - pos < size:
            break
        out.append((obj, word & 0xFFFF, bytes(data[pos + 8:pos + size])))
        pos += size
    return out


def parse_string(body, pos):
    n = U32.unpack_from(body, pos)[0]
    return body[pos + 4:pos + 4 + n - 1].decode(), pos + 4 + n + (-n % 4)


# -- requests the tests send ---------------------------------------------------------------------------------------------

def get_registry(new_id):
    return message(1, wlproxy.DISPLAY_GET_REGISTRY, u32(new_id))


def sync(new_id):
    return message(1, wlproxy.DISPLAY_SYNC, u32(new_id))


def bind(registry, name, interface, version, new_id):
    return message(registry, wlproxy.REGISTRY_BIND, u32(name) + string(interface) + u32(version, new_id))


def echo(obj, nfds, payload=b""):
    """The server sends back an event on obj with this payload and the next nfds descriptors it received."""
    return message(obj, ECHO, u32(nfds) + payload)


def flood(obj, count, size):
    """The server sends count events of size bytes on obj: (sequence number, zeros)."""
    return message(obj, FLOOD, u32(count, size))


def announce(obj, name, interface, version):
    return message(obj, ANNOUNCE, u32(name) + string(interface) + u32(version))


def remove(obj, name):
    return message(obj, REMOVE, u32(name))


def delete(obj, gone):
    """The server frees the id gone with wl_display.delete_id, as after a destructor."""
    return message(obj, DELETE, u32(gone))


def post_error(obj, code=7):
    return message(obj, ERROR, u32(code))


def hangup(obj):
    return message(obj, HANGUP)


def pause(obj, milliseconds):
    return message(obj, PAUSE, u32(milliseconds))


# -- the server ----------------------------------------------------------------------------------------------------------

class Conn:
    def __init__(self, sock, record):
        self.sock, self.record = sock, record
        self.buf = bytearray()
        self.received = bytearray()  # every byte, when recording
        self.count = 0  # bytes received
        self.messages = 0
        self.fd_marks = []  # (bytes received before the read that brought the descriptors, [inode, ...])
        self.pending_fds = collections.deque()
        self.registries = set()
        self.binds = []  # (name, interface, version, new id)
        self.out = collections.deque()  # [bytes, fds]
        self.paused_until = 0.0
        self.closing = False  # close once the output is written
        self.eof = False


class Server:
    """A Wayland server for tests: see the module's docstring. `globals_`: [(name, interface, version)]."""

    def __init__(self, path, globals_=(), record=True):
        self.path = str(path)
        self.globals = [tuple(g) for g in globals_]
        self.record = record
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(self.path)
        self.listener.listen(512)
        self.listener.setblocking(False)
        self.sel = selectors.DefaultSelector()
        self.sel.register(self.listener, selectors.EVENT_READ, None)
        self.wake_r, self.wake_w = os.pipe()
        self.sel.register(self.wake_r, selectors.EVENT_READ, "wake")
        self.conns = []  # every connection, in the order accepted
        self.lock = threading.RLock()  # wait()'s predicate may call conn()
        self.thread = None
        self.stopping = False
        self.serial = 0

    # running

    def start(self):
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.stopping = True
        os.write(self.wake_w, b"x")
        if self.thread:
            self.thread.join(10)
        for c in list(self.conns):
            self._close(c)
        self.listener.close()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.path)
        os.close(self.wake_r)
        os.close(self.wake_w)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    def serve(self):
        while not self.stopping:
            now = time.monotonic()
            # one already over counts too: it is woken below, and nothing else would end the select
            waits = [max(0.0, c.paused_until - now) for c in self.conns if not c.eof and c.paused_until]
            for key, mask in self.sel.select(min(waits) if waits else None):
                if key.data == "wake":
                    os.read(self.wake_r, 64)
                elif key.data is None:
                    self._accept()
                else:
                    conn = key.data
                    with self.lock:
                        if mask & selectors.EVENT_WRITE:
                            self._flush(conn)
                        if mask & selectors.EVENT_READ and not conn.eof:
                            self._read(conn)
                        self._watch(conn)
            with self.lock:
                for c in list(self.conns):
                    if not c.eof and c.paused_until and c.paused_until <= time.monotonic():
                        c.paused_until = 0.0
                        self._dispatch(c)  # what came in the same read as the pause
                        self._watch(c)

    def _accept(self):
        try:
            sock, _ = self.listener.accept()
        except BlockingIOError:
            return
        sock.setblocking(False)
        conn = Conn(sock, self.record)
        with self.lock:
            self.conns.append(conn)
            self.sel.register(sock, selectors.EVENT_READ, conn)

    def _watch(self, conn):
        if conn.eof:
            return
        # a pause that is over counts until its buffered requests are acted on: an end read before them would drop them
        events = (selectors.EVENT_READ if not conn.paused_until else 0) | (selectors.EVENT_WRITE if conn.out else 0)
        key = self.sel.get_map().get(conn.sock)
        if not events:
            if key:
                self.sel.unregister(conn.sock)
        elif not key:
            self.sel.register(conn.sock, events, conn)
        elif key.events != events:
            self.sel.modify(conn.sock, events, conn)

    def _close(self, conn):
        if conn.eof:
            return
        conn.eof = True
        with contextlib.suppress(KeyError, ValueError):
            self.sel.unregister(conn.sock)
        conn.sock.close()
        for fd in conn.pending_fds:
            os.close(fd)
        conn.pending_fds.clear()
        for _data, fds in conn.out:
            for fd in fds:
                os.close(fd)
        conn.out.clear()
        if not self.record:
            # A server that records keeps every connection for conn(index). One that does not (the benchmark's) must not
            # walk the closed ones on every wake-up: its cost per message would grow with the history of connections
            # and the implementation measured last would look the slowest.
            with contextlib.suppress(ValueError):
                self.conns.remove(conn)

    def _send(self, conn, data, fds=()):
        conn.out.append([data, list(fds)])

    def _flush(self, conn):
        while conn.out:
            data, fds = conn.out[0]
            anc = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds else []
            try:
                sent = conn.sock.sendmsg([data], anc)
            except BlockingIOError:
                return
            except OSError:
                self._close(conn)
                return
            for fd in fds:
                os.close(fd)
            conn.out[0][1] = []
            if sent < len(data):
                conn.out[0][0] = data[sent:]
                return
            conn.out.popleft()
        if conn.closing:
            self._close(conn)

    def _read(self, conn):
        try:
            data, anc, _flags, _ = conn.sock.recvmsg(65536, socket.CMSG_SPACE(253 * 4))
        except BlockingIOError:
            return
        except OSError:
            data, anc = b"", []
        fds = array.array("i")
        for level, kind, raw in anc:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                fds.frombytes(raw[:len(raw) - len(raw) % 4])
        if not data and not fds:
            self._close(conn)
            return
        if fds:  # where the read that brought them begins: they must come before the end of their message
            if conn.record:
                conn.fd_marks.append((conn.count, [os.fstat(fd).st_ino for fd in fds]))
            conn.pending_fds.extend(fds)
            while len(conn.pending_fds) > 512:
                os.close(conn.pending_fds.popleft())
        conn.count += len(data)
        if conn.record:
            conn.received += data
        conn.buf += data
        self._dispatch(conn)

    def _dispatch(self, conn):
        """Act on the whole messages in the buffer, up to one that ends or pauses the connection."""
        pos = 0
        while len(conn.buf) - pos >= 8:
            obj, word = HEADER.unpack_from(conn.buf, pos)
            size = word >> 16
            if size < 8 or len(conn.buf) - pos < size:
                break
            try:
                self._message(conn, obj, word & 0xFFFF, bytes(conn.buf[pos + 8:pos + size]))
            except (struct.error, ValueError, IndexError):  # a body that is not what its request holds: this client only
                self._close(conn)
            pos += size
            if conn.eof or conn.closing or conn.paused_until:
                break
        del conn.buf[:pos]
        if not conn.eof:
            self._flush(conn)

    def _message(self, conn, obj, op, body):
        conn.messages += 1
        if obj == 1 and op == wlproxy.DISPLAY_GET_REGISTRY:
            reg = U32.unpack_from(body)[0]
            conn.registries.add(reg)
            self._send(conn, b"".join(message(reg, wlproxy.REGISTRY_GLOBAL, u32(n) + string(i) + u32(v)) for n, i, v in self.globals))
        elif obj == 1 and op == wlproxy.DISPLAY_SYNC:
            cb = U32.unpack_from(body)[0]
            self.serial += 1
            self._send(conn, message(cb, 0, u32(self.serial)) + message(1, wlproxy.DISPLAY_DELETE_ID, u32(cb)))
        elif obj in conn.registries and op == wlproxy.REGISTRY_BIND:
            name = U32.unpack_from(body)[0]
            interface, pos = parse_string(body, 4)
            version, new = struct.unpack_from("=II", body, pos)
            conn.binds.append((name, interface, version, new))
        elif COMMAND_BASE <= obj < SINK_BASE:
            self._command(conn, obj, op, body)

    def _command(self, conn, obj, op, body):
        if op == ECHO:
            n = U32.unpack_from(body)[0]
            fds = [conn.pending_fds.popleft() for _ in range(min(n, len(conn.pending_fds)))]
            self._send(conn, message(obj, ECHO, body), fds)
        elif op == FLOOD:
            count, size = struct.unpack_from("=II", body)
            pad = bytes(max(0, size - 12))
            batch = []
            for seq in range(count):
                batch.append(message(obj, FLOOD_EVENT, u32(seq) + pad))
                if len(batch) == 64:
                    self._send(conn, b"".join(batch))
                    batch = []
            if batch:
                self._send(conn, b"".join(batch))
        elif op == ANNOUNCE:
            name = U32.unpack_from(body)[0]
            interface, pos = parse_string(body, 4)
            version = U32.unpack_from(body, pos)[0]
            self.globals.append((name, interface, version))
            for reg in sorted(conn.registries):
                self._send(conn, message(reg, wlproxy.REGISTRY_GLOBAL, u32(name) + string(interface) + u32(version)))
        elif op == REMOVE:
            name = U32.unpack_from(body)[0]
            self.globals = [g for g in self.globals if g[0] != name]
            for reg in sorted(conn.registries):
                self._send(conn, message(reg, wlproxy.REGISTRY_GLOBAL_REMOVE, u32(name)))
        elif op == DELETE:
            self._send(conn, message(1, wlproxy.DISPLAY_DELETE_ID, body[:4]))
        elif op == ERROR:
            code = U32.unpack_from(body)[0]
            self._send(conn, message(1, wlproxy.DISPLAY_ERROR, u32(obj, code) + string("synthetic error")))
            conn.closing = True
        elif op == HANGUP:
            self._close(conn)
        elif op == PAUSE:
            conn.paused_until = time.monotonic() + U32.unpack_from(body)[0] / 1000

    # what the tests read

    def conn(self, index=-1, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                if self.conns and (index < 0 and len(self.conns) >= -index or len(self.conns) > index):
                    return self.conns[index]
            time.sleep(0.01)
        raise TimeoutError("no such connection to the server")

    def wait(self, predicate, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                if predicate():
                    return True
            time.sleep(0.005)
        return False


def serve_main(path, globals_json):
    """`python3 -m tests.wlsynth serve PATH GLOBALS_JSON`: a server in its own process, until stdin closes."""
    server = Server(path, json.loads(globals_json), record=False).start()
    print("ready", flush=True)
    sys.stdin.read()
    server.stop()


# -- a raw client --------------------------------------------------------------------------------------------------------

class Peer:
    """A client socket: bytes and descriptors out, bytes and descriptors in (with the position they came at)."""

    def __init__(self, path, timeout=10.0):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(str(path))
        self.timeout = timeout
        self.inbuf = bytearray()  # not yet taken by take()
        self.count = 0  # bytes received
        self.fds = []  # (bytes received before the read that brought them, fd)
        self.eof = False
        self.last = []

    def close(self):
        for _pos, fd in self.fds:
            with contextlib.suppress(OSError):
                os.close(fd)
        self.fds = []
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def send(self, data, fds=(), chunks=None):
        """Send data, the descriptors with its first byte; chunks: sizes to cut it into (one sendmsg each)."""
        pieces = [data]
        if chunks:
            pieces, pos = [], 0
            for n in chunks:
                if pos >= len(data):
                    break
                pieces.append(data[pos:pos + n])
                pos += n
            if pos < len(data):
                pieces.append(data[pos:])
        for i, piece in enumerate(pieces):
            anc = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds and i == 0 else []
            sent = self.sock.sendmsg([piece], anc)
            if sent < len(piece):  # a socket with a timeout takes what fits
                self.sock.sendall(piece[sent:])

    def read(self, timeout=None):
        """One read; False at the end of the stream or when nothing came in time."""
        self.sock.settimeout(self.timeout if timeout is None else timeout)
        try:
            data, anc, _flags, _ = self.sock.recvmsg(262144, socket.CMSG_SPACE(253 * 4))
        except TimeoutError:
            return False
        except OSError:
            data, anc = b"", []
        got = array.array("i")
        for level, kind, raw in anc:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                got.frombytes(raw[:len(raw) - len(raw) % 4])
        if not data and not got:
            self.eof = True
            return False
        self.fds += [(self.count, fd) for fd in got]  # where the read that brought them begins
        self.count += len(data)
        self.inbuf += data
        return True

    def take(self):
        """The whole messages received so far, removed from the buffer."""
        out, pos = [], 0
        while len(self.inbuf) - pos >= 8:
            obj, word = HEADER.unpack_from(self.inbuf, pos)
            size = word >> 16
            if size < 8 or len(self.inbuf) - pos < size:
                break
            out.append((obj, word & 0xFFFF, bytes(self.inbuf[pos + 8:pos + size])))
            pos += size
        del self.inbuf[:pos]
        return out

    def until(self, predicate, timeout=None):
        """Messages until predicate(messages) holds; None if the stream ended or the time ran out first (what came is then
        in self.last)."""
        got = self.last = []
        end = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            got += self.take()
            if predicate(got):
                return got
            if self.eof or time.monotonic() > end or not self.read(max(0.0, end - time.monotonic())):
                got += self.take()
                return got if predicate(got) else None

    def roundtrip(self, callback=0x00FF_FF00, timeout=None):
        """The messages up to the done of a sync; None if the connection ended first."""
        self.send(sync(callback))
        got = self.until(lambda m: any(o == 1 and op == wlproxy.DISPLAY_DELETE_ID and U32.unpack_from(b)[0] == callback
                                       for o, op, b in m), timeout)
        return None if got is None else [m for m in got if m[0] != callback and not (m[0] == 1 and m[1] == 1 and U32.unpack_from(m[2])[0] == callback)]

    def closed(self, timeout=None):
        """(messages, True) once the stream ends; (messages, False) if it did not in time."""
        self.until(lambda m: False, timeout)
        return self.last + self.take(), self.eof


def registry_view(messages, registry):
    """{name: (interface, version)} after the global and global_remove events of one registry."""
    seen = {}
    for obj, op, body in messages:
        if obj != registry:
            continue
        if op == wlproxy.REGISTRY_GLOBAL:
            name = U32.unpack_from(body)[0]
            interface, pos = parse_string(body, 4)
            seen[name] = (interface, U32.unpack_from(body, pos)[0])
        elif op == wlproxy.REGISTRY_GLOBAL_REMOVE:
            seen.pop(U32.unpack_from(body)[0], None)
    return seen


def display_error(messages):
    """(object, code, text) of the wl_display.error among the messages, or None."""
    for obj, op, body in messages:
        if obj == 1 and op == wlproxy.DISPLAY_ERROR:
            target, code = struct.unpack_from("=II", body)
            return target, code, parse_string(body, 8)[0]
    return None


# -- the proxy, as run starts it -----------------------------------------------------------------------------------------

def build_native(out_dir):
    """Build native/wlfilter into out_dir; the path of the program, or None without a C++ compiler."""
    import shutil
    if not shutil.which("g++") or not shutil.which("make"):
        return None
    out = Path(out_dir) / "wlfilter"
    proc = subprocess.run(["make", "-s", "-C", str(NATIVE), f"OUT={out}"], capture_output=True, text=True)
    if proc.returncode:
        raise RuntimeError(proc.stderr)
    return out


def command(impl, native=None):
    return [sys.executable, "-I", "-S", str(WLPROXY)] if impl == "python" else [str(native)]


class ProxyProcess:
    """One proxy implementation in front of `upstream`, as `run` starts it but outside the jail; `path` is its socket."""

    def __init__(self, argv, upstream, directory, policy=None):
        self.argv, self.upstream, self.dir = argv, str(upstream), Path(directory)
        self.policy = policy or wayland.policy()
        self.path = self.dir / f"proxy-{os.getpid()}-{time.monotonic_ns()}"
        self.lines = []
        self.proc = None
        self.started_in = None

    def __enter__(self):
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(self.path))
        listener.listen(512)
        close_r, self.close_w = os.pipe()
        ready_r, ready_w = os.pipe()
        start = time.perf_counter()
        try:
            self.proc = subprocess.Popen([*self.argv, json.dumps(self.policy), str(listener.fileno()), self.upstream, str(close_r),
                                          str(ready_w)], pass_fds=(listener.fileno(), close_r, ready_w), stderr=subprocess.PIPE,
                                         text=True)
        except OSError:
            os.close(ready_r)
            os.close(self.close_w)
            raise
        finally:
            listener.close()
            os.close(close_r)
            os.close(ready_w)
        self.reader = threading.Thread(target=self._relay, daemon=True)
        self.reader.start()
        ok = bool(select.select([ready_r], [], [], 20)[0]) and os.read(ready_r, 1) == b"1"
        self.started_in = time.perf_counter() - start
        # the proxy closes its end right after the byte: wait for that, or open_fds() can count it in a baseline
        ok = ok and bool(select.select([ready_r], [], [], 20)[0]) and os.read(ready_r, 1) == b""
        os.close(ready_r)
        if not ok:
            self.stop()  # __exit__ does not run for what __enter__ raises
            raise RuntimeError(f"the proxy did not start: {self.argv[0]}")
        return self

    def _relay(self):
        for line in self.proc.stderr:
            if len(self.lines) < 10000:
                self.lines.append(line.rstrip("\n"))

    def stop(self, timeout=5.0):
        """Close the pipe; the seconds the proxy took to end, and its return code."""
        if self.close_w is None:
            return None, self.proc.returncode
        start = time.perf_counter()
        os.close(self.close_w)
        self.close_w = None
        try:
            code = self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            code = self.proc.wait()
        self.reader.join(5)
        if not self.reader.is_alive():
            self.proc.stderr.close()
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()
        return time.perf_counter() - start, code

    def __exit__(self, *exc):
        self.stop()

    def alive(self):
        return self.proc.poll() is None

    def cpu(self):
        """CPU seconds used so far, to the nanosecond (/proc/PID/schedstat: both proxies have one thread; /proc/PID/stat
        counts in ticks of 10 ms)."""
        return int(Path(f"/proc/{self.proc.pid}/schedstat").read_text().split()[0]) / 1e9

    def status(self, key):
        """A value of /proc/PID/status in KiB (VmRSS, VmHWM)."""
        for line in Path(f"/proc/{self.proc.pid}/status").read_text(errors="replace").splitlines():
            if line.startswith(key + ":"):
                return int(line.split()[1])
        return 0

    def open_fds(self):
        return len(os.listdir(f"/proc/{self.proc.pid}/fd"))


# -- a protocol-aware client for real compositors ----------------------------------------------------------------------

PROTOCOL_XML = [Path("/usr/share/wayland/wayland.xml"),
                Path("/usr/share/wayland-protocols/stable/xdg-shell/xdg-shell.xml")]


class Protocol:
    """Interfaces of protocol XML files: {interface: {"requests": [(name, args)], "events": [...]}}; args are
    (type, interface or None)."""

    def __init__(self, paths=PROTOCOL_XML):
        self.interfaces = {}
        for path in paths:
            for iface in ET.parse(path).getroot().iter("interface"):
                entry = {}
                for kind in ("request", "event"):
                    entry[kind + "s"] = [(m.get("name"), [(a.get("type"), a.get("interface")) for a in m.iter("arg")])
                                         for m in iface.iter(kind)]
                self.interfaces[iface.get("name")] = entry

    def opcode(self, interface, kind, name):
        return [n for n, _ in self.interfaces[interface][kind + "s"]].index(name)


class ProtocolError(Exception):
    pass


def is_done(event, callback):
    """Whether this handled event is the done of the wl_callback `callback`."""
    return len(event) == 4 and event[0] == "wl_callback" and event[1] == "done" and event[3] == callback


class WlClient:
    """A Wayland client in Python, as libwayland behaves: ids from 2 up, freed ids reused after wl_display.delete_id."""

    def __init__(self, path, protocol, timeout=10.0):
        self.peer = Peer(path, timeout)
        self.proto = protocol
        self.objects = {1: "wl_display"}
        self.free = []
        self.next_id = 2
        self.globals = {}  # interface -> (name, version)
        self.events = []  # (interface, event name, args) of objects the client did not wait on
        self.waiting = {}
        self.error = None
        self.pings = 0
        self.registry = self.request(1, "get_registry", "wl_registry")
        self.roundtrip()

    def close(self):
        self.peer.close()

    def new_id(self, interface):
        new = self.free.pop() if self.free else self.next_id
        if new == self.next_id:
            self.next_id += 1
        self.objects[new] = interface
        return new

    def request(self, obj, name, *args, fds=()):
        """Send a request; a new_id argument is given as the interface name of the new object (or a (interface, version)
        pair where the request has no interface, as wl_registry.bind). Returns the new id, if any."""
        interface = self.objects[obj]
        opcode = self.proto.opcode(interface, "request", name)
        _name, spec = self.proto.interfaces[interface]["requests"][opcode]
        body, values, new = b"", list(args), None
        for kind, sub in spec:
            if kind == "fd":
                continue
            value = values.pop(0)
            if kind == "new_id":
                if sub is None:  # wl_registry.bind: interface, version, id
                    iface, version = value
                    new = self.new_id(iface)
                    body += string(iface) + u32(version, new)
                else:
                    new = self.new_id(sub)
                    body += u32(new)
            elif kind in ("uint", "object"):
                body += u32(value or 0)
            elif kind in ("int", "fixed"):
                body += struct.pack("=i", value)
            elif kind == "string":
                body += string(value)
            elif kind == "array":
                body += u32(len(value)) + value + bytes(-len(value) % 4)
        try:
            self.peer.send(message(obj, opcode, body), fds=fds)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the compositor closed first: as libwayland does, read what it sent before (its error) in wait()
        return new

    def bind(self, interface, version=None):
        name, offered = self.globals[interface]
        return self.request(self.registry, "bind", name, (interface, min(version or offered, offered)))

    def destroy(self, obj, name="destroy"):
        self.request(obj, name)

    def _decode(self, interface, opcode, body):
        name, spec = self.proto.interfaces[interface]["events"][opcode]
        args, pos = [], 0
        for kind, _sub in spec:
            if kind == "fd":
                args.append(None)
            elif kind in ("uint", "object", "new_id"):
                args.append(U32.unpack_from(body, pos)[0])
                pos += 4
            elif kind in ("int", "fixed"):
                args.append(struct.unpack_from("=i", body, pos)[0])
                pos += 4
            elif kind == "string":
                n = U32.unpack_from(body, pos)[0]
                args.append(body[pos + 4:pos + 4 + max(n - 1, 0)].decode(errors="replace"))
                pos += 4 + n + (-n % 4)
            elif kind == "array":
                n = U32.unpack_from(body, pos)[0]
                args.append(body[pos + 4:pos + 4 + n])
                pos += 4 + n + (-n % 4)
        return name, args

    def dispatch(self, timeout=None):
        """Read and handle what came; False when the connection ended."""
        if not self.peer.read(timeout):
            if self.peer.eof:
                self._handle(self.peer.take())
                return False
            return True
        self._handle(self.peer.take())
        return True

    def _handle(self, messages):
        for obj, op, body in messages:
            interface = self.objects.get(obj)
            if interface is None or interface not in self.proto.interfaces:
                self.events.append((interface, op, body))
                continue
            name, args = self._decode(interface, op, body)
            if obj == 1 and name == "error":
                self.error = (args[0], args[1], args[2])
            elif obj == 1 and name == "delete_id":
                self.objects.pop(args[0], None)
                self.free.append(args[0])
            elif obj == self.registry and name == "global":
                self.globals[args[1]] = (args[0], args[2])
            elif obj == self.registry and name == "global_remove":
                self.globals = {i: g for i, g in self.globals.items() if g[0] != args[0]}
            elif interface == "xdg_wm_base" and name == "ping":
                self.pings += 1
                self.request(obj, "pong", args[0])
            else:
                self.events.append((interface, name, args, obj))

    def wait(self, predicate, timeout=None):
        end = time.monotonic() + (self.peer.timeout if timeout is None else timeout)
        while not predicate():
            if self.error:
                raise ProtocolError(self.error)
            if time.monotonic() > end:
                raise TimeoutError("no answer from the compositor")
            if not self.dispatch(max(0.01, end - time.monotonic())):
                if self.error:
                    raise ProtocolError(self.error)
                raise EOFError("the connection ended")

    def roundtrip(self, timeout=None):
        done = self.request(1, "sync", "wl_callback")
        self.wait(lambda: any(is_done(e, done) for e in self.events), timeout)
        self.events = [e for e in self.events if not is_done(e, done)]

    def event(self, obj, name, timeout=None):
        """Wait for and take the first event `name` of obj: its args."""
        found = []

        def seen():
            for i, e in enumerate(self.events):
                if len(e) == 4 and e[3] == obj and e[1] == name:
                    found.append(self.events.pop(i))
                    return True
            return False
        self.wait(seen, timeout)
        return found[0][2]


class Window:
    """An xdg_toplevel drawn into a wl_shm buffer of a memfd pool."""

    def __init__(self, client, width=64, height=48, title="appjail synthetic", reuse=None):
        """reuse: a freed id the window's wl_surface must take (to check an id the client reuses)."""
        held = reuse is not None and reuse in client.free
        if held:  # kept aside, so that the binds below do not take it
            client.free.remove(reuse)
        self.c = c = client
        self.width, self.height = width, height
        self.compositor = c.bind("wl_compositor", 4)
        self.shm = c.bind("wl_shm", 1)
        self.wm = c.bind("xdg_wm_base", 2)
        self.memfd = os.memfd_create("appjail-synthetic", os.MFD_CLOEXEC)
        try:
            self._open(title, held, reuse)
        except BaseException:
            os.close(self.memfd)
            raise

    def _open(self, title, held, reuse):
        c, width, height, size = self.c, self.width, self.height, self.width * self.height * 4 * 2
        os.ftruncate(self.memfd, size)
        os.pwrite(self.memfd, bytes([0x40, 0x80, 0xC0, 0xFF]) * (width * height * 2), 0)
        self.pool = c.request(self.shm, "create_pool", "wl_shm_pool", size, fds=(self.memfd,))
        self.buffers = [c.request(self.pool, "create_buffer", "wl_buffer", i * width * height * 4, width, height, width * 4, 1)
                        for i in range(2)]
        if held:
            c.free.append(reuse)  # the next new id
        self.surface = c.request(self.compositor, "create_surface", "wl_surface")
        self.xdg = c.request(self.wm, "get_xdg_surface", "xdg_surface", self.surface)
        self.top = c.request(self.xdg, "get_toplevel", "xdg_toplevel")
        c.request(self.top, "set_title", title)
        c.request(self.top, "set_app_id", "appjail.synthetic")
        c.request(self.surface, "commit")
        serial = c.event(self.xdg, "configure")[0]
        c.request(self.xdg, "ack_configure", serial)
        self.frames = 0

    def frame(self, timeout=None):
        """Draw one frame and wait for the compositor's frame callback."""
        c = self.c
        c.request(self.surface, "attach", self.buffers[self.frames % 2], 0, 0)
        c.request(self.surface, "damage_buffer", 0, 0, self.width, self.height)
        cb = c.request(self.surface, "frame", "wl_callback")
        c.request(self.surface, "commit")
        c.wait(lambda: any(is_done(e, cb) for e in c.events), timeout)
        c.events = [e for e in c.events if not is_done(e, cb)]
        self.frames += 1

    def close(self):
        c = self.c
        c.destroy(self.top)
        c.destroy(self.xdg)
        c.destroy(self.surface)
        for b in self.buffers:
            c.destroy(b)
        c.destroy(self.pool)
        c.roundtrip()
        os.close(self.memfd)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "serve":
        serve_main(sys.argv[2], sys.argv[3])
    else:
        print("usage: python3 -m tests.wlsynth serve PATH GLOBALS_JSON", file=sys.stderr)
        sys.exit(2)
