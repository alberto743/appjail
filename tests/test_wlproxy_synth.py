# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Both implementations of the filtering Wayland proxy (wlproxy.py and the C++ prototype) between synthetic peers
(tests/wlsynth.py): a scriptable server that speaks the wire protocol and clients that check what comes out.

* consistency: what a client sees of the registry is what the policy shows of what the server offers, for random sets of
  globals announced at the start and later, on two registries; a bind passes exactly when the policy says so;
* coherence: requests and events the proxy does not decode pass byte for byte, cut anywhere, with their file descriptors
  in order and never after their message; the focus requests are dropped on the objects they belong to and nowhere else,
  and an id freed by delete_id is forgotten; the two implementations end fuzzed sessions alike;
* robustness: the largest message and the most descriptors pass, one more closes; a client or a compositor that does
  not read holds back only its own pair, with bounded memory; a peer that closes, hangs up or floods ends only its own
  pair; the close pipe ends the proxy at once; thousands of connections leave no descriptor and little memory behind.
"""

import contextlib
import os
import random
import shutil
import socket
import struct
import tempfile
import threading
import time
from pathlib import Path

import pytest

from appjail import wayland, wlproxy

from . import wlsynth as ws
from .helpers import integration

POLICY = wlproxy.Policy(wayland.policy())
CMD = ws.COMMAND_BASE  # a command object of the server
SINK = ws.SINK_BASE
GLOBALS = [(1, "wl_compositor", 6), (2, "wl_shm", 2), (3, "xdg_wm_base", 7), (4, "zwlr_screencopy_manager_v1", 3),
           (5, "gtk_shell1", 9), (6, "wl_seat", 9), (7, "wl_data_device_manager", 3), (8, "zwlr_data_control_manager_v1", 2),
           (9, "appjail_unknown_v1", 1), (10, "wl_output", 4), (11, "zwp_text_input_manager_v3", 1)]


@pytest.fixture(scope="session")
def native(tmp_path_factory):
    return ws.build_native(tmp_path_factory.mktemp("wlfilter"))


@pytest.fixture(params=["python", "cpp"])
def impl(request):
    native = request.getfixturevalue("native") if request.param == "cpp" else None  # a failed build is not the Python proxy's
    if request.param == "cpp" and native is None:
        pytest.skip("no C++ compiler: the prototype is not built")
    return ws.command(request.param, native)


@pytest.fixture
def short_dir():
    """A directory with a short path: a socket path holds at most 107 bytes."""
    d = Path(tempfile.mkdtemp(prefix="wls", dir="/tmp"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def server(short_dir):
    with ws.Server(short_dir / "server", GLOBALS) as s:
        yield s


@pytest.fixture
def proxy(impl, server, short_dir):
    with ws.ProxyProcess(impl, server.path, short_dir) as p:
        yield p
    assert p.proc.returncode == 0, p.lines[-5:]


def test_a_server_that_does_not_record_forgets_the_connections_that_closed(short_dir):
    """The benchmark's server must not slow down with the history of its connections: it walks the ones it holds."""
    with ws.Server(short_dir / "server", GLOBALS, record=False) as quiet, \
            ws.Server(short_dir / "recording", GLOBALS) as recording:
        for server in (quiet, recording):
            for _ in range(20):
                with ws.Peer(server.path) as c:
                    c.send(ws.get_registry(2))
                    assert c.roundtrip() is not None
        assert quiet.wait(lambda: not quiet.conns)
        assert len(recording.conns) == 20  # conn(index) still reaches each, as the tests rely on


def registered(proxy, registry=2):
    """A client with a registry, after a round trip: (peer, its messages so far)."""
    c = ws.Peer(proxy.path)
    c.send(ws.get_registry(registry))
    got = c.roundtrip()
    assert got is not None
    return c, got


@pytest.fixture
def fds_of():
    """fds_of(n): n descriptors, each of a file of its own (the two ends of a pipe have one inode, so a swapped pair would
    not show): [(fd, inode)]. They are closed when the test ends, however it ends."""
    opened = []

    def make(n):
        fds = [os.memfd_create("appjail-test") for _ in range(n)]
        opened.extend(fds)
        return [(fd, os.fstat(fd).st_ino) for fd in fds]
    yield make
    for fd in opened:
        os.close(fd)


