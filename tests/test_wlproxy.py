# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The filtering Wayland proxy (src/appjail/wlproxy.py, docs/decisions/desktop/wayland-proxy.md): the filter on byte
streams, hostile ones included, the proxy process against a fake compositor, and the jailed proxy under a real one."""

import array
import contextlib
import io
import json
import os
import random
import select
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from appjail import jail, runtimejail, wayland, wlproxy
from appjail.wlproxy import Closed, Filter, Policy, message, string

from .helpers import build, integration

REG = 2  # the registry id the client asks for
POLICY = Policy(wayland.policy())
FULL = Policy(wayland.policy(full=True))


def get_registry(new_id=REG):
    return message(1, wlproxy.DISPLAY_GET_REGISTRY, struct.pack("=I", new_id))


def global_event(name, interface, version, registry=REG):
    return message(registry, wlproxy.REGISTRY_GLOBAL, struct.pack("=I", name) + string(interface) + struct.pack("=I", version))


def global_remove(name, registry=REG):
    return message(registry, wlproxy.REGISTRY_GLOBAL_REMOVE, struct.pack("=I", name))


def bind(name, interface, version, new_id, registry=REG):
    return message(registry, wlproxy.REGISTRY_BIND,
                   struct.pack("=I", name) + string(interface) + struct.pack("=II", version, new_id))


def delete_id(gone):
    return message(1, wlproxy.DISPLAY_DELETE_ID, struct.pack("=I", gone))


def frames(data):
    """[(object, opcode, body)] of a byte stream; a message still incomplete at its end is left out."""
    out, pos = [], 0
    while pos + 8 <= len(data):
        obj, word = struct.unpack_from("=II", data, pos)
        size = word >> 16
        if size < 8 or pos + size > len(data):
            break
        out.append((obj, word & 0xFFFF, data[pos + 8:pos + size]))
        pos += size
    return out


def globals_in(data):
    """{interface: version} of the global events in a stream."""
    found = {}
    for obj, opcode, body in frames(data):
        if obj == REG and opcode == wlproxy.REGISTRY_GLOBAL:
            n = struct.unpack_from("=I", body, 4)[0]
            interface = body[8:8 + n - 1].decode()
            found[interface] = struct.unpack_from("=I", body, 8 + n + (-n % 4))[0]
    return found


OFFERED = [(1, "wl_compositor", 6), (2, "wl_shm", 2), (3, "xdg_wm_base", 7), (4, "zwlr_screencopy_manager_v1", 3),
           (5, "zcosmic_future_manager_v1", 1), (6, "gtk_shell1", 9), (7, "wp_drm_lease_device_v1", 1),
           (8, "wl_seat", 9), (9, "ext_data_control_manager_v1", 1)]


def registered(policy=POLICY, log=None):
    f = Filter(policy, log or (lambda level, text: None))
    assert f.requests(get_registry()) == get_registry()
    out = f.events(b"".join(global_event(*g) for g in OFFERED))
    return f, out


# -- the registry ------------------------------------------------------------------------------------------------------


def test_the_registry_shows_the_allowed_globals_and_caps_the_sensitive_ones():
    logged = []
    _, out = registered(log=lambda level, text: logged.append((level, text)))
    assert globals_in(out) == {"wl_compositor": 6, "wl_shm": 2, "xdg_wm_base": 7, "gtk_shell1": wayland.REVIEWED["gtk_shell1"][0],
                               "wl_seat": 9}
    assert ("debug", "hidden zwlr_screencopy_manager_v1") in logged and ("debug", "hidden wp_drm_lease_device_v1") in logged
    assert all(level == "debug" for level, _ in logged)


def test_full_wayland_shows_every_global_but_keeps_the_caps():
    _, out = registered(FULL)
    shown = globals_in(out)
    assert {"zwlr_screencopy_manager_v1", "zcosmic_future_manager_v1", "wp_drm_lease_device_v1"} <= set(shown)
    assert shown["gtk_shell1"] == wayland.REVIEWED["gtk_shell1"][0]


def test_events_of_other_objects_and_a_second_registry_are_filtered_alike():
    f, _ = registered()
    other = message(40, 0, b"\0" * 8)
    assert f.events(other) == other
    assert f.requests(get_registry(50)) == get_registry(50)
    out = f.events(global_event(4, "zwlr_screencopy_manager_v1", 3, registry=50) + global_event(1, "wl_compositor", 6, registry=50))
    assert out == global_event(1, "wl_compositor", 6, registry=50)


def test_global_remove_reaches_the_client_only_for_a_name_it_was_shown():
    f, _ = registered()
    assert f.events(global_remove(4)) == b""
    assert f.events(global_remove(1)) == global_remove(1)


def test_a_global_announced_twice_under_another_interface_closes():
    f, _ = registered()
    with pytest.raises(Closed):
        f.events(global_event(1, "wl_shm", 1))


# -- binds ---------------------------------------------------------------------------------------------------------------


def test_a_bind_to_a_shown_name_goes_through():
    f, _ = registered()
    assert f.requests(bind(1, "wl_compositor", 6, 10)) == bind(1, "wl_compositor", 6, 10)
    assert f.requests(bind(6, "gtk_shell1", 2, 11)) == bind(6, "gtk_shell1", 2, 11)


@pytest.mark.parametrize(("request_", "why"), [
    (bind(4, "zwlr_screencopy_manager_v1", 1, 10), "did not show"),  # a hidden name
    (bind(77, "zwlr_screencopy_manager_v1", 1, 10), "did not show"),  # a guessed one
    (bind(1, "zwlr_screencopy_manager_v1", 1, 10), "did not show"),  # a shown name under another interface
    (bind(6, "gtk_shell1", 8, 10), "above the version"),
    (bind(1, "wl_compositor", 0, 10), "above the version"),
], ids=["hidden", "guessed", "other-interface", "above-cap", "version-0"])
def test_a_bind_the_app_was_not_offered_ends_the_connection_with_a_protocol_error(request_, why):
    f, _ = registered()
    with pytest.raises(Closed) as e:
        f.requests(request_)
    assert why in str(e.value)
    obj, opcode, body = frames(e.value.error)[0]
    assert (obj, opcode) == (1, wlproxy.DISPLAY_ERROR) and struct.unpack_from("=II", body) == (REG, wlproxy.ERROR_INVALID_OBJECT)


# -- the focus requests --------------------------------------------------------------------------------------------------


def gtk_surface(f, shell=11, surface_id=12):
    f.requests(bind(6, "gtk_shell1", 3, shell))
    get = message(shell, wlproxy.GTK_SHELL_GET_GTK_SURFACE, struct.pack("=II", surface_id, 20))
    assert f.requests(get) == get
    return shell, surface_id


@pytest.mark.parametrize("policy", [POLICY, FULL], ids=["default", "full_wayland"])
def test_the_requests_that_take_the_focus_are_dropped_and_the_others_kept(policy):
    logged = []
    f, _ = registered(policy, lambda level, text: logged.append(text))
    shell, surface = gtk_surface(f)
    present0 = message(surface, wlproxy.GTK_SURFACE_PRESENT, struct.pack("=I", 0))
    present_now = message(surface, wlproxy.GTK_SURFACE_PRESENT, struct.pack("=I", int(time.monotonic() * 1000) & 0xFFFFFFFF))
    request_focus = message(surface, wlproxy.GTK_SURFACE_REQUEST_FOCUS, string("startup-id"))
    notify = message(shell, wlproxy.GTK_SHELL_NOTIFY_LAUNCH, string("startup-id"))
    set_modal = message(surface, 1)
    assert f.requests(present0 + set_modal + present_now + request_focus + notify) == set_modal
    assert {"dropped gtk_surface1.present", "dropped gtk_surface1.request_focus", "dropped gtk_shell1.notify_launch"} <= set(logged)


def test_an_id_freed_by_delete_id_is_forgotten():
    f, _ = registered()
    _, surface = gtk_surface(f)
    f.events(delete_id(surface))
    reused = message(surface, wlproxy.GTK_SURFACE_PRESENT, b"\0" * 4)  # another object now: its opcode 3 is not present
    assert f.requests(reused) == reused


def test_a_live_object_id_given_again_closes_the_connection():
    """A gtk_shell1 bound with the registry's own id would make the filter take the registry for a shell, and pass the
    registry's events unfiltered: the hidden globals."""
    f, _ = registered()
    with pytest.raises(Closed, match="reused the live object id 2"):
        f.requests(bind(6, "gtk_shell1", 3, REG))
    f, _ = registered()
    f.requests(bind(6, "gtk_shell1", 3, 11))
    with pytest.raises(Closed, match="reused the live object id 11"):
        f.requests(message(11, wlproxy.GTK_SHELL_GET_GTK_SURFACE, struct.pack("=II", 11, 20)))


