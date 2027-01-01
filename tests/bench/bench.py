# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Benchmarks of appjail's own work (docs/develop/performance-evidence.md).

Run by hand in a test guest, never on the host and never in the suite:

    tests/vm/sync.sh && tests/vm/ssh.sh 'cd ~/appjail && APPJAIL_BENCH=1 PYTHONPATH=src python3 tests/bench/bench.py all'

Sections: prepare (the hashes checked before every run, on the apps installed in the guest), launch (the phases of
`run` until the jail would start, under a headless weston), termfilter (the cleaning of an app's terminal output),
catalog (parsing and searching a catalog the size of appjail-db's), wlproxy (a pass-through Wayland proxy in pure
Python, the price of a filtering proxy written in the standard library), wlfilter (the filtering proxy itself,
src/appjail/wlproxy.py, against that pass-through; `--native PROGRAM` adds the C++ prototype), synth (both proxies
between the synthetic peers of tests/wlsynth.py: start, latency, throughput, CPU and memory, as a table). `--cold` drops the
page cache before each repetition of `prepare` (sudo inside the guest).

Competing cases run in a random order, printed with the figures; each repetition has its own where a case is repeated.
"""

import argparse
import array
import contextlib
import cProfile
import json
import os
import pstats
import random
import select
import selectors
import shlex
import signal
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MB = 1024 * 1024


def stats(samples):
    s = sorted(samples)
    p95 = s[min(len(s) - 1, round(0.95 * (len(s) - 1)))]
    return statistics.median(s), p95


def timed(fn, reps, before=None):
    out = []
    for _ in range(reps):
        if before:
            before()
        t = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t)
    return out


def shuffled(cases, what=""):
    """The competing cases in a new random order, which is printed with the figures: with a fixed one, what the first case
    leaves behind (a warm cache, a hot or busy CPU) would always go to the same one's account."""
    cases = list(cases)
    random.shuffle(cases)
    print(f"    order{what and ' of ' + what}: " + ", ".join(c[0] if isinstance(c, tuple) else c for c in cases))
    return cases


def interleaved(cases, reps, before=None):
    """{label: samples} of [(label, function)]: every repetition runs each case once, in an order of its own."""
    out = {label: [] for label, _ in cases}
    for i in range(reps):
        for label, fn in shuffled(cases, f"repetition {i + 1}"):
            out[label] += timed(fn, 1, before)
    return out


def row(label, samples, unit="s", per=None, per_unit=""):
    med, p95 = stats(samples)
    rate = f"{per / med:10.1f} {per_unit}" if per else ""
    if unit == "ms":
        print(f"  {label:42s} median {med * 1000:9.2f} ms  p95 {p95 * 1000:9.2f} ms  {rate}")
    else:
        print(f"  {label:42s} median {med:9.3f} s   p95 {p95:9.3f} s   {rate}")


def drop_caches():
    subprocess.run(["sync"], check=True)
    subprocess.run(["sudo", "-n", "sh", "-c", "echo 3 > /proc/sys/vm/drop_caches"], check=True)


def tree_size(root):
    files = size = 0
    for dirpath, _, names in os.walk(root):
        for n in names:
            p = os.path.join(dirpath, n)
            if os.path.isfile(p) and not os.path.islink(p):
                files += 1
                size += os.path.getsize(p)
    return files, size


def shell(cmd):
    subprocess.run(["bash", "-c", cmd], check=True, stdout=subprocess.DEVNULL)


def parallel_tree_hash(root, workers):
    """Candidate only (not appjail's digest): the file contents hashed on a thread pool (hashlib drops the GIL)."""
    import hashlib

    def one(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(MB):
                h.update(chunk)
        return h.digest()

    paths = [os.path.join(d, n) for d, _, ns in os.walk(root) for n in ns
             if not os.path.islink(os.path.join(d, n))]
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, sorted(paths)))


# -- prepare -----------------------------------------------------------------------------------------------------------

def bench_prepare(apps, reps, cold):
    print(f"\n== prepare ({'cold' if cold else 'warm'} page cache, {reps} repetitions)")
    for name in apps:
        prepare_one(name, reps, cold)


def prepare_one(name, reps, cold):
    from appjail import appimage, store
    before = drop_caches if cold else None
    image, root = store.appimage_path(name), store.root_path(name)
    if not image.is_file() or not root.is_dir():
        print(f"  {name}: not installed, skipped")
        return
    isize, (files, tsize) = image.stat().st_size, tree_size(root)
    print(f"- {name}: image {isize / MB:.0f} MB, tree {tsize / MB:.0f} MB in {files} files")
    if not cold:  # one pass to warm the cache
        store.sha256_file(image)
        appimage.tree_digest(root)
    qi, qr, workers = shlex.quote(str(image)), shlex.quote(str(root)), os.cpu_count() or 2
    image_cases = (("image: store.sha256_file", lambda: store.sha256_file(image)),
                   ("image: sha256sum", lambda: shell(f"sha256sum {qi}")))
    tree_cases = (("tree: appimage.tree_digest", lambda: appimage.tree_digest(root)),
                  ("tree: find | xargs sha256sum", lambda: shell(f"find {qr} -type f -print0 | xargs -0 sha256sum")),
                  ("tree: find | xargs cat (read only)", lambda: shell(f"find {qr} -type f -print0 | xargs -0 cat")),
                  (f"tree: candidate, {workers} hashing threads", lambda: parallel_tree_hash(root, workers)))
    for cases, size in ((image_cases, isize), (tree_cases, tsize)):
        for label, samples in interleaved(cases, reps, before).items():
            row(label, samples, per=size / MB, per_unit="MB/s")