def logged(proxy, text, timeout=3.0):
    """Whether the proxy printed a line with this text (the relay thread reads its stderr a moment after)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if any(text in line for line in proxy.lines):
            return True
        time.sleep(0.02)
    return False


def latency(proxy, rounds=20):
    """The slowest of `rounds` sync round trips of a new client."""
    with ws.Peer(proxy.path, timeout=5) as c:
        worst = 0.0
        for i in range(rounds):
            t = time.perf_counter()
            assert c.roundtrip(callback=100 + i) is not None
            worst = max(worst, time.perf_counter() - t)
        return worst


# -- coherence: what the proxy does not decode passes as it is ------------------------------------------------------------


@pytest.mark.parametrize("seed", range(4))
def test_requests_pass_byte_for_byte_cut_anywhere_with_their_fds_in_order(proxy, server, fds_of, seed):
    rng = random.Random(seed)
    c = ws.Peer(proxy.path)
    sent = bytearray()
    marks = []  # (end of the message in the stream, [inodes])
    preamble = ws.get_registry(2)
    c.send(preamble)
    sent += preamble
    for _ in range(300):
        body = rng.randbytes(rng.randrange(0, 2048) // 4 * 4)
        data = wlproxy.message(SINK + rng.randrange(1000), rng.randrange(64), body)
        fds = fds_of(rng.choice((0, 0, 0, 1, 2, 3)))
        chunks = None if rng.random() < 0.5 else [rng.choice((1, 3, 7, 64, 500)) for _ in range(len(data))]
        c.send(data, [fd for fd, _ in fds], chunks)
        sent += data
        if fds:
            marks.append((len(sent), [ino for _, ino in fds]))
    final = ws.sync(77)
    c.send(final)
    sent += final
    assert c.until(lambda m: any(o == 77 for o, _op, _b in m)) is not None
    conn = server.conn()
    assert server.wait(lambda: conn.count >= len(sent))
    assert bytes(conn.received) == bytes(sent)
    arrived = [(pos, ino) for pos, inos in conn.fd_marks for ino in inos]
    expected = [(end, ino) for end, inos in marks for ino in inos]
    assert [ino for _, ino in arrived] == [ino for _, ino in expected]
    # the read that brought each descriptor began before the end of its message (libwayland needs no more)
    assert all(pos < end for (pos, _), (end, _) in zip(arrived, expected, strict=True)), "a descriptor came after its message"
    c.close()


@pytest.mark.parametrize("seed", range(3))
def test_events_pass_byte_for_byte_with_their_fds_in_order(proxy, server, fds_of, seed):
    rng = random.Random(seed)
    c, _ = registered(proxy)
    expected, inodes = [], []
    for i in range(120):
        obj = CMD + rng.randrange(50)
        if rng.random() < 0.7:
            payload = rng.randbytes(rng.randrange(0, 1024) // 4 * 4)
            fds = fds_of(rng.choice((0, 1, 2, 4)))
            c.send(ws.echo(obj, len(fds), payload), [fd for fd, _ in fds])
            expected.append(wlproxy.message(obj, ws.ECHO, ws.u32(len(fds)) + payload))
            inodes += [ino for _, ino in fds]
        else:
            count, size = rng.randrange(1, 200), rng.randrange(12, 2048) // 4 * 4
            c.send(ws.flood(obj, count, size))
            expected += [wlproxy.message(obj, ws.FLOOD_EVENT, ws.u32(seq) + bytes(size - 12)) for seq in range(count)]
        if i % 40 == 0:
            time.sleep(0.01)
    start = c.count - len(c.inbuf)
    got = c.until(lambda m: sum(1 for o, _op, _b in m if o >= CMD) >= len(expected))
    assert got is not None
    events = [wlproxy.message(o, op, b) for o, op, b in got if o >= CMD]
    assert events == expected
    received = [os.fstat(fd).st_ino for _, fd in c.fds]
    assert received == inodes
    # each descriptor came no later than the echo event that carries it
    ends, pos = [], start
    for data in expected:
        pos += len(data)
        n = struct.unpack_from("=I", data, 8)[0] if struct.unpack_from("=I", data, 4)[0] & 0xFFFF == ws.ECHO else 0
        ends += [pos] * n
    assert all(at < end for (at, _), end in zip(c.fds, ends, strict=True))
    c.close()


def test_a_message_of_the_largest_size_passes_whole_both_ways_with_the_most_fds(proxy, server, fds_of):
    c, _ = registered(proxy)
    fds = fds_of(wlproxy.MAX_FDS)
    payload = bytes(range(256)) * ((wlproxy.MAX_SIZE - 12) // 256) + bytes((wlproxy.MAX_SIZE - 12) % 256)
    request = ws.echo(CMD, len(fds), payload)
    assert len(request) == wlproxy.MAX_SIZE
    c.send(request, [fd for fd, _ in fds])
    got = c.until(lambda m: any(o == CMD for o, _op, _b in m))
    assert got is not None
    assert [wlproxy.message(o, op, b) for o, op, b in got if o == CMD] == [request]
    assert [os.fstat(fd).st_ino for _, fd in c.fds] == [ino for _, ino in fds]
    assert server.conn().received.endswith(request)
    c.close()


def test_one_descriptor_more_than_the_protocol_sends_at_once_closes_only_that_client(proxy, fds_of):
    bad, _ = registered(proxy)
    fds = fds_of(wlproxy.MAX_FDS + 1)
    bad.send(wlproxy.message(SINK, 0, b""), [fd for fd, _ in fds])
    _, ended = bad.closed(5)
    assert ended
    assert latency(proxy, 3) < 1.0
    assert logged(proxy, "more file descriptors in one batch")


@pytest.mark.parametrize("batches,closes", [(4, False), (5, True)])
def test_descriptors_waiting_for_their_message_are_bounded(proxy, server, fds_of, batches, closes):
    """Each batch of 28 fds comes with a piece of one large message: the proxy holds them until the message is whole,
    up to 112; one batch more means no message carries them."""
    c, _ = registered(proxy)
    data = wlproxy.message(SINK, 1, bytes(4096))
    for i in range(batches):
        fds = fds_of(wlproxy.MAX_FDS)
        c.send(data[i * 16:(i + 1) * 16], [fd for fd, _ in fds])
        time.sleep(0.05)  # one read per batch
    with contextlib.suppress(OSError):
        c.send(data[batches * 16:])
    if closes:
        _, ended = c.closed(5)
        assert ended
    else:
        assert c.roundtrip() is not None
        assert sum(len(inos) for _pos, inos in server.conn().fd_marks) == batches * wlproxy.MAX_FDS
        assert server.conn().received.endswith(data + ws.sync(0x00FFFF00))
    c.close()


# -- consistency: the registry and the binds follow the policy -------------------------------------------------------------

ALLOWED = sorted(POLICY.allowed)
PRIVILEGED = sorted({name for names in wayland.PRIVILEGED.values() for name in names})


def random_globals(rng, count, first_name):
    out = []
    for name in range(first_name, first_name + count):
        pick = rng.random()
        interface = (rng.choice(ALLOWED) if pick < 0.6 else rng.choice(PRIVILEGED) if pick < 0.85
                     else f"appjail_unknown_{rng.randrange(100)}_v1")
        out.append((name, interface, rng.randrange(1, 12)))
    return out


def policy_view(globals_):
    """{name: (interface, version)} the policy shows of these globals."""
    return {n: (i, POLICY.shown(i, v)) for n, i, v in globals_ if POLICY.shown(i, v)}


@pytest.mark.parametrize("seed", range(12))
def test_each_registry_shows_what_the_policy_shows_of_globals_announced_and_removed(impl, short_dir, seed):
    rng = random.Random(seed)
    first = random_globals(rng, rng.randrange(0, 40), 1)
    # a name is announced once: names, not interfaces, are unique
    with ws.Server(short_dir / "server", first) as server, ws.ProxyProcess(impl, server.path, short_dir) as proxy:
        c = ws.Peer(proxy.path)
        c.send(ws.get_registry(2) + ws.get_registry(3))
        seen = c.roundtrip()
        later = random_globals(rng, 15, 100)
        for g in later:
            c.send(ws.announce(CMD, *g))
        gone = rng.sample([n for n, _i, _v in first + later], k=min(10, len(first + later)))
        for name in gone:
            c.send(ws.remove(CMD, name))
        seen += c.roundtrip(callback=50)
        expected = policy_view(first + later)
        for name in gone:
            expected.pop(name, None)
        for registry in (2, 3):
            assert ws.registry_view(seen, registry) == expected
        shown_events = [b for o, op, b in seen if o in (2, 3) and op == wlproxy.REGISTRY_GLOBAL]
        assert all(POLICY.shown(ws.parse_string(b, 4)[0], 1) for b in shown_events)
        removed = {struct.unpack_from("=I", b)[0] for o, op, b in seen if o in (2, 3) and op == wlproxy.REGISTRY_GLOBAL_REMOVE}
        assert removed == {n for n in gone if n in policy_view(first + later)}, "a remove of a hidden name reached the client"
        assert not any(line.startswith("warning") for line in proxy.lines)
        c.close()


def bind_cases():
    cases = []
    for name, interface, version in GLOBALS:
        shown = POLICY.shown(interface, version)
        if shown:
            cases += [(name, interface, 1, True), (name, interface, shown, True), (name, interface, shown + 1, False),
                      (name, interface, 0, False), (name, "wl_shm" if interface != "wl_shm" else "wl_seat", 1, False)]
        else:
            cases.append((name, interface, 1, False))
    cases.append((99, "wl_compositor", 1, False))  # a name never announced
    return cases


@pytest.mark.parametrize("name,interface,version,passes", bind_cases())
def test_a_bind_passes_exactly_when_the_policy_shows_that_global_at_that_version(proxy, server, name, interface, version, passes):
    c, _ = registered(proxy)
    c.send(ws.bind(2, name, interface, version, 40))
    if passes:
        assert c.roundtrip() is not None
        assert server.conn().binds == [(name, interface, version, 40)]
    else:
        got, ended = c.closed(5)
        assert ended
        assert ws.display_error(got) == (2, 0, f"appjail: invalid global {name}")
        assert server.wait(lambda: server.conn().eof)
        assert server.conn().binds == []
    c.close()


def test_a_name_announced_again_under_another_interface_ends_the_connection(proxy):
    c, _ = registered(proxy)
    c.send(ws.announce(CMD, 1, "wl_seat", 1))  # name 1 is wl_compositor
    _, ended = c.closed(5)
    assert ended
    assert logged(proxy, "announced one global name twice")


def test_focus_requests_are_dropped_on_their_objects_only_and_a_freed_id_is_forgotten(proxy, server):
    c, _ = registered(proxy)
    shell, surface, wl_surface = 10, 11, 12
    c.send(ws.bind(2, 5, "gtk_shell1", 5, shell))
    c.send(wlproxy.message(shell, wlproxy.GTK_SHELL_GET_GTK_SURFACE, ws.u32(surface, wl_surface)))
    for op in range(6):
        c.send(wlproxy.message(surface, op, ws.u32(0)))
    c.send(wlproxy.message(shell, 1, ws.u32(0)) + wlproxy.message(shell, wlproxy.GTK_SHELL_NOTIFY_LAUNCH, wlproxy.string("id")))
    c.send(wlproxy.message(wl_surface, 3, ws.u32(0)))  # wl_surface.frame: the opcode of present, on another object
    assert c.roundtrip() is not None
    # the compositor frees both ids; the client reuses them for other objects, where opcode 3 is an ordinary request
    c.send(ws.delete(CMD, surface) + ws.delete(CMD, shell))
    assert c.roundtrip(callback=60) is not None
    c.send(wlproxy.message(surface, 3, ws.u32(1)) + wlproxy.message(shell, 3, ws.u32(2)))
    assert c.roundtrip(callback=61) is not None
    seen = [(o, op) for o, op, _b in ws.frames(server.conn().received) if o in (shell, surface, wl_surface)]
    assert seen == [(shell, 0), (surface, 0), (surface, 1), (surface, 2), (surface, 5), (shell, 1), (wl_surface, 3),
                    (surface, 3), (shell, 3)]
    c.close()


# -- robustness ----------------------------------------------------------------------------------------------------------


def test_a_client_that_does_not_read_holds_back_only_its_own_pair_with_bounded_memory(proxy):
    slow, _ = registered(proxy)
    base = proxy.status("VmRSS")
    count, size = 8192, 4096  # 32 MiB of events
    slow.send(ws.flood(CMD, count, size))
    time.sleep(1.5)
    assert latency(proxy) < 0.5, "another client waited for the slow one"
    grown = proxy.status("VmRSS") - base
    assert grown < 24 * 1024, f"the proxy grew by {grown} KiB for one slow client"
    got = slow.until(lambda m: sum(1 for o, _op, _b in m if o == CMD) >= count, timeout=60)
    assert got is not None
    seqs = [struct.unpack_from("=I", b)[0] for o, _op, b in got if o == CMD]
    assert seqs == list(range(count))
    slow.close()


def test_a_compositor_that_does_not_read_holds_back_only_its_own_pair_with_bounded_memory(proxy, server):
    c, _ = registered(proxy)
    c.send(ws.pause(CMD, 3000))  # the server stops reading this connection for 3 s
    base = proxy.status("VmRSS")
    data = wlproxy.message(SINK, 0, bytes(4088)) * 8192  # 32 MiB of requests
    c.sock.settimeout(30)
    sender = threading.Thread(target=c.sock.sendall, args=(data,), daemon=True)
    sender.start()
    time.sleep(1.5)
    assert latency(proxy) < 0.5
    grown = proxy.status("VmRSS") - base
    assert grown < 24 * 1024, f"the proxy grew by {grown} KiB for one slow compositor"
    sender.join(30)
    conn = server.conn(0)
    assert server.wait(lambda: conn.count >= len(data), timeout=30)
    c.close()


def test_descriptors_waiting_for_a_compositor_that_does_not_read_are_bounded(proxy, server, fds_of):
    """Each is open in the proxy until it is sent: without a bound a client could use up the proxy's descriptors."""
    c, _ = registered(proxy)
    c.send(ws.pause(CMD, 3000))
    base = proxy.open_fds()
    count = 3000
    fd = fds_of(1)[0][0]
    c.sock.settimeout(30)

    def send_all():
        with contextlib.suppress(OSError):
            for _ in range(count):
                c.send(wlproxy.message(SINK, 0), (fd,))
    sender = threading.Thread(target=send_all, daemon=True)
    sender.start()
    time.sleep(1.5)
    held = proxy.open_fds() - base
    assert held <= wlproxy.MAX_QUEUED_FDS + 3 * wlproxy.MAX_FDS, f"{held} descriptors waited in the proxy"
    assert latency(proxy) < 0.5, "another client waited for the stalled one"
    sender.join(60)
    conn = server.conn(0)
    assert server.wait(lambda: sum(len(inodes) for _pos, inodes in conn.fd_marks) >= count, timeout=30)
    assert proxy.open_fds() - base <= 8
    c.close()