# -- framing -------------------------------------------------------------------------------------------------------------


def test_messages_split_anywhere_come_out_whole_and_in_order():
    stream = b"".join(global_event(*g) for g in OFFERED) + global_remove(4) + message(40, 0, b"\0" * 8)
    whole = registered()[0].events(stream)
    f = Filter(POLICY)
    f.requests(get_registry())
    out = b"".join(f.events(stream[i:i + 1]) for i in range(len(stream)))
    assert out == whole


@pytest.mark.parametrize("data", [
    struct.pack("=II", 5, (4 << 16)),  # size below 8
    struct.pack("=II", 5, (10 << 16)) + b"\0\0",  # not a multiple of 4
    struct.pack("=II", 0, (8 << 16)),  # object 0
    message(1, wlproxy.DISPLAY_GET_REGISTRY, struct.pack("=I", 0)),  # new id 0
    message(1, wlproxy.DISPLAY_GET_REGISTRY, struct.pack("=I", 0xFF000001)),  # a server id
    message(1, wlproxy.DISPLAY_GET_REGISTRY),  # arguments missing
    message(REG, wlproxy.REGISTRY_BIND, struct.pack("=I", 1) + struct.pack("=I", 400)),  # a string longer than the message
    message(REG, wlproxy.REGISTRY_BIND, struct.pack("=I", 1) + struct.pack("=I", 4) + b"wl_c" + struct.pack("=II", 1, 9)),  # no NUL
    message(REG, wlproxy.REGISTRY_BIND, struct.pack("=I", 1) + struct.pack("=I", 0) + struct.pack("=II", 1, 9)),  # empty
    message(REG, wlproxy.REGISTRY_BIND, struct.pack("=I", 1) + string("wl_\xe9") + struct.pack("=II", 1, 9)),  # not ASCII
], ids=["small", "unaligned", "object-0", "new-id-0", "server-id", "short", "long-string", "no-nul", "empty-string", "not-ascii"])
def test_a_malformed_request_closes_the_connection(data):
    f, _ = registered()
    with pytest.raises(Closed):
        f.requests(data)