# -- launch ------------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def weston(socket_name, renderer="pixman"):
    rt = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    with open(Path(tempfile.gettempdir()) / f"bench-{socket_name}.log", "w") as log:
        proc = subprocess.Popen(["weston", "--backend=headless", f"--renderer={renderer}", f"--socket={socket_name}"],
                                stdout=log, stderr=log, env={**os.environ, "XDG_RUNTIME_DIR": str(rt)})
        try:
            for _ in range(100):
                if (rt / socket_name).exists():
                    break
                time.sleep(0.05)
            else:
                raise SystemExit("weston did not start")
            time.sleep(0.3)
            yield rt
        finally:
            proc.terminate()
            proc.wait(timeout=10)


class Phases:
    """Wall time of the phases of one launch, by label."""

    def __init__(self):
        self.samples = {}

    def add(self, label, start):
        self.samples.setdefault(label, []).append(time.perf_counter() - start)

    def wrap(self, label, fn):
        def inner(*a, **k):
            t = time.perf_counter()
            try:
                return fn(*a, **k)
            finally:
                self.add(label, t)
        return inner

    def wrap_cm(self, label, cm):
        """A context manager factory whose construction and __enter__ are timed together."""
        phases = self

        class Timed:
            def __init__(self, *a, **k):
                self.start = time.perf_counter()
                self.obj = cm(*a, **k)

            def __enter__(self):
                try:
                    return self.obj.__enter__()
                finally:
                    phases.add(label, self.start)

            def __exit__(self, *exc):
                return self.obj.__exit__(*exc)
        return Timed


PATCHED = {"prepare": "prepare (checks)", "_private_audio": "private audio", "_seccomp_filter": "seccomp filter",
           "_portal_and_bus": "portal and bus proxy"}


def bench_launch(apps, reps, profile):
    print(f"\n== launch until the jail would start (headless weston, {reps} repetitions)")
    with weston("bench-launch") as rt:
        env = {**os.environ, "XDG_RUNTIME_DIR": str(rt), "WAYLAND_DISPLAY": "bench-launch"}
        for name in apps:
            launch_one(name, env, reps, profile)


def launch_one(name, env, reps, profile):
    from appjail import runner, wayland
    phases, mark = Phases(), {}

    def stop(argv):
        mark["exec"] = time.perf_counter()
        return 0

    saved = {attr: getattr(runner, attr) for attr in PATCHED}
    for attr, label in PATCHED.items():
        setattr(runner, attr, phases.wrap(label, saved[attr]))
    totals, teardown = [], []
    prof = cProfile.Profile() if profile else None
    try:
        for _ in range(reps):
            t = time.perf_counter()
            if prof:
                prof.enable()
            runner.launch(name, host_env=env, say=lambda *a: None, warn=lambda *a: None, runner=stop,
                          restricted=phases.wrap_cm("restricted socket", wayland.RestrictedSocket),
                          registry=phases.wrap("registry read", wayland.interfaces))
            if prof:
                prof.disable()
            end = time.perf_counter()
            totals.append(mark["exec"] - t)
            teardown.append(end - mark["exec"])
    finally:
        for attr, fn in saved.items():
            setattr(runner, attr, fn)
    print(f"- {name}")
    row("until exec (total)", totals, "ms")
    for label, samples in phases.samples.items():
        row("  " + label, samples, "ms")
    row("teardown after exec", teardown, "ms")
    if prof:
        print("  top functions by cumulative time:")
        pstats.Stats(prof, stream=sys.stdout).sort_stats("cumulative").print_stats(12)


# -- termfilter --------------------------------------------------------------------------------------------------------

def bench_termfilter(size_mb, native=None):
    from appjail import termfilter
    print(f"\n== termfilter: {size_mb} MB through a pipe")
    rnd = random.Random(1)
    plain = "".join(f"{rnd.random():.12f} line of ordinary program output number {i}\n" for i in range(2000)).encode()
    color = "".join(f"\x1b[3{i % 8}mword{i}\x1b[0m \x1b[1mbold\x1b[0m\n" for i in range(4000)).encode()
    for label, block in (("plain text", plain), ("dense color escapes", color)):
        total = size_mb * MB
        for kind in shuffled(("python copy (os.read/os.write)", "termfilter._pump", *(["termfilter (C++)"] if native else [])), label):
            r, w = os.pipe()

            def feed(w=w, block=block, total=total):
                sent = 0
                with os.fdopen(w, "wb", buffering=0) as f:
                    while sent < total:
                        f.write(block)
                        sent += len(block)

            th = threading.Thread(target=feed)
            t = time.perf_counter()
            th.start()
            with os.fdopen(r, "rb", buffering=0) as pipe, open(os.devnull, "w") as sink:
                if kind.endswith("(C++)"):
                    subprocess.run([native], stdin=pipe, stdout=subprocess.DEVNULL, check=True)
                elif kind.startswith("python copy"):
                    out = os.open(os.devnull, os.O_WRONLY)
                    while data := os.read(pipe.fileno(), termfilter.CHUNK):
                        os.write(out, data)
                    os.close(out)
                else:
                    term = termfilter.Terminal.__new__(termfilter.Terminal)
                    term.saw_escape = False
                    term._pump(pipe, sink)
            th.join()
            dt = time.perf_counter() - t
            print(f"  {label:22s} {kind:32s} {total / MB / dt:9.1f} MB/s")


# -- catalog -----------------------------------------------------------------------------------------------------------