def test_a_client_that_writes_a_message_at_a_time_to_a_stalled_compositor_costs_little_memory(proxy, server):
    c, _ = registered(proxy)
    c.send(ws.pause(CMD, 6000))
    base = proxy.status("VmHWM")
    message = wlproxy.message(SINK, 0)  # 8 bytes: the least a message is
    count = 300000
    c.sock.settimeout(60)

    def send_all():
        with contextlib.suppress(OSError):
            for _ in range(count):
                c.sock.send(message)
    sender = threading.Thread(target=send_all, daemon=True)
    sender.start()
    sender.join(60)
    grown = proxy.status("VmHWM") - base  # the peak: the queue may have drained by now
    assert grown < 16 * 1024, f"the proxy grew by {grown} KiB to queue {count * 8 // 1024} KiB"
    conn = server.conn(0)
    assert server.wait(lambda: conn.count >= count * 8 + len(ws.pause(CMD, 0)) + 12, timeout=30)
    c.close()


@pytest.mark.skipif(not shutil.which("prlimit"), reason="prlimit (util-linux) is not installed")
def test_a_proxy_out_of_descriptors_refuses_connections_and_serves_again_when_some_end(impl, server, short_dir):
    with ws.ProxyProcess(["prlimit", "--nofile=24", *impl], server.path, short_dir) as proxy:
        clients = []
        for _ in range(30):  # a pair takes two descriptors: the proxy cannot hold them all
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(str(proxy.path))
            clients.append(s)
        time.sleep(1.0)
        assert proxy.alive(), proxy.lines[-3:]
        assert logged(proxy, "out of file descriptors")
        before = proxy.cpu()
        time.sleep(1.0)
        assert proxy.cpu() - before < 0.3, "the proxy spins while it is out of descriptors"
        for s in clients:
            s.close()
        time.sleep(0.3)
        c, _ = registered(proxy)  # served again
        c.close()
        assert proxy.alive()
    assert proxy.proc.returncode == 0, proxy.lines[-3:]