def test_a_connection_may_hold_only_so_many_objects_the_filter_decodes():
    f, _ = registered()
    f.requests(b"".join(get_registry(100 + i) for i in range(wlproxy.MAX_OBJECTS - 1)))  # the registry of registered() too
    with pytest.raises(Closed, match="objects of one connection"):
        f.requests(get_registry(9000))


def test_a_name_from_the_wire_is_cut_and_printable_wherever_a_log_line_carries_it():
    lines = []
    f, _ = registered(log=lambda level, text: lines.append(text))
    name = "x\x1b[2J\n" + "y" * 300
    with pytest.raises(Closed) as raised:
        f.requests(bind(1, name, 1, 10))
    assert "\x1b" not in str(raised.value) and "\n" not in str(raised.value) and len(str(raised.value)) < 160
    f.events(global_event(40, name, 1))
    assert lines and all("\x1b" not in line and "\n" not in line and len(line) < 100 for line in lines)
    assert wlproxy.shorten("abc") == "abc"
    assert wlproxy.shorten("a" * 64) == "a" * 64 and wlproxy.shorten("a" * 65) == "a" * 61 + "..."


def test_small_writes_join_the_chunk_before_them_unless_descriptors_start_a_new_one():
    a, b = socket.socketpair()
    r, w = os.pipe()
    try:
        side = wlproxy.Side(a)
        for _ in range(1000):
            side.put(b"12345678", [])
        assert len(side.queue) == 1 and side.queued == 8000 and side.queued_fds == 0
        side.put(b"abcdefgh", [os.dup(r)])  # the side owns what it is given: it closes it once sent
        side.put(b"ijklmnop", [])
        assert len(side.queue) == 2 and side.queued == 8016 and side.queued_fds == 1
        assert not side.full()
        side.flush()
        assert side.queued == 0 and side.queued_fds == 0 and not side.queue
        data, got = b"", []
        while len(data) < 8016:
            chunk, fds, _flags, _addr = socket.recv_fds(b, 65536, 4)
            data += chunk
            got += fds
        assert data == b"12345678" * 1000 + b"abcdefgh" + b"ijklmnop" and len(got) == 1
        os.close(got[0])
        for _ in range(wlproxy.MAX_QUEUED_FDS + 1):
            side.put(b"x", [os.dup(r)])
        assert side.full()
        side.close()
        assert side.queued == 0 and side.queued_fds == 0
    finally:
        os.close(r)
        os.close(w)
        b.close()


def test_a_message_of_the_largest_size_the_wire_holds_goes_through_whole():
    big = message(9, 0, b"\x01" * (wlproxy.MAX_SIZE - 8))
    f = Filter(POLICY)
    out = b"".join(f.requests(big[i:i + 4096]) for i in range(0, len(big), 4096))
    assert out == big and not f.buf[True]


