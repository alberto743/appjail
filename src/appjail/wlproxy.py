# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""A filtering Wayland proxy: the app talks to it, and it talks to the compositor (docs/decisions/desktop/wayland-proxy.md).

It frames every message in both directions and decodes very few of them:

- `wl_registry.global` is forwarded only for a name the policy shows, at most at its reviewed version (`wayland.policy`);
  `global_remove` only for a name that was shown;
- `wl_registry.bind` to a name that was not shown, under another interface, or above the version shown ends the
  connection with a protocol error: a client that guesses a name gets nothing;
- `gtk_surface1.present`, `gtk_surface1.request_focus` and `gtk_shell1.notify_launch` are dropped: they let any client take
  the keyboard focus (docs/compositor-assessment, `focus-*.json`);
- anything malformed (a size below 8, not a multiple of 4 or above the wire limit, object 0, a bad string or new id, file
  descriptors cut off or piling up) ends that client's connection, never the others.

File descriptors are forwarded with the bytes of the read they came with, or with the next bytes forwarded: never later
than the message that carries them, which is what libwayland needs. Only messages that carry none are dropped.

The module is standard library only and imports nothing from appjail: it runs alone in a jail of its own, by the system
interpreter, as `python3 -I -S wlproxy.py POLICY LISTEN_FD UPSTREAM CLOSE_FD READY_FD`. POLICY is the JSON of
`wayland.policy`; LISTEN_FD a listening socket the launcher made (the app's `wayland-0`); UPSTREAM the path of the
compositor's socket (the restricted one when there is one); CLOSE_FD the read end of a pipe whose hang-up ends the proxy;
READY_FD gets one byte once the proxy serves. Lines on stderr start with `warning: ` or `debug: `.
"""

import array
import collections
import contextlib
import errno
import json
import os
import selectors
import socket
import struct
import sys
import time

DISPLAY_ID = 1
MAX_SIZE = 0xFFFC  # the largest size the 16-bit field holds that is a multiple of 4
MAX_CLIENT_ID = 0xFEFFFFFF  # ids from 0xFF000000 are the compositor's
MAX_FDS = 28  # libwayland sends at most this many with one message batch
MAX_HELD_FDS = 4 * MAX_FDS  # descriptors waiting for bytes to go with: more means none of them belongs to a message
MAX_QUEUED = 4 * 1024 * 1024  # bytes waiting for a slow peer before the other side is no longer read
MAX_QUEUED_FDS = 256  # descriptors waiting for a slow peer, likewise: they are open in the proxy until they are sent
MAX_OBJECTS = 4096  # registries, gtk_shell1 and gtk_surface1 objects of one connection (an app makes a few dozen)
LOG_TEXT = 64  # characters of a name from the wire that a log line carries
READ_SIZE = 65536
COALESCE = 4096  # a write of at most this many bytes joins the chunk waiting before it (see Side.put)
CLOSE_GRACE = 2.0  # seconds the open side of an ended pair has to take what waits for it; nothing blocks meanwhile
ERROR_INVALID_OBJECT = 0

# Opcodes, numbered in the order of the protocol XML: wayland.xml for the core, gtk-shell.xml (Mutter) for GTK's shell.
# tests/test_wlproxy.py checks those of wayland.xml against the file when it is installed.
DISPLAY_SYNC, DISPLAY_GET_REGISTRY = 0, 1  # requests
DISPLAY_ERROR, DISPLAY_DELETE_ID = 0, 1  # events
REGISTRY_BIND = 0  # request
REGISTRY_GLOBAL, REGISTRY_GLOBAL_REMOVE = 0, 1  # events
GTK_SHELL_GET_GTK_SURFACE, GTK_SHELL_NOTIFY_LAUNCH = 0, 3
GTK_SURFACE_PRESENT, GTK_SURFACE_REQUEST_FOCUS = 3, 4
FILTERED = {("gtk_shell1", GTK_SHELL_NOTIFY_LAUNCH): "gtk_shell1.notify_launch",
            ("gtk_surface1", GTK_SURFACE_PRESENT): "gtk_surface1.present",
            ("gtk_surface1", GTK_SURFACE_REQUEST_FOCUS): "gtk_surface1.request_focus"}


class Closed(Exception):
    """The connection must end. `error`: the wl_display.error event to send the client first, if any."""

    def __init__(self, reason, error=None):
        super().__init__(reason)
        self.error = error


class Policy:
    """Which globals the app sees, and at what version (from `wayland.policy`)."""

    def __init__(self, data):
        self.allowed = frozenset(data["allowed"])
        self.caps = {str(k): int(v) for k, v in data["caps"].items()}
        self.full = bool(data["full"])

    def shown(self, interface, version):
        """The version this global is shown at, or 0 when it is hidden."""
        if not self.full and interface not in self.allowed:
            return 0
        return max(0, min(version, self.caps.get(interface, version)))


def message(obj, opcode, payload=b""):
    return struct.pack("=II", obj, ((8 + len(payload)) << 16) | opcode) + payload


def string(text):
    raw = text.encode() + b"\0"
    return struct.pack("=I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def shorten(text, limit=LOG_TEXT):
    """A name from the wire, fit for a log line: printable ASCII only (an app chooses it), at most `limit` characters."""
    text = "".join(c if " " <= c <= "~" else "?" for c in text[:limit + 1])
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _uint(body, pos):
    if pos + 4 > len(body):
        raise Closed("a message is shorter than its arguments")
    return struct.unpack_from("=I", body, pos)[0], pos + 4


def _string(body, pos):
    """A non-null string argument: (text, position after it)."""
    n, pos = _uint(body, pos)
    end = pos + n + (-n % 4)
    if n == 0 or end > len(body) or body[pos + n - 1] != 0 or 0 in body[pos:pos + n - 1]:
        raise Closed("a malformed string")
    try:
        text = bytes(body[pos:pos + n - 1]).decode("ascii")
    except UnicodeDecodeError:
        raise Closed("an interface name that is not ASCII") from None
    return text, end


def _new_id(body, pos):
    value, pos = _uint(body, pos)
    if not 1 < value <= MAX_CLIENT_ID:
        raise Closed("a new object id out of the client's range")
    return value, pos


class Filter:
    """The state of one client connection, without I/O: bytes in, bytes to forward out.

    `kinds` knows the objects the filter decodes (registries, gtk_shell1, gtk_surface1), by id, until `delete_id` frees
    the id. Any other object can only come from an allowed one, so it needs no check.
    """

    def __init__(self, policy, log=lambda level, text: None):
        self.policy, self.log = policy, log
        self.kinds = {}
        self.shown = {}  # name -> (interface, version shown)
        self.hidden = set()  # interfaces hidden, for the debug log
        self.buf = {True: bytearray(), False: bytearray()}  # True: from the client

    def requests(self, data):
        """Bytes the client sent: the bytes to forward to the compositor. Raises Closed."""
        return self._frames(data, True)

    def events(self, data):
        """Bytes the compositor sent: the bytes to forward to the client. Raises Closed."""
        return self._frames(data, False)

    def _frames(self, data, from_client):
        buf = self.buf[from_client]
        buf += data
        out, pos, start = bytearray(), 0, 0  # buf[start:pos] is a run of messages forwarded as they are
        kinds = self.kinds
        while len(buf) - pos >= 8:
            obj, word = struct.unpack_from("=II", buf, pos)
            size = word >> 16
            if size < 8 or size % 4 or size > MAX_SIZE:
                raise Closed(f"a message of size {size}")
            if obj == 0:
                raise Closed("a message to object 0")
            if len(buf) - pos < size:
                break
            if obj == DISPLAY_ID or obj in kinds:  # the few objects the filter decodes; everything else goes through
                body = bytes(buf[pos + 8:pos + size])
                kept = self._request(obj, word & 0xFFFF, body) if from_client else self._event(obj, word & 0xFFFF, body)
                if kept is not True:
                    out += buf[start:pos]
                    out += kept or b""
                    start = pos + size
            pos += size
        out += buf[start:pos]
        del buf[:pos]
        if len(buf) > MAX_SIZE:
            raise Closed("a message larger than the wire allows")
        return bytes(out)

    def _request(self, obj, opcode, body):
        """True to forward the request as it is, None to drop it."""
        kind = self.kinds.get(obj)
        if obj == DISPLAY_ID:
            if opcode == DISPLAY_GET_REGISTRY:
                new, _ = _new_id(body, 0)
                self._track(new, "wl_registry")
        elif kind == "wl_registry" and opcode == REGISTRY_BIND:
            self._bind(obj, body)
        elif kind == "gtk_shell1" and opcode == GTK_SHELL_GET_GTK_SURFACE:
            new, _ = _new_id(body, 0)
            self._track(new, "gtk_surface1")
        if (kind, opcode) in FILTERED:
            self.log("debug", f"dropped {FILTERED[kind, opcode]}")
            return None
        return True

    def _track(self, new, kind):
        if new in self.kinds:  # a live id given again would change what the filter takes it for (a registry unfiltered)
            raise Closed(f"the app reused the live object id {new}")
        self.kinds[new] = kind
        if len(self.kinds) > MAX_OBJECTS:  # the table must not grow with what an app sends
            raise Closed(f"more than {MAX_OBJECTS} objects of one connection")

    def _bind(self, registry, body):
        name, pos = _uint(body, 0)
        interface, pos = _string(body, pos)
        version, pos = _uint(body, pos)
        new, pos = _new_id(body, pos)
        shown = self.shown.get(name)
        if shown is None or shown[0] != interface or not 1 <= version <= shown[1]:
            what = f"{shorten(interface)} version {version}"
            reason = (f"the app asked for {what}, which appjail did not show it" if shown is None or shown[0] != interface
                      else f"the app asked for {what}, above the version {shown[1]} appjail showed it")
            error = message(DISPLAY_ID, DISPLAY_ERROR,
                            struct.pack("=II", registry, ERROR_INVALID_OBJECT) + string(f"appjail: invalid global {name}"))
            raise Closed(reason, error)
        if interface == "gtk_shell1":
            self._track(new, "gtk_shell1")

    def _event(self, obj, opcode, body):
        """True to forward the event as it is, None to drop it, or the bytes of the event to forward instead."""
        if obj == DISPLAY_ID:
            if opcode == DISPLAY_DELETE_ID:
                gone, _ = _uint(body, 0)
                self.kinds.pop(gone, None)
            return True
        if self.kinds.get(obj) != "wl_registry":
            return True
        if opcode == REGISTRY_GLOBAL:
            name, pos = _uint(body, 0)
            interface, pos = _string(body, pos)
            version, _ = _uint(body, pos)
            shown = self.policy.shown(interface, version)
            if not shown:
                if interface not in self.hidden:
                    self.hidden.add(interface)
                    self.log("debug", f"hidden {shorten(interface)}")
                return None
            if name in self.shown and self.shown[name] != (interface, shown):
                raise Closed("the compositor announced one global name twice")
            self.shown[name] = (interface, shown)
            if shown == version:
                return True
            self.log("debug", f"capped {shorten(interface)} at version {shown} (the compositor offers {version})")
            return message(obj, REGISTRY_GLOBAL, struct.pack("=I", name) + string(interface) + struct.pack("=I", shown))
        if opcode == REGISTRY_GLOBAL_REMOVE:
            name, _ = _uint(body, 0)
            return True if name in self.shown else None  # a shown name stays bindable: the client may race the removal
        return True


# -- the proxy process ---------------------------------------------------------------------------------------------------


class Side:
    """One socket of a pair, and what waits to be written to it: [bytes, fds] chunks, fds sent with the chunk's first byte.

    `queued` and `queued_fds` count what waits (descriptors are open in the proxy until they are sent); `held` are
    descriptors that came without a complete message yet. Small writes join the chunk before them (when no descriptor
    starts a new one), so a peer that sends a message at a time cannot make the queue cost many times its bytes."""

    def __init__(self, sock):
        self.sock, self.queue, self.queued, self.queued_fds, self.held = sock, collections.deque(), 0, 0, []

    def put(self, data, fds):
        self.held += fds
        if not data:
            return
        self.queued += len(data)
        if not self.held and len(data) <= COALESCE and self.queue and len(self.queue[-1][0]) < READ_SIZE:
            last = self.queue[-1]
            if type(last[0]) is bytes:  # a buffer that grows in place: joining bytes would copy the chunk each time
                last[0] = bytearray(last[0])
            last[0] += data
            return
        self.queue.append([data, self.held])
        self.queued_fds += len(self.held)
        self.held = []

    def flush(self):
        """Write what the socket takes now. Raises OSError when the peer is gone."""
        while self.queue:
            data, fds = self.queue[0]
            anc = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds else []
            try:
                sent = self.sock.sendmsg([data], anc)
            except BlockingIOError:
                return
            for fd in fds:
                os.close(fd)
            self.queued_fds -= len(fds)
            self.queue[0][1] = []
            self.queued -= sent
            if sent < len(data):
                self.queue[0][0] = data[sent:]
                return
            self.queue.popleft()

    def full(self):
        """Too much waits for this side's peer to be read from."""
        return self.queued > MAX_QUEUED or self.queued_fds > MAX_QUEUED_FDS

    def close(self):
        for fd in self.held + [fd for _data, fds in self.queue for fd in fds]:
            with contextlib.suppress(OSError):
                os.close(fd)
        self.held, self.queue, self.queued, self.queued_fds = [], collections.deque(), 0, 0
        self.sock.close()


class Pair:
    """A client and its own connection to the compositor. `draining`: once the pair ends, the side still open, which
    gets what waits for it (the protocol error of a refused client included) until `deadline`."""

    def __init__(self, client, upstream, policy, log):
        self.client, self.upstream = Side(client), Side(upstream)
        self.filter = Filter(policy, log)
        self.peer = {self.client: self.upstream, self.upstream: self.client}
        self.draining = None
        self.deadline = 0.0


def _read(sock):
    """(bytes, fds) of one read; raises Closed when the descriptors were cut off."""
    try:
        data, anc, flags, _ = sock.recvmsg(READ_SIZE, socket.CMSG_SPACE(MAX_FDS * 4), socket.MSG_CMSG_CLOEXEC)
    except (BlockingIOError, InterruptedError):
        return None, []
    except OSError:
        return b"", []
    fds = array.array("i")
    for level, kind, raw in anc:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            fds.frombytes(raw[:len(raw) - len(raw) % fds.itemsize])
    if flags & socket.MSG_CTRUNC:
        for fd in fds:
            os.close(fd)
        raise Closed("more file descriptors in one batch than the protocol allows")
    return data, list(fds)


class Proxy:
    def __init__(self, listener, upstream, policy, err=sys.stderr):
        self.listener, self.upstream, self.policy, self.err = listener, upstream, policy, err
        self.sel = selectors.DefaultSelector()
        self.pairs = set()
        self.draining = set()
        self.spare = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)  # one descriptor kept free to refuse with
        self.starved = False

    def log(self, level, text):
        with contextlib.suppress(OSError, ValueError):  # a closed stderr must not end a connection, or the proxy
            self.err.write(f"{level}: {text}\n")
            self.err.flush()

    def _unwatch(self, side):
        with contextlib.suppress(KeyError, ValueError):
            self.sel.unregister(side.sock)

    def _watch(self, pair):
        for side in (pair.client, pair.upstream):
            if pair.draining is not None:  # an ended pair: only the open side, and only to write
                if side is not pair.draining:
                    continue
                events = selectors.EVENT_WRITE if side.queue else 0
            else:
                peer = pair.peer[side]
                # a side is not read while its peer has too much waiting: the slow end holds back the fast one
                events = (0 if peer.full() else selectors.EVENT_READ) | (selectors.EVENT_WRITE if side.queue else 0)
            key = self.sel.get_map().get(side.sock)
            if not events:
                if key is not None:
                    self.sel.unregister(side.sock)
            elif key is None:
                self.sel.register(side.sock, events, (pair, side))
            elif key.events != events:
                self.sel.modify(side.sock, events, (pair, side))

    def _starve(self, accepted=None):
        """No descriptor to give. One connection is accepted and closed (`accepted`, or the next one in the queue, taking
        the spare descriptor for it), so the listener does not stay readable and the loop spin while it lasts."""
        if accepted is not None:
            accepted.close()
        else:
            if self.spare is not None:
                self.spare.close()
                self.spare = None
            with contextlib.suppress(OSError):
                self.listener.accept()[0].close()
            with contextlib.suppress(OSError):
                self.spare = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if not self.starved:  # once for as long as it lasts
            self.starved = True
            self.log("warning", "out of file descriptors: connections of the app are refused until some end")

    def accept(self):
        try:
            client, _ = self.listener.accept()
        except (BlockingIOError, InterruptedError):
            return
        except OSError as e:
            if e.errno in (errno.EMFILE, errno.ENFILE):
                self._starve()
            else:  # a connection that ended before it was taken
                self.log("warning", f"a connection of the app was not taken: {e.strerror or e}")
            return
        try:
            upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError as e:
            if e.errno in (errno.EMFILE, errno.ENFILE):
                self._starve(client)
            else:
                self.log("warning", f"no socket for the compositor: {e.strerror or e}")
                client.close()
            return
        self.starved = False
        try:
            upstream.setblocking(False)  # a full compositor queue refuses this one, and never stalls every other
            upstream.connect(self.upstream)
        except OSError as e:
            self.log("warning", f"the compositor refused a connection: {e.strerror or e}")
            upstream.close()
            client.close()
            return
        for s in (client, upstream):
            s.setblocking(False)
        pair = Pair(client, upstream, self.policy, self.log)
        self.pairs.add(pair)
        self._watch(pair)

    def drop(self, pair, reason=None, error=None):
        """End a pair. With an error (a refused client): the compositor's end closes now, and the client gets the error
        after what waits for it, as long as it reads within CLOSE_GRACE."""
        if reason:
            self.log("warning", f"closed a Wayland connection of the app: {reason}")
        if error and pair.draining is None:
            for fd in pair.client.held:  # descriptors of an event still incomplete: the error must not carry them
                os.close(fd)
            pair.client.held = []
            pair.client.put(error, [])
            self.finish(pair, pair.client, salvage=False)  # the error is the last thing the client gets
            return
        for side in (pair.client, pair.upstream):
            self._unwatch(side)
            side.close()
        self.pairs.discard(pair)
        self.draining.discard(pair)

    def finish(self, pair, keep, salvage=True):
        """The other side has closed, or must: close it, and let `keep` take what waits for it, without blocking anyone,
        for CLOSE_GRACE at most. salvage: first read what the other side sent before it went (not when the proxy ends
        the pair itself)."""
        gone = pair.peer[keep]
        self._unwatch(gone)
        if salvage:
            self._salvage(pair, gone, keep)
        gone.close()
        try:
            keep.flush()
        except OSError:  # gone too: closing it closes the descriptors still queued
            self.drop(pair)
            return
        if not keep.queue:
            self.drop(pair)
            return
        pair.draining, pair.deadline = keep, time.monotonic() + CLOSE_GRACE
        self.draining.add(pair)
        self._watch(pair)

    @staticmethod
    def _filter(pair, side, data, fds):
        """The bytes `side` sent, filtered; the descriptors received with them are closed when filtering ends the
        connection, since they belong to nobody until a side takes them with put."""
        try:
            return pair.filter.requests(data) if side is pair.client else pair.filter.events(data)
        except BaseException:
            for fd in fds:
                os.close(fd)
            raise

    def _salvage(self, pair, gone, keep):
        """What `gone` sent before it went (a compositor's protocol error, then its close) may still wait unread when
        writing to it fails: read it, filtered as ever, for `keep`. At most MAX_QUEUED bytes; a malformed message ends it."""
        total = 0
        with contextlib.suppress(OSError, Closed):
            while total <= MAX_QUEUED:
                data, fds = _read(gone.sock)
                if not data:  # nothing more now, or the end
                    for fd in fds:
                        os.close(fd)
                    return
                total += len(data)
                keep.put(self._filter(pair, gone, data, fds), fds)
                if len(keep.held) > MAX_HELD_FDS or keep.queued_fds > MAX_QUEUED_FDS:  # put moves held ones to the queue
                    return

    def ready(self, pair, side, mask):
        peer = pair.peer[side]
        if pair.draining is not None:
            if side is not pair.draining:  # an event of the side already closed, from the same select
                return
            if time.monotonic() >= pair.deadline:  # the grace bounds when the proxy writes, not only when it closes
                self.drop(pair)
                return
            try:
                side.flush()
            except OSError:
                self.drop(pair)
                return
            if not side.queue:
                self.drop(pair)
            else:
                self._watch(pair)
            return
        try:
            if mask & selectors.EVENT_WRITE:
                try:
                    side.flush()
                except OSError:  # this side is gone: the other still gets what waits for it
                    self.finish(pair, peer)
                    return
            if mask & selectors.EVENT_READ:
                data, fds = _read(side.sock)
                if data is None:
                    return
                if not data and not fds:  # closed: what the other side was sent still reaches it, then it closes too
                    self.finish(pair, peer)
                    return
                filtered = self._filter(pair, side, data, fds)
                peer.put(filtered, fds)
                if len(peer.held) > MAX_HELD_FDS:
                    raise Closed("file descriptors without a message to carry them")
                try:
                    peer.flush()
                except OSError:  # the other side is gone (a compositor that posted an error and closed): this one
                    self.finish(pair, side)  # still gets what waits for it, the error first of all
                    return
        except Closed as e:
            self.drop(pair, str(e), e.error)
            return
        except OSError:
            self.drop(pair)
            return
        self._watch(pair)

    def start(self, close_fd):
        """Watch the listener and the close pipe: before the proxy says it is ready, so a failure here is a failed start."""
        self.listener.setblocking(False)
        self.sel.register(self.listener, selectors.EVENT_READ, "listen")
        self.sel.register(close_fd, selectors.EVENT_READ, "close")

    def serve(self):
        while True:
            timeout = max(0.0, min(p.deadline for p in self.draining) - time.monotonic()) if self.draining else None
            for key, mask in self.sel.select(timeout):
                if key.data == "close":
                    return
                if key.data == "listen":
                    self.accept()
                    continue
                pair, side = key.data
                if pair in self.pairs:
                    try:
                        self.ready(pair, side, mask)
                    except Exception as e:  # noqa: BLE001  (a bug here ends this connection, never the proxy)
                        self.drop(pair, f"the proxy failed on it ({type(e).__name__})")
            now = time.monotonic()
            for pair in [p for p in self.draining if p.deadline <= now]:  # it did not read in time
                self.drop(pair)


def main(argv):
    if len(argv) != 6:
        print("usage: wlproxy.py POLICY LISTEN_FD UPSTREAM CLOSE_FD READY_FD", file=sys.stderr)
        return 2
    policy = Policy(json.loads(argv[1]))
    listener = socket.socket(fileno=int(argv[2]))
    close_fd, ready_fd = int(argv[4]), int(argv[5])
    proxy = Proxy(listener, argv[3], policy)
    proxy.start(close_fd)
    os.write(ready_fd, b"1")
    os.close(ready_fd)
    proxy.serve()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