@pytest.mark.parametrize("how", ["hang up", "post an error"])
def test_a_compositor_ending_a_pair_whose_client_does_not_read_stalls_no_one(proxy, how):
    slow, _ = registered(proxy)
    slow.send(ws.flood(CMD, 4096, 4096))
    time.sleep(0.5)  # the events wait in the proxy: a server that hangs up drops what it has not sent
    slow.send(ws.hangup(CMD) if how == "hang up" else ws.post_error(CMD))
    time.sleep(0.2)
    assert latency(proxy, 30) < 0.5, "the proxy waited for a client that does not read"
    _, ended = slow.closed(20)
    assert ended, "the client of a closed pair was never closed"
    assert proxy.alive()
    slow.close()


def test_a_compositors_error_reaches_the_client_even_when_the_client_keeps_writing_after_it(proxy):
    """The compositor posts an error and closes; the client's next requests cannot be written (EPIPE): that is the end
    of the compositor's side, and the error must still reach the client."""
    for attempt in range(20):
        c, _ = registered(proxy)
        c.send(ws.post_error(CMD, 3))
        burst = wlproxy.message(SINK, 0, bytes(56)) * 64
        with contextlib.suppress(OSError):
            for _ in range(200):
                c.send(burst)
        got, ended = c.closed(5)
        assert ended
        assert ws.display_error(got) == (CMD, 3, "synthetic error"), f"attempt {attempt}: the error was lost"
        c.close()


