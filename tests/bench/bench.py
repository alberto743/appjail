# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Benchmarks of appjail's own work (docs/develop/performance-evidence.md).

Run by hand in a test guest, never on the host and never in the suite:

    tests/vm/sync.sh && tests/vm/ssh.sh 'cd ~/appjail && APPJAIL_BENCH=1 PYTHONPATH=src python3 tests/bench/bench.py all'

Sections: prepare (the hashes checked before every run, on the apps installed in the guest), launch (the phases of
`run` until the jail would start, under a headless weston), termfilter (the cleaning of an app's terminal output),
catalog (parsing and searching a catalog the size of appjail-db's), wlproxy (a pass-through Wayland proxy in pure
Python, the price of a filtering proxy written in the standard library). `--cold` drops the page cache before each
repetition of `prepare` (sudo inside the guest).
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
import stat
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
        for label, fn in cases:
            row(label, timed(fn, reps, before), per=size / MB, per_unit="MB/s")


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


PATCHED = {"prepare": "prepare (hashes)", "_private_audio": "private audio", "_seccomp_filter": "seccomp filter",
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

def bench_termfilter(size_mb):
    from appjail import termfilter
    print(f"\n== termfilter: {size_mb} MB through a pipe")
    rnd = random.Random(1)
    plain = "".join(f"{rnd.random():.12f} line of ordinary program output number {i}\n" for i in range(2000)).encode()
    colour = "".join(f"\x1b[3{i % 8}mword{i}\x1b[0m \x1b[1mbold\x1b[0m\n" for i in range(4000)).encode()
    for label, block in (("plain text", plain), ("dense colour escapes", colour)):
        total = size_mb * MB
        for kind in ("python copy (os.read/os.write)", "termfilter._pump"):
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
                if kind.startswith("python copy"):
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
    row("json.loads only", timed(lambda: json.loads(text), reps), "ms")
    row("catalog.parse (validate and clean)", timed(lambda: catalog.parse(text), reps), "ms")
    src = types.SimpleNamespace(name="bench")
    saved = indexstore.loaded
    indexstore.loaded = lambda: [(src, catalog.parse(text))]  # what `search` does: read and parse every catalog
    try:
        row("index.search (parse + rank)", timed(lambda: index.search(["music", "editor"]), reps), "ms")
    finally:
        indexstore.loaded = saved


# -- wlproxy -----------------------------------------------------------------------------------------------------------

MAX_FDS = 28  # libwayland's limit per message batch


class FirstFrame:
    """Watches one client's requests and prints the wall time of its first wl_surface.attach of a buffer: the first frame.

    It tracks what a filter would: the registry, the wl_compositor bound from it and the surfaces it creates.
    """

    def __init__(self, seen):
        self.registries, self.compositors, self.surfaces, self.seen = set(), set(), set(), seen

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
        elif obj in self.surfaces and opcode == 1 and not self.seen:  # wl_surface.attach(buffer, x, y)
            if struct.unpack_from("<I", buf, body)[0]:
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
    env = {**os.environ, "XDG_RUNTIME_DIR": str(rt), "WAYLAND_DISPLAY": display}
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(seconds)
    p.send_signal(signal.SIGINT)
    p.wait(timeout=10)


def sync_roundtrips(path, n):
    """n wl_display.sync round trips on one connection: the latency a proxy adds to every request that waits."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(str(path))
    out, buf = [], b""
    for _ in range(n):
        t = time.perf_counter()
        s.sendall(struct.pack("<III", 1, (12 << 16) | 0, 2))  # wl_display.sync(new_id 2)
        done = False
        while not done:
            buf += s.recv(4096)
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
        row("sync round trip, direct", sync_roundtrips(rt / "bench-wl", n_sync), "ms")
        with proxy(rt, "bench-wl", "bench-wl-proxy") as res:
            samples = sync_roundtrips(rt / "bench-wl-proxy", n_sync)
        row("sync round trip, through the proxy", samples, "ms")

        direct = egl_fps(rt, "bench-wl", seconds)
        with proxy(rt, "bench-wl", "bench-wl-proxy") as res:
            proxied = egl_fps(rt, "bench-wl-proxy", seconds)
        print(f"  weston-simple-egl -b (no vsync)       direct {direct:8.0f} fps   proxy {proxied:8.0f} fps"
              f"   ({proxied / direct:.0%})")
        print(f"    proxy: {res['messages'] / seconds:9.0f} messages/s, {res['bytes'] / seconds / MB:6.2f} MB/s, "
              f"{res['fds']} fds, CPU {res['cpu'] / seconds:.0%} of one core")

        for label, cmd in (("weston-simple-shm (vsync)", ["weston-simple-shm"]),
                           ("weston-simple-egl (vsync)", ["weston-simple-egl"])):
            with proxy(rt, "bench-wl", "bench-wl-proxy") as res:
                client_cpu(cmd, rt, "bench-wl-proxy", seconds)
            print(f"  {label:36s} proxy {res['messages'] / seconds:7.0f} messages/s, "
                  f"CPU {res['cpu'] / seconds:.1%} of one core")


# -- window ------------------------------------------------------------------------------------------------------------

LAUNCHER = """
import sys
from appjail import appimage, manifest, runner, store
name, mode = sys.argv[1], sys.argv[2]
if mode == "skip":  # what a check by metadata would leave: about a millisecond, so nothing (performance-evidence.md)
    pin = manifest.load(store.manifest_path(name)).sha256
    tree = store.tree_marker(name).read_text().strip()
    store.sha256_file = lambda path: pin
    appimage.tree_digest = lambda root: tree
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


def bench_window(apps, reps, cold, timeout=90):
    print(f"\n== window: `run` until the first frame, {'cold' if cold else 'warm'} page cache, {reps} repetitions"
          " (headless weston; 'skip' = the hashes replaced by their recorded values)")
    with weston("bench-win") as rt:
        for name in apps:
            first_frame(rt, "bench-win", name, "hash", timeout)  # a first run: the app's own first-start work
            for mode in ("hash", "skip"):
                samples = []
                for _ in range(reps):
                    if cold:
                        drop_caches()
                    t = first_frame(rt, "bench-win", name, mode, timeout)
                    if t is None:
                        print(f"  {name} {mode}: no frame within {timeout} s")
                        break
                    samples.append(t)
                if samples:
                    row(f"{name}: {mode}", samples)


# -- metadata ----------------------------------------------------------------------------------------------------------

def metadata_walk(root):
    """A candidate check by metadata: path, inode, size, mtime, ctime, mode and link count of every entry."""
    out, stack = [], [""]
    while stack:
        rel = stack.pop()
        with os.scandir(os.path.join(root, rel)) as it:
            for e in sorted(it, key=lambda e: e.name):
                s = e.stat(follow_symlinks=False)
                path = os.path.join(rel, e.name)
                out.append((path, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_mode, s.st_nlink))
                if stat.S_ISDIR(s.st_mode):
                    stack.append(path)
    return out


def bench_metadata(apps, reps, cold, small_files):
    from appjail import appimage, store
    before = drop_caches if cold else None
    print(f"\n== metadata walk against tree_digest ({'cold' if cold else 'warm'} page cache, {reps} repetitions)")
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
            row("metadata walk", timed(lambda root=root: metadata_walk(root), reps, before), "ms")
            row("appimage.tree_digest", timed(lambda root=root: appimage.tree_digest(root), reps, before), "ms")


def main():
    if len(sys.argv) == 4 and sys.argv[1] in ("_proxy", "_track"):
        serve_proxy(sys.argv[2], sys.argv[3], track=sys.argv[1] == "_track")
        return
    if os.environ.get("APPJAIL_BENCH") != "1":
        raise SystemExit("set APPJAIL_BENCH=1 and run this in a test guest (docs/develop/testing.md)")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sections", nargs="+", choices=["all", "prepare", "launch", "termfilter", "catalog", "wlproxy",
                                                    "window", "metadata"])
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
        bench_termfilter(a.mb)
    if every or "catalog" in s:
        bench_catalog(a.catalog_apps, a.reps)
    if every or "metadata" in s:
        bench_metadata(apps, a.reps, a.cold, a.small_files)
    if every or "window" in s:
        bench_window(apps, a.reps, a.cold)
    if every or "wlproxy" in s:
        bench_wlproxy(a.seconds, a.sync)


if __name__ == "__main__":
    main()