def synthetic_catalog(n_apps):
    from appjail import catalog
    rnd = random.Random(2)
    words = ["editor", "viewer", "music", "video", "photo", "terminal", "browser", "game", "chat", "mail", "note",
             "office", "code", "draw", "map"]
    apps = []
    for i in range(n_apps):
        desc = " ".join(rnd.choice(words) for _ in range(rnd.randint(6, 30)))
        if i % 5 == 4:
            apps.append(catalog.App(f"app{i}", desc, "", "https://example.org/download from the vendor site"))
        else:
            apps.append(catalog.App(f"app{i}", desc, f"github:owner{i}/repo{i}"))
    return catalog.dumps(catalog.Catalog(tuple(apps), "bench", "1"))


def bench_catalog(n_apps, reps):
    from appjail import catalog, index, indexstore
    text = synthetic_catalog(n_apps)
    print(f"\n== catalog: {n_apps} apps, {len(text.encode()) / MB:.2f} MB of JSON, {reps} repetitions")
    src = types.SimpleNamespace(name="bench")
    saved = indexstore.loaded
    indexstore.loaded = lambda: [(src, catalog.parse(text))]  # what `search` does: read and parse every catalog
    try:
        results = interleaved((("json.loads only", lambda: json.loads(text)),
                               ("catalog.parse (validate and clean)", lambda: catalog.parse(text)),
                               ("index.search (parse + rank)", lambda: index.search(["music", "editor"]))), reps)
    finally:
        indexstore.loaded = saved
    for label, samples in results.items():
        row(label, samples, "ms")


# -- wlproxy -----------------------------------------------------------------------------------------------------------

MAX_FDS = 28  # libwayland's limit per message batch
ROUNDTRIP_LIMIT = 10.0  # seconds; a peer that never answers must not hold the benchmark


class FirstFrame:
    """Watches one client's requests and prints the wall time of the first wl_surface.commit of an attached buffer: the first
    frame the app submits (not its presentation, which the compositor decides).

    It tracks what a filter would: the registry, the wl_compositor bound from it and the surfaces it creates, until the
    client destroys them (their ids then name other objects).
    """

    def __init__(self, seen):
        self.registries, self.compositors, self.surfaces, self.attached, self.seen = set(), set(), set(), set(), seen

    def request(self, buf, pos, obj, opcode, size):
        body = pos + 8
        if obj == 1 and opcode == 1:  # wl_display.get_registry(new_id)
            self.registries.add(struct.unpack_from("<I", buf, body)[0])
        elif obj in self.registries and opcode == 0:  # wl_registry.bind(name, interface, version, new_id)
            length = struct.unpack_from("<I", buf, body + 4)[0]
            interface = bytes(buf[body + 8: body + 8 + length - 1])
            new_id = struct.unpack_from("<I", buf, body + 8 + (length + 3) // 4 * 4 + 4)[0]
            if interface == b"wl_compositor":
                self.compositors.add(new_id)
        elif obj in self.compositors and opcode == 0:  # wl_compositor.create_surface(new_id)
            self.surfaces.add(struct.unpack_from("<I", buf, body)[0])
        elif obj in self.surfaces and opcode == 0:  # wl_surface.destroy
            self.surfaces.discard(obj)
            self.attached.discard(obj)
        elif obj in self.surfaces and opcode == 1:  # wl_surface.attach(buffer, x, y): takes effect at the next commit
            (self.attached.add if struct.unpack_from("<I", buf, body)[0] else self.attached.discard)(obj)
        elif obj in self.attached and opcode == 6 and not self.seen:  # wl_surface.commit
            self.seen.append(1)
            print(f"frame {time.time():.6f}", flush=True)


def serve_proxy(listen, upstream, track=False):
    """A pass-through Wayland proxy: every message is framed (header parsed) and forwarded with its fds; no filtering.
    track: print the time of the first frame any client draws (FirstFrame)."""
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(listen)
    srv.listen(8)
    sel = selectors.DefaultSelector()
    sel.register(srv, selectors.EVENT_READ, None)
    counts = {"messages": 0, "bytes": 0, "fds": 0}
    stop, seen = [], []
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
    anc_size = socket.CMSG_SPACE(MAX_FDS * 4)
    while not stop:
        try:
            events = sel.select(0.5)
        except InterruptedError:
            continue
        for key, _ in events:
            if key.data is None:
                client, _ = srv.accept()
                up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                up.connect(upstream)
                sel.register(client, selectors.EVENT_READ, [up, bytearray(), FirstFrame(seen) if track else None])
                sel.register(up, selectors.EVENT_READ, [client, bytearray(), None])
                continue
            sock, (peer, buf, tracker) = key.fileobj, key.data
            try:
                data, anc, _, _ = sock.recvmsg(65536, anc_size)
            except OSError:
                data, anc = b"", []
            fds = array.array("i")
            for level, kind, payload in anc:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    fds.frombytes(payload[: len(payload) - len(payload) % fds.itemsize])
            if not data and not fds:
                for s in (sock, peer):
                    with contextlib.suppress(KeyError, ValueError):
                        sel.unregister(s)
                    s.close()
                continue
            buf += data
            pos = 0
            while len(buf) - pos >= 8:  # what a filter must do: find each message (object id, size, opcode)
                obj, word = struct.unpack_from("<II", buf, pos)
                size = word >> 16
                if size < 8 or len(buf) - pos < size:
                    break
                if tracker:
                    tracker.request(buf, pos, obj, word & 0xFFFF, size)
                pos += size
                counts["messages"] += 1
            del buf[:pos]
            counts["bytes"] += len(data)
            counts["fds"] += len(fds)
            try:
                peer.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, fds)] if fds else [])
            except OSError:  # the other side went away: drop the pair
                for s in (sock, peer):
                    with contextlib.suppress(KeyError, ValueError):
                        sel.unregister(s)
                    s.close()
            for fd in fds:
                os.close(fd)
    ru = os.times()
    print(f"{counts['messages']} {counts['bytes']} {counts['fds']} {ru.user + ru.system:.3f}", flush=True)