def test_fuzzed_streams_close_or_pass_and_never_show_a_hidden_global():
    """Random mutations of a registry, a bind and the focus requests, for a bounded time: the filter must raise Closed or
    forward, never hang, raise anything else, or let a hidden global through."""
    rng = random.Random(20261205)
    events = get_registry(), b"".join(global_event(*g) for g in OFFERED) + global_remove(4) + delete_id(12)
    requests = bind(1, "wl_compositor", 6, 10) + bind(6, "gtk_shell1", 3, 11) + message(11, 0, struct.pack("=II", 12, 20)) \
        + message(12, 3, b"\0" * 4) + message(11, 3, string("x"))
    deadline = time.monotonic() + 5
    runs = 0
    while time.monotonic() < deadline:
        runs += 1
        f = Filter(POLICY)
        f.requests(events[0])
        data = bytearray(events[1] if runs % 2 else requests)
        for _ in range(rng.randint(1, 8)):
            what = rng.random()
            pos = rng.randrange(len(data))
            if what < 0.5:
                data[pos] = rng.randrange(256)
            elif what < 0.75:
                del data[pos:pos + rng.randint(1, 8)]
            else:
                data[pos:pos] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 8)))
            if not data:
                break
        chunks, i = [], 0
        while i < len(data):  # cut anywhere, every byte kept
            n = rng.randint(1, 64)
            chunks.append(bytes(data[i:i + n]))
            i += n
        try:
            out = b"".join(f.events(c) if runs % 2 else f.requests(c) for c in chunks)
        except Closed:
            continue
        if runs % 2:
            pos = 0
            while pos + 8 <= len(out):
                obj, word = struct.unpack_from("=II", out, pos)
                size = word >> 16
                if obj == REG and word & 0xFFFF == 0 and size >= 16:
                    body = out[pos + 8:pos + size]
                    n = struct.unpack_from("=I", body, 4)[0]
                    name = body[8:8 + max(n - 1, 0)].decode("ascii", "replace")
                    assert not wayland.privileged({name}), name
                pos += size
    assert runs > 1000


# -- the opcodes ---------------------------------------------------------------------------------------------------------

WAYLAND_XML = Path("/usr/share/wayland/wayland.xml")


@pytest.mark.skipif(not WAYLAND_XML.is_file(), reason="wayland.xml is not installed (libwayland-dev, wayland-devel)")
def test_the_core_opcodes_are_those_of_wayland_xml():
    root = ET.parse(WAYLAND_XML).getroot()

    def opcode(interface, kind, name):
        node = root.find(f"interface[@name='{interface}']")
        return [m.get("name") for m in node.findall(kind)].index(name)

    assert opcode("wl_display", "request", "sync") == wlproxy.DISPLAY_SYNC
    assert opcode("wl_display", "request", "get_registry") == wlproxy.DISPLAY_GET_REGISTRY
    assert opcode("wl_display", "event", "error") == wlproxy.DISPLAY_ERROR
    assert opcode("wl_display", "event", "delete_id") == wlproxy.DISPLAY_DELETE_ID
    assert opcode("wl_registry", "request", "bind") == wlproxy.REGISTRY_BIND
    assert opcode("wl_registry", "event", "global") == wlproxy.REGISTRY_GLOBAL
    assert opcode("wl_registry", "event", "global_remove") == wlproxy.REGISTRY_GLOBAL_REMOVE
    invalid = root.find("interface[@name='wl_display']/enum[@name='error']/entry[@name='invalid_object']")
    assert int(invalid.get("value")) == wlproxy.ERROR_INVALID_OBJECT


def test_the_gtk_opcodes_are_those_the_focus_measurements_sent():
    """gtk-shell.xml is not installed by any distribution; tests/compositors/focus_client.py is the client that measured these
    requests on Mutter and Muffin, so its opcodes are the ones that took the focus."""
    text = (Path(__file__).parent / "compositors" / "focus_client.py").read_text()
    assert "c.send(gtk_surface, 3, struct.pack" in text and wlproxy.GTK_SURFACE_PRESENT == 3
    assert "c.send(gtk_shell, 3, string" in text and wlproxy.GTK_SHELL_NOTIFY_LAUNCH == 3
    assert "c.send(gtk_surface, 4, string" in text and wlproxy.GTK_SURFACE_REQUEST_FOCUS == 4
    assert "c.send(gtk_shell, 0, struct.pack" in text and wlproxy.GTK_SHELL_GET_GTK_SURFACE == 0


# -- the proxy process ---------------------------------------------------------------------------------------------------