def test_a_client_refused_while_its_events_wait_unread_stalls_no_one(proxy):
    slow, _ = registered(proxy)
    slow.send(ws.flood(CMD, 4096, 4096))
    time.sleep(0.5)
    slow.send(ws.bind(2, 4, "zwlr_screencopy_manager_v1", 1, 40))
    time.sleep(0.2)
    assert latency(proxy, 3) < 0.5, "the proxy waited for a refused client that does not read"  # three: all of them within CLOSE_GRACE
    got, ended = slow.closed(20)  # read within the grace: the events queued before, then the error, then the end
    assert ended
    assert got[-1][:2] == (1, wlproxy.DISPLAY_ERROR)
    assert ws.display_error(got) == (2, 0, "appjail: invalid global 4")
    slow.close()


def test_a_client_closing_in_the_middle_of_a_message_or_a_flood_ends_only_its_pair(proxy, server):
    before = proxy.open_fds()
    half, _ = registered(proxy)
    half.send(wlproxy.message(SINK, 0, bytes(64))[:30])
    half.close()
    flooded, _ = registered(proxy)
    flooded.send(ws.flood(CMD, 8192, 4096))
    flooded.read(2)
    flooded.close()  # the proxy writes into a closed socket: EPIPE, never SIGPIPE
    assert server.wait(lambda: sum(1 for c in server.conns if c.eof) == 2, timeout=10)
    assert proxy.alive()
    assert latency(proxy, 3) < 1.0
    deadline = time.monotonic() + 5
    while proxy.open_fds() != before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert proxy.open_fds() == before