@contextlib.contextmanager
def proxy(rt, upstream_name, name):
    path = rt / name
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    proc = subprocess.Popen([sys.executable, "-I", __file__, "_proxy", str(path), str(rt / upstream_name)],
                            stdout=subprocess.PIPE, text=True, env={**os.environ, "APPJAIL_BENCH": "1"})
    for _ in range(100):
        if path.exists():
            break
        time.sleep(0.02)
    result = {}
    try:
        yield result
    finally:
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=10)
        msgs, nbytes, fds, cpu = out.splitlines()[-1].split()
        result.update(messages=int(msgs), bytes=int(nbytes), fds=int(fds), cpu=float(cpu))
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def egl_fps(rt, display, seconds):
    env = {**os.environ, "XDG_RUNTIME_DIR": str(rt), "WAYLAND_DISPLAY": display}
    p = subprocess.run(["timeout", "-s", "INT", str(seconds), "stdbuf", "-oL", "weston-simple-egl", "-b"],
                       env=env, capture_output=True, text=True)
    fps = [float(line.split()[-2]) for line in p.stdout.splitlines() if line.endswith("fps")]
    return statistics.median(fps) if fps else float("nan")


def client_cpu(cmd, rt, display, seconds):
    """Run a client for this time. False when it ended by itself before: the proxy's CPU is then not that of the workload."""
    env = {**os.environ, "XDG_RUNTIME_DIR": str(rt), "WAYLAND_DISPLAY": display}
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        p.wait(timeout=seconds)
        return False
    except subprocess.TimeoutExpired:
        p.send_signal(signal.SIGINT)
        p.wait(timeout=10)
        return True