class Compositor(threading.Thread):
    """Answers get_registry with OFFERED and sync with done; records the requests and the fds each connection sent."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.srv = socket.socket(socket.AF_UNIX)
        self.srv.bind(str(path))
        self.srv.listen(8)
        self.requests, self.fds = [], []

    def run(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    def serve(self, conn):
        buf = b""
        while True:
            try:
                data, anc, _, _ = conn.recvmsg(65536, socket.CMSG_SPACE(28 * 4))
            except OSError:
                return
            for _level, _kind, raw in anc:
                fds = array.array("i")
                fds.frombytes(raw[:len(raw) - len(raw) % 4])
                for fd in fds:
                    self.fds.append(os.fstat(fd).st_ino)
                    os.close(fd)
            if not data:
                return
            buf += data
            while len(buf) >= 8:
                obj, word = struct.unpack_from("=II", buf)
                size = word >> 16
                if len(buf) < size:
                    break
                body, buf = buf[8:size], buf[size:]
                self.requests.append((obj, word & 0xFFFF, body))
                if obj == 1 and word & 0xFFFF == 1:
                    reg = struct.unpack_from("=I", body)[0]
                    conn.sendall(b"".join(global_event(*g, registry=reg) for g in OFFERED))
                elif obj == 1 and word & 0xFFFF == 0:
                    conn.sendall(message(struct.unpack_from("=I", body)[0], 0, struct.pack("=I", 0)))


class Client:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(str(path))
        self.sock.settimeout(5)
        self.buf = b""

    def send(self, data, fds=()):
        anc = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds else []
        self.sock.sendmsg([data], anc)

    def roundtrip(self, callback=3):
        """Events up to the done of a sync; None when the connection closed first."""
        self.send(message(1, wlproxy.DISPLAY_SYNC, struct.pack("=I", callback)))
        out = b""
        while True:
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            out += chunk
            if any(obj == callback for obj, _op, _b in frames(out)):
                return out


@contextlib.contextmanager
def start_proxy(tmp_path, command):
    """Runs a proxy program (wlproxy.py, or the C++ prototype) against a fake compositor: yields (path of the proxy's
    socket, the compositor, the proxy's stderr lines, filled when it stops)."""
    upstream = tmp_path / "compositor"
    comp = Compositor(upstream)
    comp.start()
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(tmp_path / "proxy"))
    listener.listen(8)
    close_r, close_w = os.pipe()
    ready_r, ready_w = os.pipe()
    proc = subprocess.Popen([*command, json.dumps(wayland.policy()), str(listener.fileno()), str(upstream), str(close_r),
                             str(ready_w)], pass_fds=(listener.fileno(), close_r, ready_w), stderr=subprocess.PIPE, text=True)
    listener.close()
    os.close(close_r)
    os.close(ready_w)
    try:
        ready = select.select([ready_r], [], [], 10)[0] and os.read(ready_r, 1) == b"1"
    finally:
        os.close(ready_r)
    if not ready:  # no proxy, pipe or compositor left behind by the failure
        proc.kill()
        proc.communicate(timeout=5)
        os.close(close_w)
        comp.srv.close()
        pytest.fail("the proxy did not get ready")
    lines = []
    try:
        yield tmp_path / "proxy", comp, lines
    finally:
        os.close(close_w)
        _, err = proc.communicate(timeout=5)
        lines += err.splitlines()
        comp.srv.close()
    assert proc.returncode == 0


@pytest.fixture
def proxied(tmp_path):
    with start_proxy(tmp_path, [sys.executable, "-I", "-S", str(wayland.PROXY_SCRIPT)]) as running:
        yield running


def test_the_proxy_process_filters_the_registry_and_passes_fds_through(proxied):
    path, comp, _ = proxied
    c = Client(path)
    c.send(get_registry())
    out = c.roundtrip()
    assert set(globals_in(out)) == {"wl_compositor", "wl_shm", "xdg_wm_base", "gtk_shell1", "wl_seat"}
    r, w = os.pipe()
    try:
        c.send(message(30, 0, struct.pack("=I", 0)), fds=(r,))  # a request with an fd (as wl_shm.create_pool)
        assert c.roundtrip(4) is not None
        assert os.fstat(r).st_ino in comp.fds
    finally:
        os.close(r)
        os.close(w)


def test_a_guessed_bind_closes_only_that_client_with_a_protocol_error(proxied):
    path, comp, _ = proxied
    good, bad = Client(path), Client(path)
    for c in (good, bad):
        c.send(get_registry())
        c.roundtrip()
    bad.send(bind(4, "zwlr_screencopy_manager_v1", 1, 10))
    got = b""
    while True:
        chunk = bad.sock.recv(4096)
        if not chunk:
            break
        got += chunk
    assert frames(got)[-1][:2] == (1, wlproxy.DISPLAY_ERROR)
    assert good.roundtrip(5) is not None
    assert not any(obj == REG and op == wlproxy.REGISTRY_BIND for obj, op, _ in comp.requests)