def test_a_compositor_that_is_gone_ends_each_new_client_and_one_that_returns_is_served(impl, short_dir):
    path = short_dir / "server"
    server = ws.Server(path, GLOBALS).start()
    with ws.ProxyProcess(impl, path, short_dir) as proxy:
        c, _ = registered(proxy)
        server.stop()
        _, ended = c.closed(5)
        assert ended
        late = ws.Peer(proxy.path)
        _, ended = late.closed(5)
        assert ended
        assert logged(proxy, "the compositor refused a connection")
        with ws.Server(path, GLOBALS):
            again, got = registered(proxy)
            assert ws.registry_view(got, 2) == policy_view(GLOBALS)
            again.close()
        c.close()
        late.close()


def test_the_close_pipe_ends_the_proxy_at_once_with_clients_connected(proxy):
    clients = [registered(proxy)[0] for _ in range(40)]
    clients[0].send(ws.flood(CMD, 4096, 4096))  # and one that does not read
    time.sleep(0.5)
    took, code = proxy.stop()
    assert code == 0
    assert took < 1.5
    for c in clients:
        _, ended = c.closed(5)
        assert ended
        c.close()


def test_many_clients_at_once_each_get_exactly_their_own_bytes_and_a_bad_one_ends_only_itself(proxy, server):
    failures, bad_ended = [], []

    def good(i):
        rng = random.Random(i)
        try:
            with ws.Peer(proxy.path, timeout=20) as c:
                c.send(ws.get_registry(2))
                expected = []
                for _ in range(30):
                    obj = CMD + i
                    payload = rng.randbytes(rng.randrange(0, 512) // 4 * 4)
                    c.send(ws.echo(obj, 0, payload))
                    expected.append((obj, ws.ECHO, ws.u32(0) + payload))
                    count = rng.randrange(1, 50)
                    c.send(ws.flood(obj, count, 64))
                    expected += [(obj, ws.FLOOD_EVENT, ws.u32(seq) + bytes(52)) for seq in range(count)]
                got = c.until(lambda m: sum(1 for o, _op, _b in m if o >= CMD) >= len(expected))
                if (got is None or [m for m in got if m[0] >= CMD] != expected
                        or ws.registry_view(got, 2) != policy_view(GLOBALS)):
                    failures.append(i)
        except Exception as e:  # noqa: BLE001
            failures.append((i, repr(e)))

    def bad(i):
        with ws.Peer(proxy.path, timeout=10) as c:
            c.send(ws.get_registry(2))
            c.roundtrip()
            kind = i // 6 % 4  # i is a multiple of 6: each kind twice
            if kind == 0:
                c.send(struct.pack("=II", 5, 6 << 16))  # a size below 8
            elif kind == 1:
                c.send(ws.bind(2, 4, "zwlr_screencopy_manager_v1", 1, 40))
            elif kind == 2:
                c.send(wlproxy.message(0, 0, bytes(8)))
            else:
                c.send(wlproxy.message(SINK, 0, bytes(100))[:50])
                c.sock.shutdown(socket.SHUT_WR)
            _, ended = c.closed(10)
            bad_ended.append(ended)

    before = proxy.open_fds()
    threads = [threading.Thread(target=good if i % 6 else bad, args=(i,)) for i in range(48)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert failures == []
    assert bad_ended == [True] * 8
    assert proxy.alive()
    deadline = time.monotonic() + 5
    while proxy.open_fds() != before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert proxy.open_fds() == before


def test_thousands_of_connections_leave_no_descriptor_and_little_memory_behind(proxy):
    def churn(n, seed):
        rng = random.Random(seed)
        for i in range(n):
            c = ws.Peer(proxy.path)
            c.send(ws.get_registry(2))
            if rng.random() < 0.7:
                assert c.roundtrip() is not None
            elif rng.random() < 0.5:
                c.send(wlproxy.message(SINK, 0, bytes(40))[:20])
            c.close()
            if i % 100 == 0:
                time.sleep(0.01)

    before = proxy.open_fds()
    churn(300, 1)
    time.sleep(0.5)
    warm = proxy.status("VmRSS")
    churn(1500, 2)
    deadline = time.monotonic() + 5
    while proxy.open_fds() != before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert proxy.open_fds() == before
    grown = proxy.status("VmRSS") - warm
    assert grown < 4 * 1024, f"1500 connections left {grown} KiB behind"


# -- the two implementations end fuzzed sessions alike, over real sockets ----------------------------------------------

def fuzzed_session(rng):
    """What a client sends once it has its registry (outcome() sends that and waits for the globals first: a bind that
    raced the compositor's announcements would end in one run and not in the other)."""
    data = bytearray()
    for _ in range(rng.randrange(1, 12)):
        pick = rng.random()
        if pick < 0.3:
            name, interface, _version = rng.choice(GLOBALS)
            data += ws.bind(2, name, interface, rng.randrange(0, 11), rng.randrange(3, 200))
        elif pick < 0.45:
            data += wlproxy.message(rng.randrange(3, 200), rng.randrange(6), ws.u32(rng.randrange(3, 200), 12))
        elif pick < 0.6:
            data += ws.echo(CMD, 0, rng.randbytes(rng.randrange(0, 64) // 4 * 4))
        else:
            data += wlproxy.message(SINK + rng.randrange(9), rng.randrange(9), rng.randbytes(rng.randrange(0, 128) // 4 * 4))
    for _ in range(rng.randrange(0, 4)):  # mutate
        pos = rng.randrange(len(data))
        how = rng.random()
        if how < 0.5:
            data[pos] = rng.randrange(256)
        elif how < 0.75:
            del data[pos:pos + rng.randrange(1, 9)]
        else:
            data[pos:pos] = rng.randbytes(rng.randrange(1, 9))
    return bytes(data)


def outcome(command, short_dir, sessions):
    """For each session, sent cut at random: (whether it ended, the events received, the binds the server got). Of a
    session that ended only that: which messages before the offending one had been read together with it, and so were
    never forwarded, depends on where the kernel cut the reads."""
    out = []
    with ws.Server(short_dir / f"fz-{command[0][-3:]}", GLOBALS) as server, ws.ProxyProcess(command, server.path, short_dir) as proxy:
        for i, (data, chunks) in enumerate(sessions):
            with ws.Peer(proxy.path, timeout=5) as c:
                c.send(ws.get_registry(2))
                assert c.roundtrip(callback=0x00FFFD00) is not None  # the globals are announced before anything binds
                with contextlib.suppress(OSError):
                    c.send(data, (), chunks)
                    c.send(ws.sync(0x00FFFF00))
                got = c.until(lambda m: any(o == 0x00FFFF00 for o, _op, _b in m), timeout=2)
                if got is None:  # closed, or waiting for the rest of a message that never comes
                    first = c.last  # closed() starts it again
                    rest, _ = c.closed(0.5)
                    got = first + rest
                ended = c.eof
                events = [(o, op, b) for o, op, b in got if o != 0x00FFFF00]
                conn = server.conn(i)
                binds = list(conn.binds)
                out.append((ended, None if ended else events, None if ended else binds, binds))  # the last: not compared
        assert proxy.alive()
        assert latency(proxy, 3) < 1.0
    return out


def test_both_implementations_end_fuzzed_sessions_over_sockets_alike(native, short_dir):
    if native is None:
        pytest.skip("no C++ compiler: the prototype is not built")
    rng = random.Random(7)
    sessions = []
    for _ in range(150):
        data = fuzzed_session(rng)
        sessions.append((data, [rng.choice((1, 5, 13, 64, 4096)) for _ in range(len(data))]))
    python = outcome(ws.command("python"), short_dir, sessions)
    cpp = outcome(ws.command("cpp", native), short_dir, sessions)
    assert len(python) == len(cpp) == len(sessions)
    for i, (p, n) in enumerate(zip(python, cpp, strict=True)):
        assert p[:3] == n[:3], f"session {i} ended differently"
    # nothing hidden was ever bound, in either
    for *_, binds in python + cpp:
        assert all(POLICY.shown(interface, version) >= version >= 1 for _n, interface, version, _id in binds)
    assert any(ended for ended, *_ in python) and not all(ended for ended, *_ in python)


# -- the same, in the jail run gives the proxy -------------------------------------------------------------------------------


@integration
def test_in_its_jail_each_implementation_filters_passes_and_refuses_alike(impl, short_dir, fds_of):
    program = None if impl[0] == ws.command("python")[0] else impl[0]
    rt = short_dir / "rt"
    rt.mkdir(mode=0o700)
    warnings = []
    with ws.Server(short_dir / "server", GLOBALS) as server, \
            wayland.FilteringProxy(server.path, str(rt), warn=warnings.append, program=program) as path:
        c = ws.Peer(path)
        c.send(ws.get_registry(2))
        got = c.roundtrip()
        assert ws.registry_view(got, 2) == policy_view(GLOBALS)
        fds = fds_of(3)
        c.send(ws.echo(CMD, 3, b"abcd"), [fd for fd, _ in fds])
        c.send(ws.flood(CMD, 2048, 4096))
        got = c.until(lambda m: sum(1 for o, _op, _b in m if o == CMD) >= 2049, timeout=30)
        assert got is not None
        assert [os.fstat(fd).st_ino for _, fd in c.fds] == [ino for _, ino in fds]
        c.send(ws.bind(2, 4, "zwlr_screencopy_manager_v1", 1, 40))
        got, ended = c.closed(5)
        assert ended and ws.display_error(got) == (2, 0, "appjail: invalid global 4")
        c.close()
    assert any("did not show it" in w for w in warnings)


# -- the synthetic server itself ---------------------------------------------------------------------------------------------


def test_the_server_outlives_a_request_it_cannot_read_and_closes_only_that_client(server):
    with ws.Peer(server.path) as bad, ws.Peer(server.path) as good:
        bad.send(wlproxy.message(1, wlproxy.DISPLAY_SYNC, b""))  # no callback id
        assert bad.closed(5)[1]
        assert good.roundtrip() is not None


def test_a_pause_holds_what_came_with_it_and_always_ends(server):
    for _ in range(20):  # one of 0 ms is over before the server waits: it once slept for good
        with ws.Peer(server.path, timeout=5) as c:
            c.send(ws.pause(CMD, 0))
            assert c.roundtrip() is not None
    with ws.Peer(server.path, timeout=5) as c:
        c.send(ws.pause(CMD, 400) + ws.echo(CMD, 0, b"held"))  # one read
        assert not c.read(0.2)
        assert c.until(lambda m: any(o == CMD for o, _op, _b in m)) is not None


def test_what_came_before_a_client_stopped_writing_is_answered_after_pauses(server):
    for _ in range(20):
        with ws.Peer(server.path, timeout=5) as c:
            c.send(ws.pause(CMD, 0) + ws.pause(CMD, 0) + ws.echo(CMD, 0, b"kept"))
            c.sock.shutdown(socket.SHUT_WR)
            assert c.until(lambda m: any(o == CMD for o, _op, _b in m)) is not None


def test_a_proxy_that_does_not_start_leaves_nothing_behind(server, short_dir):
    before = len(os.listdir("/proc/self/fd"))
    proxy = ws.ProxyProcess(["/bin/false"], server.path, short_dir)
    with pytest.raises(RuntimeError, match="did not start"):
        proxy.__enter__()
    assert proxy.proc.returncode == 1 and not proxy.path.exists()
    assert len(os.listdir("/proc/self/fd")) == before