def sync_roundtrips(path, n):
    """n wl_display.sync round trips on one connection: the latency a proxy adds to every request that waits. Each one has
    ROUNDTRIP_LIMIT seconds."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(str(path))
    out, buf = [], b""
    for _ in range(n):
        t = time.perf_counter()
        s.sendall(struct.pack("<III", 1, (12 << 16) | 0, 2))  # wl_display.sync(new_id 2)
        done = False
        while not done:
            s.settimeout(max(t + ROUNDTRIP_LIMIT - time.perf_counter(), 0.001))
            data = s.recv(4096)
            if not data:
                raise SystemExit(f"{path}: the connection ended during the round trips")
            buf += data
            while len(buf) >= 8:
                obj, word = struct.unpack_from("<II", buf)
                size, opcode = word >> 16, word & 0xFFFF
                if len(buf) < size:
                    break
                if obj == 1 and opcode == 1:  # wl_display.delete_id: id 2 is free again
                    done = True
                buf = buf[size:]
        out.append(time.perf_counter() - t)
    s.close()
    return out


def bench_wlproxy(seconds, n_sync):
    print("\n== wlproxy: pass-through Wayland proxy in pure Python (headless weston, gl renderer, llvmpipe)")
    with weston("bench-wl", renderer="gl") as rt:
        def direct_sync():
            return sync_roundtrips(rt / "bench-wl", n_sync)

        def proxied_sync():
            with proxy(rt, "bench-wl", "bench-wl-proxy"):
                return sync_roundtrips(rt / "bench-wl-proxy", n_sync)
        for label, fn in shuffled((("direct", direct_sync), ("through the proxy", proxied_sync)), "the round trips"):
            row(f"sync round trip, {label}", fn(), "ms")

        fps, res = {}, {}
        for case in shuffled(("direct", "proxy"), "weston-simple-egl"):
            if case == "direct":
                fps[case] = egl_fps(rt, "bench-wl", seconds)
            else:
                with proxy(rt, "bench-wl", "bench-wl-proxy") as res:
                    fps[case] = egl_fps(rt, "bench-wl-proxy", seconds)
        direct, proxied = fps["direct"], fps["proxy"]
        print(f"  weston-simple-egl -b (no vsync)       direct {direct:8.0f} fps   proxy {proxied:8.0f} fps"
              f"   ({proxied / direct:.0%})")
        print(f"    proxy: {res['messages'] / seconds:9.0f} messages/s, {res['bytes'] / seconds / MB:6.2f} MB/s, "
              f"{res['fds']} fds, CPU {res['cpu'] / seconds:.0%} of one core")

        for label, cmd in (("weston-simple-shm (vsync)", ["weston-simple-shm"]),
                           ("weston-simple-egl (vsync)", ["weston-simple-egl"])):
            with proxy(rt, "bench-wl", "bench-wl-proxy") as res:
                lasted = client_cpu(cmd, rt, "bench-wl-proxy", seconds)
            if not lasted:
                print(f"  {label:36s} failed: the client ended early")
                continue
            print(f"  {label:36s} proxy {res['messages'] / seconds:7.0f} messages/s, "
                  f"CPU {res['cpu'] / seconds:.1%} of one core")


# -- wlfilter ----------------------------------------------------------------------------------------------------------

WLPROXY = Path(__file__).resolve().parents[2] / "src" / "appjail" / "wlproxy.py"


def proc_cpu(pid):
    """Seconds of CPU a process used so far (utime + stime of /proc/PID/stat)."""
    fields = Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


@contextlib.contextmanager
def filter_proxy(rt, upstream_name, name, command=None):
    """The real filtering proxy, wlproxy.py (or `command`, a program with the same arguments: the C++ prototype), outside
    a jail: the jail costs nothing per message. Yields a dict that gets its CPU seconds when it stops."""
    from appjail import wayland
    path = rt / name
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(64)
    close_r, close_w = os.pipe()
    ready_r, ready_w = os.pipe()
    argv = [*(command or [sys.executable, "-I", "-S", str(WLPROXY)]), json.dumps(wayland.policy()),
            str(listener.fileno()), str(rt / upstream_name), str(close_r), str(ready_w)]
    proc = subprocess.Popen(argv, pass_fds=(listener.fileno(), close_r, ready_w), stderr=subprocess.DEVNULL)
    listener.close()
    os.close(close_r)
    os.close(ready_w)
    result = {}
    try:
        try:
            ready = bool(select.select([ready_r], [], [], 20)[0]) and os.read(ready_r, 1) == b"1"
        finally:
            os.close(ready_r)
        if not ready:
            raise SystemExit(f"the proxy did not start: {argv[0]}")
        yield result
    finally:
        if proc.poll() is None:
            result["cpu"] = proc_cpu(proc.pid)
        os.close(close_w)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def bench_wlfilter(seconds, n_sync, command=None, label="wlproxy.py"):
    """The filter itself against the pass-through of `wlproxy`: what deciding per message adds."""
    print(f"\n== wlfilter: the filtering proxy ({label}) against the pass-through (headless weston, gl renderer, llvmpipe)")
    with weston("bench-wl", renderer="gl") as rt:
        def through(make, name, *more):
            def sync():
                with make(rt, "bench-wl", name, *more):
                    return sync_roundtrips(rt / name, n_sync)
            return sync
        for case, fn in shuffled((("pass-through", through(proxy, "bench-wl-pass")),
                                  ("filter", through(filter_proxy, "bench-wl-filter", command))), "the round trips"):
            row(f"sync round trip, {case}", fn(), "ms")

        fps = {}
        for case in shuffled(("direct", "pass-through", "filter"), "weston-simple-egl"):
            if case == "direct":
                fps[case] = egl_fps(rt, "bench-wl", seconds)
            elif case == "filter":
                with filter_proxy(rt, "bench-wl", "bench-wl-filter", command) as fres:
                    fps[case] = egl_fps(rt, "bench-wl-filter", seconds)
            else:
                with proxy(rt, "bench-wl", "bench-wl-pass") as res:
                    fps[case] = egl_fps(rt, "bench-wl-pass", seconds)
        direct, passed, filtered = fps["direct"], fps["pass-through"], fps["filter"]
        print(f"  weston-simple-egl -b (no vsync)  direct {direct:7.0f} fps   pass-through {passed:7.0f} fps "
              f"({passed / direct:.0%}, CPU {res['cpu'] / seconds:.0%})   filter {filtered:7.0f} fps "
              f"({filtered / direct:.0%}, CPU {fres['cpu'] / seconds:.0%})")

        for name, cmd in (("weston-simple-shm (vsync)", ["weston-simple-shm"]),
                          ("weston-simple-egl (vsync)", ["weston-simple-egl"])):
            lasted = []
            for case in shuffled(("pass-through", "filter"), name):
                if case == "filter":
                    with filter_proxy(rt, "bench-wl", "bench-wl-filter", command) as fres:
                        lasted.append(client_cpu(cmd, rt, "bench-wl-filter", seconds))
                else:
                    with proxy(rt, "bench-wl", "bench-wl-pass") as res:
                        lasted.append(client_cpu(cmd, rt, "bench-wl-pass", seconds))
            if not all(lasted):
                print(f"  {name:32s} failed: the client ended early")
                continue
            print(f"  {name:32s} pass-through CPU {res['cpu'] / seconds:.1%}   filter CPU "
                  f"{fres['cpu'] / seconds:.1%} of one core")


# -- synth: both proxies between synthetic peers -------------------------------------------------------------------------

SYNTH_GLOBALS = [(1, "wl_compositor", 6), (2, "wl_shm", 2), (3, "xdg_wm_base", 7), (4, "zwlr_screencopy_manager_v1", 3),
                 (5, "gtk_shell1", 6), (6, "wl_seat", 9), (7, "wl_data_device_manager", 3), (8, "wl_output", 4)]


def synth_server(path):
    """tests/wlsynth.py's server in a process of its own (so the client and the server do not share a GIL)."""
    root = Path(__file__).resolve().parents[2]
    proc = subprocess.Popen([sys.executable, "-m", "tests.wlsynth", "serve", str(path), json.dumps(SYNTH_GLOBALS)], cwd=root,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    if proc.stdout.readline().strip() != "ready":
        raise SystemExit("the synthetic server did not start")
    return proc


def synth_workloads(path, proxy, ws, quick=False):
    """{workload: {"time": seconds or samples, "cpu": proxy CPU seconds, ...}} of one socket (the server's or a proxy's)."""
    out = {}
    cpu = proxy.cpu if proxy else (lambda: 0.0)
    scale = 4 if quick else 1

    def measure(name, fn, **extra):
        c0, t0 = cpu(), time.perf_counter()
        value = fn()
        out[name] = {"wall": time.perf_counter() - t0, "cpu": cpu() - c0, "value": value, **extra}

    def connections():
        samples = []
        for _ in range(300 // scale):
            t = time.perf_counter()
            with ws.Peer(path) as c:
                c.send(ws.get_registry(2))
                assert c.roundtrip() is not None
            samples.append(time.perf_counter() - t)
        return samples
    measure("connect", connections, count=300 // scale)

    def roundtrips():
        samples = []
        with ws.Peer(path) as c:
            for i in range(5000 // scale):
                t = time.perf_counter()
                c.send(ws.sync(10 + i % 1000))
                c.until(lambda m, cb=10 + i % 1000: any(o == 1 and op == 1 and struct.unpack_from("=I", b)[0] == cb for o, op, b in m))
                samples.append(time.perf_counter() - t)
        return samples
    measure("sync", roundtrips, count=5000 // scale)

    def requests(count, size):
        one = ws.message(ws.SINK_BASE, 0, bytes(size - 8))
        data = one * count
        with ws.Peer(path, timeout=120) as c:
            c.send(ws.get_registry(2))
            c.roundtrip()
            t = time.perf_counter()
            c.sock.sendall(data)
            assert c.roundtrip(timeout=120) is not None
            return time.perf_counter() - t
    measure("small requests", lambda: requests(2000000 // scale, 16), count=2000000 // scale, bytes=16 * 2000000 // scale)
    measure("bulk requests", lambda: requests(65536 // scale, 4096), count=65536 // scale, bytes=4096 * 65536 // scale)

    def events(count, size):
        with ws.Peer(path, timeout=120) as c:
            t = time.perf_counter()
            c.send(ws.flood(ws.COMMAND_BASE, count, size))
            want, got, buf = count * size, 0, bytearray(1 << 20)
            while got < want:
                n = c.sock.recv_into(buf)
                if not n:
                    raise SystemExit("the flood ended early")
                got += n
            return time.perf_counter() - t
    measure("bulk events", lambda: events(65536 // scale, 4096), count=65536 // scale, bytes=4096 * 65536 // scale)

    def fd_echoes(count, window=200):
        r, w = os.pipe()
        try:
            with ws.Peer(path, timeout=60) as c:
                t = time.perf_counter()
                done = 0
                while done < count:
                    for _ in range(window):
                        c.send(ws.echo(ws.COMMAND_BASE, 1), (r,))
                    got = c.until(lambda m: len(m) >= window)
                    assert got is not None and len(got) == window
                    returned = len(c.fds)
                    for _pos, fd in c.fds:
                        os.close(fd)
                    c.fds = []
                    assert returned == window, f"{returned} descriptors came back with {window} echoes"
                    done += window
                return time.perf_counter() - t
        finally:
            os.close(r)
            os.close(w)
    measure("fd passing", lambda: fd_echoes(20000 // scale), count=20000 // scale)

    def parallel(clients=16, count=200000 // scale):
        data = ws.message(ws.SINK_BASE, 0, bytes(8)) * count
        peers = [ws.Peer(path, timeout=120) for _ in range(clients)]

        def one(c):
            c.sock.sendall(data)
            assert c.roundtrip(timeout=120) is not None
        t = time.perf_counter()
        with ThreadPoolExecutor(clients) as pool:
            list(pool.map(one, peers))
        took = time.perf_counter() - t
        for c in peers:
            c.close()
        return took
    measure("16 clients at once", parallel, count=16 * 200000 // scale, bytes=16 * 16 * 200000 // scale)
    return out


def bench_synth(native, quick=False, out_path=None):
    """Both proxies (unjailed: the jail costs nothing per message) against the synthetic server, and their start in
    the jail `run` gives them. Prints a table; with out_path, the numbers as JSON."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from appjail import wayland
    from tests import wlsynth as ws
    print("\n== synth: the filtering proxy between synthetic peers (tests/wlsynth.py)")
    impls = {"direct": None, "python": ws.command("python")}
    if native:
        impls["c++"] = [str(Path(native).resolve())]
    results = {}
    d = Path(tempfile.mkdtemp(prefix="wlb", dir="/tmp"))
    try:
        for name, argv in shuffled(impls.items()):  # each against a server of its own: it carries what earlier runs left
            with contextlib.ExitStack() as stack:
                server = synth_server(d / "server")
                stack.callback((d / "server").unlink, missing_ok=True)
                stack.callback(server.wait, 10)
                stack.callback(server.stdin.close)
                r = results[name] = {}
                if argv is None:
                    r["work"] = synth_workloads(d / "server", None, ws, quick)
                    continue
                starts = []
                for _ in range(10):
                    with ws.ProxyProcess(argv, d / "server", d) as p:
                        starts.append(p.started_in)
                r["start"] = statistics.median(starts)
                rt = d / f"rt-{name}"
                rt.mkdir(mode=0o700)
                jailed = []
                for _ in range(5):
                    t = time.perf_counter()
                    with wayland.FilteringProxy(d / "server", str(rt), warn=lambda *_: None,
                                                program=None if name == "python" else argv[0]) as path:
                        jailed.append(time.perf_counter() - t)
                        with ws.Peer(path) as c:
                            c.send(ws.get_registry(2))
                            assert c.roundtrip() is not None
                r["start_jailed"] = statistics.median(jailed)
                with ws.ProxyProcess(argv, d / "server", d) as p:
                    r["rss_idle"] = p.status("VmRSS")
                    r["work"] = synth_workloads(p.path, p, ws, quick)
                    r["rss_peak"] = p.status("VmHWM")
                print(f"  {name}: measured", flush=True)
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)
    results = {name: results[name] for name in impls}  # the columns in one order, whatever ran first
    print_synth_table(results)
    if out_path:
        Path(out_path).write_text(json.dumps(results, indent=1, default=float) + "\n")


def print_synth_table(results):
    names = list(results)

    def cell(name, fn):
        try:
            return fn(results[name])
        except (KeyError, ZeroDivisionError, TypeError):
            return "–"

    def work(key, fn):
        return [cell(n, lambda r: fn(r["work"][key])) for n in names]

    def med(samples, scale=1000, digits=2):
        return f"{statistics.median(samples) * scale:.{digits}f}"

    def p99(samples, scale=1e6):
        s = sorted(samples)
        return f"{s[min(len(s) - 1, round(0.99 * (len(s) - 1)))] * scale:.0f}"

    def load(w):
        return f"{w['cpu'] / w['wall']:.0%}" if w["cpu"] else "–"

    rows = [("**Time**", [""] * len(names)),
            ("start, to ready (ms)", [cell(n, lambda r: f"{r['start'] * 1000:.1f}") for n in names]),
            ("start in the jail, to ready (ms)", [cell(n, lambda r: f"{r['start_jailed'] * 1000:.1f}") for n in names]),
            ("connect + registry round trip, median (ms)", work("connect", lambda w: med(w["value"]))),
            ("sync round trip, median (µs)", work("sync", lambda w: med(w["value"], 1e6, 0))),
            ("sync round trip, p99 (µs)", work("sync", lambda w: p99(w["value"]))),
            ("small requests, 16 B (thousand/s)", work("small requests", lambda w: f"{w['count'] / w['value'] / 1000:.0f}")),
            ("bulk requests, 4 KiB (MiB/s)", work("bulk requests", lambda w: f"{w['bytes'] / w['value'] / MB:.0f}")),
            ("bulk events, 4 KiB (MiB/s)", work("bulk events", lambda w: f"{w['bytes'] / w['value'] / MB:.0f}")),
            ("messages with an fd (thousand/s)", work("fd passing", lambda w: f"{w['count'] / w['value'] / 1000:.1f}")),
            ("16 clients at once, 16 B (thousand/s)", work("16 clients at once", lambda w: f"{w['count'] / w['value'] / 1000:.0f}")),
            ("**Load of the proxy**", [""] * len(names)),
            ("CPU per small request (µs)", work("small requests", lambda w: f"{w['cpu'] / w['count'] * 1e6:.2f}" if w["cpu"] else "–")),
            ("CPU per GiB of bulk requests (s)", work("bulk requests", lambda w: f"{w['cpu'] / (w['bytes'] / 1024 / MB):.2f}" if w["cpu"] else "–")),
            ("CPU per GiB of bulk events (s)", work("bulk events", lambda w: f"{w['cpu'] / (w['bytes'] / 1024 / MB):.2f}" if w["cpu"] else "–")),
            ("CPU per message with an fd (µs)", work("fd passing", lambda w: f"{w['cpu'] / w['count'] * 1e6:.1f}" if w["cpu"] else "–")),
            ("CPU during small requests (% of one core)", work("small requests", load)),
            ("CPU during bulk events (% of one core)", work("bulk events", load)),
            ("CPU during 16 clients (% of one core)", work("16 clients at once", load)),
            ("CPU during sync round trips (% of one core)", work("sync", load)),
            ("memory idle, RSS (MiB)", [cell(n, lambda r: f"{r['rss_idle'] / 1024:.1f}") for n in names]),
            ("memory peak, RSS (MiB)", [cell(n, lambda r: f"{r['rss_peak'] / 1024:.1f}") for n in names])]
    print("\n| | " + " | ".join(names) + " |")
    print("|---|" + "---:|" * len(names))
    for label, cells in rows:
        print(f"| {label} | " + " | ".join(cells) + " |")


# -- window ------------------------------------------------------------------------------------------------------------

LAUNCHER = """
import sys
from appjail import runner, store
name, mode = sys.argv[1], sys.argv[2]
if mode == "full":  # no record of the last full check: the start hashes the image and the tree, as before treecheck
    store.check_record(name).unlink(missing_ok=True)
sys.exit(runner.launch(name, say=lambda *a: None, warn=lambda *a: None))
"""


def first_frame(rt, upstream, name, mode, timeout):
    """Seconds from starting `run` to the app's first frame (None if none came within timeout)."""
    path = rt / "bench-win-proxy"
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    prox = subprocess.Popen([sys.executable, "-I", __file__, "_track", str(path), str(rt / upstream)],
                            stdout=subprocess.PIPE, text=True, env={**os.environ, "APPJAIL_BENCH": "1"})
    try:
        for _ in range(100):
            if path.exists():
                break
            time.sleep(0.02)
        env = {**os.environ, "XDG_RUNTIME_DIR": str(rt), "WAYLAND_DISPLAY": path.name,
               "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")}
        start = time.time()
        app = subprocess.Popen([sys.executable, "-c", LAUNCHER, name, mode], env=env, start_new_session=True,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            ready, _, _ = select.select([prox.stdout], [], [], timeout)
            line = prox.stdout.readline() if ready else ""
            return float(line.split()[1]) - start if line.startswith("frame") else None
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(app.pid, signal.SIGKILL)
            app.wait()
    finally:
        prox.send_signal(signal.SIGTERM)
        prox.communicate(timeout=10)
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def window_sample(rt, name, mode, timeout, cold, attempts=3):
    """One first_frame of this mode. A `metadata` start that found no usable record of a full check (a `full` one stopped by
    its timeout leaves none) hashes everything and writes a new one: that sample is another mode's, so it is taken again."""
    from appjail import store
    record = store.check_record(name)

    def stamp():
        return record.stat().st_mtime_ns if record.exists() else None
    for _ in range(attempts):
        if cold:
            drop_caches()
        before = stamp()
        t = first_frame(rt, "bench-win", name, mode, timeout)
        if mode == "full" or t is None or before is not None and stamp() == before:
            return t
    raise SystemExit(f"{name}: every start hashes the app again, there is no `metadata` start to measure")


def bench_window(apps, reps, cold, timeout=90):
    print(f"\n== window: `run` until the first frame, {'cold' if cold else 'warm'} page cache, {reps} repetitions"
          " (headless weston; 'full' = the record removed, so the start hashes; 'metadata' = the check by metadata)")
    with weston("bench-win") as rt:
        for name in apps:
            first_frame(rt, "bench-win", name, "full", timeout)  # a first run: the app's own first-start work
            samples = {"full": [], "metadata": []}
            for i in range(reps):
                for mode in shuffled(samples, f"repetition {i + 1}"):
                    t = window_sample(rt, name, mode, timeout, cold)
                    if t is None:
                        print(f"  {name} {mode}: no frame within {timeout} s")
                    else:
                        samples[mode].append(t)
            for mode, times in samples.items():
                if times:
                    row(f"{name}: {mode} ({len(times)} of {reps})", times)


# -- metadata ----------------------------------------------------------------------------------------------------------

def bench_metadata(apps, reps, cold, small_files):
    from appjail import appimage, store
    before = drop_caches if cold else None
    print(f"\n== tree_metadata_digest against tree_digest ({'cold' if cold else 'warm'} page cache, {reps} repetitions)")
    roots = [(name, store.root_path(name)) for name in apps if store.root_path(name).is_dir()]
    with tempfile.TemporaryDirectory(prefix="bench-tree-", dir=Path.home()) as tmp:
        synthetic = Path(tmp)
        rnd = random.Random(3)
        for i in range(small_files):  # many small files, like an app with a large Python or Qt tree
            d = synthetic / f"d{i // 200:03d}"
            d.mkdir(exist_ok=True)
            (d / f"f{i:05d}.py").write_bytes(rnd.randbytes(rnd.randint(200, 16000)))
        roots.append((f"synthetic: {small_files} small files", synthetic))
        for label, root in roots:
            files, size = tree_size(root)
            print(f"- {label}: {files} files, {size / MB:.0f} MB")
            cases = (("appimage.tree_metadata_digest", lambda root=root: appimage.tree_metadata_digest(root)),
                     ("appimage.tree_digest", lambda root=root: appimage.tree_digest(root)))
            for case, samples in interleaved(cases, reps, before).items():
                row(case, samples, "ms")


def main():
    if len(sys.argv) == 4 and sys.argv[1] in ("_proxy", "_track"):
        serve_proxy(sys.argv[2], sys.argv[3], track=sys.argv[1] == "_track")
        return
    if os.environ.get("APPJAIL_BENCH") != "1":
        raise SystemExit("set APPJAIL_BENCH=1 and run this in a test guest (docs/develop/testing.md)")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sections", nargs="+", choices=["all", "prepare", "launch", "termfilter", "catalog", "wlproxy",
                                                    "wlfilter", "synth", "window", "metadata"])
    ap.add_argument("--quick", action="store_true", help="synth: a quarter of each workload")
    ap.add_argument("--out", help="synth: also write the numbers as JSON to this file")
    ap.add_argument("--native", metavar="PROGRAM",
                    help="wlfilter: also measure this program as the filter (the C++ prototype, native/wlfilter/)")
    ap.add_argument("--native-term", metavar="PROGRAM",
                    help="termfilter: also measure this program as the pump (the C++ prototype, native/termfilter/)")
    ap.add_argument("--small-files", type=int, default=20000, help="size of the synthetic tree of `metadata`")
    ap.add_argument("--apps", default="lagrange,obsidian,joplin")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--cold", action="store_true")
    ap.add_argument("--profile", action="store_true", help="cProfile the launch")
    ap.add_argument("--mb", type=int, default=100, help="termfilter volume")
    ap.add_argument("--catalog-apps", type=int, default=8000, help="the size of appjail-db's catalog")
    ap.add_argument("--seconds", type=int, default=11, help="length of each wlproxy client run")
    ap.add_argument("--sync", type=int, default=5000, help="wlproxy round trips")
    a = ap.parse_args()
    apps = [x for x in a.apps.split(",") if x]
    s = set(a.sections)
    every = "all" in s
    print(f"python {sys.version.split()[0]}, {os.cpu_count()} cpus, {os.uname().release}")
    if every or "prepare" in s:
        bench_prepare(apps, a.reps, a.cold)
    if every or "launch" in s:
        bench_launch(apps, a.reps, a.profile)
    if every or "termfilter" in s:
        bench_termfilter(a.mb, a.native_term)
    if every or "catalog" in s:
        bench_catalog(a.catalog_apps, a.reps)
    if every or "metadata" in s:
        bench_metadata(apps, a.reps, a.cold, a.small_files)
    if every or "window" in s:
        bench_window(apps, a.reps, a.cold)
    if every or "wlproxy" in s:
        bench_wlproxy(a.seconds, a.sync)
    if every or "wlfilter" in s:
        bench_wlfilter(a.seconds, a.sync)
        if a.native:
            bench_wlfilter(a.seconds, a.sync, [a.native], label=a.native)
    if every or "synth" in s:
        bench_synth(a.native, a.quick, a.out)


if __name__ == "__main__":
    main()