def test_a_client_sending_garbage_is_dropped_and_the_proxy_keeps_serving(proxied):
    path, _, _ = proxied
    bad = Client(path)
    bad.send(struct.pack("=II", 0, 8 << 16))
    assert bad.sock.recv(4096) == b""
    good = Client(path)
    good.send(get_registry())
    assert good.roundtrip() is not None


@pytest.fixture(params=["python", "native"])
def program(request):
    """The proxy program: wlproxy.py, or the C++ prototype (the same fixes in both)."""
    if request.param == "python":
        return [sys.executable, "-I", "-S", str(wayland.PROXY_SCRIPT)]
    return [str(request.getfixturevalue("native_filter"))]


def test_descriptors_sent_with_a_message_that_ends_the_connection_are_closed(program, tmp_path):
    """Received, then refused with the bytes before a side took them: kept open, each refusal would leak them."""
    with start_proxy(tmp_path, program) as (path, _comp, _lines):
        c = Client(path)
        r, w = os.pipe()
        try:
            c.send(struct.pack("=II", 0, 8 << 16), fds=(w,))  # object 0: the filter ends the connection
            os.close(w)
            w = None
            assert c.sock.recv(4096) == b""
            ready, _, _ = select.select([r], [], [], 5)
            assert ready and os.read(r, 1) == b"", "the proxy still holds the descriptor"
        finally:
            os.close(r)
            if w is not None:
                os.close(w)


def test_a_compositor_whose_queue_is_full_stalls_nothing(program, tmp_path):
    """A connection the compositor cannot take now is refused; the proxy still stops when asked."""
    upstream = tmp_path / "compositor"
    full = socket.socket(socket.AF_UNIX)
    full.bind(str(upstream))
    full.listen(0)  # never accepts: its queue fills
    queued = []
    with contextlib.suppress(BlockingIOError):
        while True:
            s = socket.socket(socket.AF_UNIX)
            s.setblocking(False)
            queued.append(s)
            s.connect(str(upstream))
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(tmp_path / "proxy"))
    listener.listen(8)
    close_r, close_w = os.pipe()
    ready_r, ready_w = os.pipe()
    proc = subprocess.Popen([*program, json.dumps(wayland.policy()), str(listener.fileno()), str(upstream), str(close_r),
                             str(ready_w)], pass_fds=(listener.fileno(), close_r, ready_w), stderr=subprocess.PIPE, text=True)
    os.close(close_r)
    os.close(ready_w)
    try:
        assert select.select([ready_r], [], [], 10)[0] and os.read(ready_r, 1) == b"1"
        c = Client(tmp_path / "proxy")
        assert c.sock.recv(4096) == b""  # refused at once, not left waiting
        os.close(close_w)
        close_w = None
        _, err = proc.communicate(timeout=5)
        assert proc.returncode == 0 and "refused a connection" in err
    finally:
        proc.kill()
        proc.wait()
        if close_w is not None:
            os.close(close_w)
        os.close(ready_r)
        listener.close()
        for s in (*queued, full):
            s.close()


def test_a_proxy_that_cannot_watch_its_pipe_does_not_say_it_is_ready(program, tmp_path):
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(tmp_path / "proxy"))
    listener.listen(8)
    ready_r, ready_w = os.pipe()
    unused = -1  # never a descriptor
    proc = subprocess.Popen([*program, json.dumps(wayland.policy()), str(listener.fileno()), str(tmp_path / "compositor"),
                             str(unused), str(ready_w)], pass_fds=(listener.fileno(), ready_w), stderr=subprocess.PIPE)
    os.close(ready_w)
    try:
        assert select.select([ready_r], [], [], 10)[0] and os.read(ready_r, 1) == b""  # the end of the pipe, no ready byte
        assert proc.wait(timeout=5) != 0
    finally:
        proc.kill()
        proc.wait()
        os.close(ready_r)
        listener.close()


# -- the parts of the proxy that end a pair -----------------------------------------------------------------------------


def pair_of_sockets():
    a, b = socket.socketpair()
    c, d = socket.socketpair()
    return wlproxy.Pair(a, c, POLICY, lambda *_: None), (b, d)


def test_a_protocol_error_carries_no_descriptor_of_an_incomplete_event(tmp_path):
    proxy = wlproxy.Proxy(socket.socket(socket.AF_UNIX), str(tmp_path / "x"), POLICY, err=io.StringIO())
    pair, (app, compositor) = pair_of_sockets()
    r, w = os.pipe()
    pair.client.held = [w]  # came with an event of the compositor whose bytes are not all there yet
    proxy.pairs.add(pair)
    error = message(1, wlproxy.DISPLAY_ERROR, b"\0" * 8)
    proxy.drop(pair, "refused", error)
    for _ in range(50):  # what the drain still owes the app, if anything
        if not pair.client.queue:
            break
        proxy.ready(pair, pair.client, wlproxy.selectors.EVENT_WRITE)
    app.settimeout(5)
    data, anc, _, _ = app.recvmsg(4096, socket.CMSG_SPACE(4 * 4))
    try:
        assert data == error
        assert anc == [], "the error carried a descriptor the app was never sent a message for"
    finally:
        for _lvl, _kind, raw in anc:
            for fd in array.array("i", raw[: len(raw) - len(raw) % 4]):
                os.close(fd)
        os.close(r)
        with contextlib.suppress(OSError):
            os.close(w)
        app.close()
        compositor.close()


def test_the_open_side_of_an_ended_pair_gets_nothing_after_its_grace(tmp_path):
    proxy = wlproxy.Proxy(socket.socket(socket.AF_UNIX), str(tmp_path / "x"), POLICY, err=io.StringIO())
    pair, (app, _compositor) = pair_of_sockets()
    pair.client.put(b"late", [])
    pair.draining, pair.deadline = pair.client, time.monotonic() - 1  # the grace ran out before this event is handled
    proxy.pairs.add(pair)
    proxy.draining.add(pair)
    proxy.ready(pair, pair.client, wlproxy.selectors.EVENT_WRITE)
    app.settimeout(5)
    assert app.recv(16) == b""  # closed, and nothing was written before
    assert pair not in proxy.pairs


# -- the C++ prototype (native/wlfilter/) makes the same decisions ----------------------------------------------------

NATIVE = Path(__file__).resolve().parents[1] / "native" / "wlfilter"


def sessions():
    """Byte streams of whole sessions, as (direction, bytes) steps: 'C' from the client, 'S' from the compositor."""
    registry = [("C", get_registry()), ("S", b"".join(global_event(*g) for g in OFFERED))]
    shell = bind(6, "gtk_shell1", 3, 11)
    focus = (message(11, 0, struct.pack("=II", 12, 20)) + message(12, 3, b"\0" * 4) + message(12, 1)
             + message(12, 4, string("x")) + message(11, 3, string("y")))
    fixed = [
        registry + [("C", bind(1, "wl_compositor", 6, 10) + shell + focus), ("S", global_remove(4) + global_remove(1))],
        registry + [("C", bind(4, "zwlr_screencopy_manager_v1", 1, 10))],
        registry + [("C", bind(6, "gtk_shell1", 8, 10))],
        registry + [("C", shell + focus[:13]), ("C", focus[13:]), ("S", delete_id(12)), ("C", message(12, 3, b"\0" * 4))],
        registry + [("S", global_event(1, "wl_shm", 1))],
        [("C", struct.pack("=II", 5, 4 << 16))],
        [("C", message(1, 1, struct.pack("=I", 0xFF000001)))],
        registry + [("C", message(REG, 0, struct.pack("=I", 1) + struct.pack("=I", 4) + b"wl_c" + struct.pack("=II", 1, 9)))],
        # more objects than a connection may hold, in one step and in two
        registry + [("C", b"".join(get_registry(100 + i) for i in range(wlproxy.MAX_OBJECTS + 4)))],
        registry + [("C", b"".join(get_registry(100 + i) for i in range(wlproxy.MAX_OBJECTS // 2))),
                    ("C", b"".join(get_registry(10000 + i) for i in range(wlproxy.MAX_OBJECTS // 2 + 4)))],
        # an interface name that is long and not printable: its reason is cut and clean in both
        registry + [("C", bind(1, "x\x1b[2J" + "y" * 300, 1, 10))],
        # a live id given again: the registry's, then a shell's
        registry + [("C", bind(6, "gtk_shell1", 3, REG))],
        registry + [("C", shell + message(11, 0, struct.pack("=II", 11, 20)))],
    ]
    rng = random.Random(7)
    fuzzed = []
    for _ in range(300):
        steps = []
        for direction, data in fixed[0]:
            data = bytearray(data)
            for _ in range(rng.randint(0, 3)):
                pos = rng.randrange(len(data))
                data[pos] = rng.randrange(256)
            cut = rng.randrange(len(data) + 1)
            steps += [(direction, bytes(data[:cut])), (direction, bytes(data[cut:]))]
        fuzzed.append(steps)
    return fixed + fuzzed


def python_streams(steps, policy):
    """What wlfilter --streams prints, computed by the Python filter."""
    f, out = Filter(policy), b""
    for direction, data in steps:
        try:
            got = f.requests(data) if direction == "C" else f.events(data)
        except Closed as e:
            reason = str(e).encode()
            return out + b"X" + struct.pack("=I", len(reason)) + reason
        out += direction.encode() + struct.pack("=I", len(got)) + got
    return out


@pytest.fixture(scope="module")
def native_filter(tmp_path_factory):
    if not shutil.which("g++") or not shutil.which("make"):
        pytest.skip("g++ or make is not installed (tests/vm/packages.txt has them)")
    out = tmp_path_factory.mktemp("wlfilter") / "wlfilter"
    proc = subprocess.run(["make", "-s", "-C", str(NATIVE), f"OUT={out}"], capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    return out


@pytest.mark.parametrize("full", [False, True], ids=["default", "full_wayland"])
def test_the_cpp_prototype_forwards_and_closes_exactly_as_the_python_filter(native_filter, full):
    policy_json = json.dumps(wayland.policy(full))
    policy = Policy(json.loads(policy_json))
    for i, steps in enumerate(sessions()):
        records = b"".join(d.encode() + struct.pack("=I", len(data)) + data for d, data in steps)
        proc = subprocess.run([str(native_filter), "--streams", policy_json], input=records, capture_output=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout == python_streams(steps, policy), f"session {i}"


def test_the_cpp_prototype_serves_clients_like_the_python_proxy(native_filter, tmp_path):
    with start_proxy(tmp_path, [str(native_filter)]) as (path, comp, lines):
        c, bad = Client(path), Client(path)
        c.send(get_registry())
        assert set(globals_in(c.roundtrip())) == {"wl_compositor", "wl_shm", "xdg_wm_base", "gtk_shell1", "wl_seat"}
        r, w = os.pipe()
        try:
            c.send(message(30, 0, struct.pack("=I", 0)), fds=(r,))
            assert c.roundtrip(4) is not None and os.fstat(r).st_ino in comp.fds
        finally:
            os.close(r)
            os.close(w)
        bad.send(get_registry())
        bad.roundtrip()
        bad.send(bind(4, "zwlr_screencopy_manager_v1", 1, 10))
        got = b""
        while chunk := bad.sock.recv(4096):
            got += chunk
        assert frames(got)[-1][:2] == (1, wlproxy.DISPLAY_ERROR)
        assert c.roundtrip(5) is not None
    assert any("closed a Wayland connection of the app" in line and "did not show it" in line for line in lines)


# -- the jailed proxy under a real compositor ----------------------------------------------------------------------------


@integration
@pytest.mark.skipif(not shutil.which("sway") or not shutil.which("weston-simple-shm"), reason="sway or weston-simple-shm not installed")
def test_the_jailed_proxy_hides_sways_privileged_globals_and_an_app_draws_through_it(sandbox):
    rt = Path(f"/run/user/{os.getuid()}")
    if not rt.is_dir():
        pytest.skip("no /run/user/<uid> in this session")
    (sandbox / "sway.conf").write_text("")
    before = set(rt.glob("wayland-*"))
    with open(sandbox / "sway.log", "w") as log:
        sway = subprocess.Popen(["sway", "-c", str(sandbox / "sway.conf")],
                                env={"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(rt), "WLR_BACKENDS": "headless",
                                     "WLR_LIBINPUT_NO_DEVICES": "1", "WLR_RENDERER": "pixman"}, stdout=log, stderr=log)
    try:
        name = None
        for _ in range(100):
            new = [p for p in rt.glob("wayland-*") if p not in before and not p.name.endswith(".lock")]
            if new:
                name = new[0].name
                break
            time.sleep(0.1)
        if name is None:
            pytest.skip("sway headless did not start: " + (sandbox / "sway.log").read_text()[-300:])
        time.sleep(0.5)
        env = {"XDG_RUNTIME_DIR": str(rt), "WAYLAND_DISPLAY": name}
        own = wayland.registry(env)
        assert "zwlr_screencopy_manager_v1" in own
        warnings = []
        with wayland.FilteringProxy(rt / name, str(rt), warn=warnings.append) as path:
            seen = wayland.registry({"XDG_RUNTIME_DIR": str(Path(path).parent), "WAYLAND_DISPLAY": "wayland-0"})
            assert "wl_compositor" in seen and not wayland.privileged(seen)
            kw = build(sandbox, rt, audio=False)
            kw["host_env"] = env
            (kw["root"] / "AppRun").write_text("#!/bin/sh\nexec /usr/bin/timeout 3 /usr/bin/weston-simple-shm\n")
            (kw["root"] / "AppRun").chmod(0o755)
            proc = jail.supervise([jail.find_bwrap(), *runtimejail.runtime_args(**kw, wayland_socket=path)], timeout=30)
            assert proc.returncode == 124, proc.stderr  # still drawing at the timeout
        assert not Path(path).parent.exists()
        assert warnings == []
    finally:
        sway.terminate()
        sway.wait(timeout=10)
