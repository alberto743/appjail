# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Helpers shared by several test modules (fixtures are in conftest.py)."""

import contextlib
import hashlib
import os
import shutil
import struct
import subprocess
import time
import zlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from appjail import (
    cli,
    dbusproxy,
    github,
    jail,
    manifest,
    runtimejail,
    seccomp,
    store,
)
from appjail.cli import Abort
from appjail.console import error_text
from appjail.manifest import Manifest, Permissions
from appjail.services import Services


def stub(extra=b""):
    """Minimal type-2 runtime: ELF64 header whose section table ends at byte 64."""
    h = bytearray(64)
    h[:4] = b"\x7fELF"
    h[4], h[5] = 2, 1
    h[8:11] = b"AI\x02"
    struct.pack_into("<Q", h, 0x28, 64)
    struct.pack_into("<HH", h, 0x3A, 64, 0)
    return bytes(h) + extra


def write_image(path, fs):
    Path(path).write_bytes(stub(fs))


FAKE_APPIMAGE = b"\x7fELF\x02\x01\x01\x00AI\x02" + b"payload" * 10
SHA = hashlib.sha256(FAKE_APPIMAGE).hexdigest()
NOW = datetime(2026, 10, 17, tzinfo=UTC)


class FakeClient:
    def __init__(self, info_=None, release_=None, attestation=True, bundles=()):
        self._info, self._release, self._att = info_ or info(), release_ or release(asset()), attestation
        self._bundles = list(bundles)
        self.calls = []

    def attestation_bundles(self, source, sha):
        self.calls.append(("attestation_bundles", source, sha))
        return self._bundles

    def repo_info(self, source):
        self.calls.append(("repo_info", source))
        return self._info

    def latest_release(self, source, prereleases=False):
        self.calls.append(("latest_release", source))
        return self._release

    def release_by_tag(self, source, tag):
        self.calls.append(("release_by_tag", source, tag))
        return self._release

    def has_attestation(self, source, sha):
        return self._att


class Harness:
    def __init__(self):
        self.downloads, self.extractions = [], []

    def download(self, content=FAKE_APPIMAGE):
        def download(url, stage, filename, expected_size):
            self.downloads.append((url, expected_size))
            path = Path(stage) / filename
            path.write_bytes(content)
            return path
        return download

    def extract(self, appimage_, dest, fallback=False):
        self.extractions.append((Path(appimage_), Path(dest), fallback))
        (Path(dest) / "usr").mkdir(parents=True)
        (Path(dest) / "AppRun").write_text("#!/bin/sh\n")
        return 2, 20

    def add(self, client=None, answers=("y",), extra=(), download=None, extract=None, extract_ok=lambda: True,
            source="o/App"):
        console = Script(answers)
        parsed = cli.build_parser().parse_args(["add", source, *extra])
        svc = Services(download=download or self.download(), extract=extract or self.extract, extract_ok=extract_ok)
        cli.cmd_add(parsed, client or FakeClient(), console, svc, now=NOW)
        return console

    def assert_nothing_installed(self, name="app"):
        assert not store.manifest_path(name).exists()
        assert not store.app_dir(name).exists()
        assert not store.staging_root().exists() or list(store.staging_root().iterdir()) == []


class Answers(cli.Console):
    """Console with scripted answers for the e2e tests: no recording of the prompts. When the answers run out it
    gives `default`, or raises IndexError if there is none."""

    def __init__(self, answers=(), default=None):
        self.answers, self.default, self.lines = list(answers), default, []

    def out(self, line="", max_len=None):
        self.lines.append(line)

    def warn(self, line, max_len=None):
        self.lines.append("! warning: " + line)

    def error(self, line):
        self.lines.append(error_text(line))

    def ask(self, prompt):
        return self.answers.pop(0) if self.answers or self.default is None else self.default


class Script(cli.Console):
    """Console with scripted answers; records output instead of printing."""

    def __init__(self, answers=()):
        self.answers, self.lines = list(answers), []

    def out(self, line="", max_len=None):
        self.lines.append(line)

    def warn(self, line, max_len=None):
        self.lines.append("! warning: " + line)

    def error(self, line):
        self.lines.append(error_text(line))

    def ask(self, prompt):
        self.lines.append("? " + prompt)
        if not self.answers:
            raise Abort("no input available")
        return str(self.answers.pop(0))

    @property
    def text(self):
        return "\n".join(self.lines)


def asset(name="App-1.0-x86_64.AppImage", sha=SHA, size=None):
    size = len(FAKE_APPIMAGE) if size is None else size
    return github.Asset(name, size, sha, f"https://github.com/o/App/releases/download/v1.0/{name}")


def info(**kw):
    base = {"full_name": "o/App", "owner": "o", "owner_id": 42, "owner_type": "User", "owner_created_at": "2015-01-02T03:04:05Z",
                "stars": 500, "fork": False, "parent": "", "archived": False, "description": "An app",
                "html_url": "https://github.com/o/App", "renamed": False}
    base.update(kw)
    return github.RepoInfo(**base)


def release(*assets, tag="v1.0"):
    return github.Release(tag, "2026-09-30T02:40:02Z", False, f"https://github.com/o/App/releases/tag/{tag}", tuple(assets))


NEW_IMAGE = FAKE_APPIMAGE + b"-v2"
NEW_SHA = hashlib.sha256(NEW_IMAGE).hexdigest()
T0 = NOW


def release2(sha=NEW_SHA, tag="v2.0", published="2026-10-10T00:00:00Z", name="App-2.0-x86_64.AppImage", size=None):
    size = len(NEW_IMAGE) if size is None else size
    a = github.Asset(name, size, sha, f"https://github.com/o/App/releases/download/{tag}/{name}")
    return github.Release(tag, published, False, f"https://github.com/o/App/releases/tag/{tag}", (a,))


def installed(h, **kw):
    h.add(**kw)
    return store.manifest_path("app")


def update(h, client, answers=("y",), days=7, now=T0, app="app", extra=(), download=None, extract=None,
           extract_ok=lambda: True, **kw):
    console = Script(answers)
    args = cli.build_parser().parse_args(["update", *([app] if app else []), "--quarantine", str(days), *extra])
    svc = Services(download=download or h.download(NEW_IMAGE), extract=extract or h.extract, extract_ok=extract_ok, **kw)
    code = cli.cmd_update(args, client, console, svc, now=now)
    return code, console


class UrlServer:
    """A stand-in for the jailed URL fetcher: serves `content`, answers the cheap check like fetcher.check does."""

    def __init__(self, content=FAKE_APPIMAGE, etag='"e1"', ranges=True):
        self.content, self.etag, self.ranges = content, etag, ranges
        self.last_modified = "Tue, 20 Oct 2026 08:00:00 GMT"
        self.http_hop = False
        self.downloads, self.checks, self.private = 0, [], []

    def download(self, url, stage, filename, max_size, private_redirects=False):
        self.downloads += 1
        self.private.append(private_redirects)
        path = Path(stage) / filename
        path.write_bytes(self.content)
        return path, {"size": len(self.content), "final_url": url, "http_hop": self.http_hop, "etag": self.etag,
                      "last_modified": self.last_modified}

    def check(self, url, stage, etag=None, last_modified=None, private_redirects=False):
        from appjail import fetcher
        self.checks.append((etag, last_modified))
        self.private.append(private_redirects)
        if etag and etag == self.etag:
            return {"status": "unchanged"}
        got = {"etag": self.etag, "last_modified": self.last_modified}
        if not self.ranges:
            return {"status": "no-range", **got}
        probe = Path(stage) / "probe"
        probe.write_bytes(self.content)
        size, chunks = fetcher.fingerprint_file(probe)
        return {"status": "fingerprint", "size": size, "chunks": chunks, **got}

    @property
    def kw(self):
        return {"download_url": self.download, "check_url": self.check}


URL_APP = "https://example.org/dl/App.AppImage"


def install_url(h, server, *extra, answers=("y",)):
    """`add --url` of a stand-in server as the app 'app'."""
    from appjail import cmd_addimage
    console = Script(answers)
    args = cli.build_parser().parse_args(["add", "--url", URL_APP, "--name", "app", *extra])
    svc = Services(download_url=server.download, extract=h.extract, extract_ok=lambda: True)
    cmd_addimage.cmd_add_url(args, console, svc, now=NOW)
    server.downloads = 0  # counts what the update does
    return console


def install_file(h, path, *extra, answers=("y",)):
    from appjail import cmd_addimage
    console = Script(answers)
    args = cli.build_parser().parse_args(["add", "--file", str(path), "--name", "app", *extra])
    cmd_addimage.cmd_add_file(args, console, Services(extract=h.extract, extract_ok=lambda: True), now=NOW)
    return console


needs_proxy = pytest.mark.skipif(not os.access(dbusproxy.PROXY, os.X_OK) or not shutil.which("dbus-daemon"),
                                 reason="needs xdg-dbus-proxy and dbus-daemon (run provision.sh)")


integration = pytest.mark.skipif(os.environ.get("APPJAIL_INTEGRATION") != "1",
                                 reason="real bwrap: run in the test guest (APPJAIL_INTEGRATION=1)")
needs_pasta = pytest.mark.skipif(not jail.find_pasta(), reason="needs pasta (package passt)")


@contextlib.contextmanager
def NO_RESTRICTION(env, app_id=None):
    """Stands in for a compositor without wp_security_context_v1."""
    yield None


@contextlib.contextmanager
def RESTRICTED(env, app_id=None):
    """Stands in for a compositor with wp_security_context_v1: a restricted socket (here the test runtime's)."""
    yield str(Path(env["XDG_RUNTIME_DIR"]) / env.get("WAYLAND_DISPLAY", "wayland-test"))


def NO_PRIVILEGED(env, path):
    """Stands in for reading the registry of the app's Wayland socket: a socket that lists nothing privileged."""
    return {"wl_compositor", "xdg_wm_base", "wl_seat", "wl_data_device_manager"}


# What a test of `runner.launch` passes to stand in for the compositor: `runner.launch(..., **COMPOSITOR)`. A test of the
# Wayland rule itself picks its own stand-ins instead.
@contextlib.contextmanager
def PASS_THROUGH(upstream, runtime_dir, full=False, warn=None, debug=None):
    """Stands in for the filtering Wayland proxy (wayland.FilteringProxy): the app gets the socket the proxy would filter."""
    yield upstream


COMPOSITOR = {"restricted": RESTRICTED, "registry": NO_PRIVILEGED, "wl_proxy": PASS_THROUGH}


def build(sandbox, runtime, **perms):
    root = sandbox / "root"
    root.mkdir(exist_ok=True)
    etc = sandbox / "etc"
    etc.mkdir(exist_ok=True)
    # the real ids, like runner.prepare: a fixed 1000 hid a bug on CI runners (uid 1001), where Xwayland could not
    # look up its user and refused the app's own clients
    (etc / "passwd").write_text(f"app:x:{os.getuid()}:{os.getgid()}::/home/app:/bin/sh\n")
    (etc / "group").write_text(f"app:x:{os.getgid()}:\n")
    home = sandbox / "home"
    home.mkdir(exist_ok=True)
    env = {"XDG_RUNTIME_DIR": str(runtime), "WAYLAND_DISPLAY": "wayland-test", "LANG": "it_IT.UTF-8", "SECRET": "x"}
    kw = {"root": root, "home": home, "etc_dir": etc, "perms": Permissions(**perms), "uid": os.getuid(), "host_env": env,
              "command": ["/app/AppRun"]}
    return kw


def pairs(args, flag):
    return [tuple(args[i + 1:i + 3]) for i, a in enumerate(args) if a == flag]


FACTS = r'''#!/usr/bin/python3
import json, os, socket

def ls(p):
    try:
        return sorted(os.listdir(p))
    except OSError:
        return None

def writable(p):
    try:
        open(p, "w").close(); os.unlink(p); return True
    except OSError:
        return False

def connects(p):
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(p); return True
    except OSError:
        return False
    finally:
        s.close()

rt = os.environ["XDG_RUNTIME_DIR"]
caps = [l for l in open("/proc/self/status") if l.startswith("CapEff")][0].split()[1]
print(json.dumps({
    "home": os.environ["HOME"], "slash_home": ls("/home"), "app_home": ls("/home/app"),
    "rt": ls(rt), "wayland": connects(rt + "/wayland-0"),
    "pipewire": os.path.exists(rt + "/pipewire-0"), "pulse": os.path.exists(rt + "/pulse/native"),
    "x11": os.path.exists("/tmp/.X11-unix"), "tmp": ls("/tmp"), "caps": caps, "pid": os.getpid(),
    "ifaces": [n for _, n in socket.if_nameindex()], "env": sorted(os.environ),
    "w_root": writable("/x"), "w_app": writable("/app/x"), "w_home": writable("/home/app/x"),
    "w_usr": writable("/usr/x"), "host": socket.gethostname(), "uid": os.getuid(),
    "docs": os.path.exists("/home/app/Documents"), "args": os.sys.argv[1:],
}))
'''


def outside_dir():
    """An existing directory outside the home and outside /tmp (which cannot be granted), for absolute-path grants."""
    for d in ("/srv", "/mnt", "/opt"):
        if os.path.isdir(d):
            return d
    pytest.skip("no /srv, /mnt or /opt to grant")


def run_in_jail(sandbox, runtime, script=FACTS, extra=(), host_home=None, **perms):
    kw = build(sandbox, runtime, **perms)
    (kw["root"] / "AppRun").write_text(script)
    (kw["root"] / "AppRun").chmod(0o755)
    kw["command"] = ["/app/AppRun", *extra]
    fd = seccomp.open_fd(kw["perms"].userns, kw["perms"].devel)
    try:
        with runtimejail.Grants(kw["perms"].dirs, (), host_home or Path.home()) as opened:
            args = runtimejail.runtime_args(**kw, seccomp_fd=fd, binds=opened.args())
            return jail.supervise([jail.find_bwrap(), *args], timeout=60, pass_fds=(fd, *opened.fds))
    finally:
        os.close(fd)


def install(sandbox, name="app", content=b"image-bytes", sha=None, **perms):
    store.appimage_path(name).parent.mkdir(parents=True, exist_ok=True)
    store.appimage_path(name).write_bytes(content)
    digest = store.sha256_file(store.appimage_path(name))
    m = Manifest(name=name, source="github:o/r", asset_pattern="*", owner_id=1, version="v1", sha256=sha or digest,
                 evidence_tier=3, published_at="2026-01-01T00:00:00Z", permissions=Permissions(**perms))
    manifest.dump(store.manifest_path(name), m)
    return digest


@contextlib.contextmanager
def unblock_fifo_after(fifo, timeout=10):
    """For a test of code that must never wait on `fifo`: past `timeout` seconds, a writer opens and closes it, so a
    blocking open or read returns (at end-of-file) instead of hanging the suite, and the test fails."""
    import threading
    done, fired = threading.Event(), []

    def unblock():
        if done.wait(timeout):
            return
        fired.append(True)
        while not done.is_set():  # until a reader is there to release (a non-blocking writer open needs one)
            try:
                os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                done.wait(0.05)
    t = threading.Thread(target=unblock, daemon=True)
    t.start()
    try:
        yield
    finally:
        done.set()
        t.join(5)
    assert not fired, f"the code waited on {fifo}"


def wait_for(condition, timeout, interval=0.1):
    """Poll `condition` until it is true or `timeout` seconds pass; return whether it became true."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)
    return True


@contextlib.contextmanager
def headless_weston(sandbox, socket):
    """Run a headless weston with Wayland socket `socket` in the user's runtime directory; yields that directory.
    Skips the test when there is no runtime directory or weston does not come up."""
    rt = Path(f"/run/user/{os.getuid()}")
    if not rt.is_dir():
        pytest.skip("no /run/user/<uid> in this session")
    with open(sandbox / "weston.log", "w") as log:
        weston = subprocess.Popen(["weston", "--backend=headless", "--renderer=pixman", f"--socket={socket}"],
                                  env={"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(rt)}, stdout=log, stderr=log)
        try:
            if not wait_for(lambda: (rt / socket).exists(), 5.0):
                pytest.skip("weston headless did not start: " + (sandbox / "weston.log").read_text()[-300:])
            yield rt
        finally:
            weston.terminate()
            weston.wait(timeout=10)


class Extractor:
    """An extractor that makes a minimal tree and counts how often it ran."""

    def __init__(self):
        self.calls = 0

    def __call__(self, image, dest, fallback=False):
        self.calls += 1
        (Path(dest) / "usr").mkdir(parents=True)
        (Path(dest) / "AppRun").write_text("#!/bin/sh\n")
        return 1, 1


def make_png(size=64, color=6, depth=8, interlace=False, extra=(), width=None):
    """A valid PNG of flat pixels, built with the standard library. `extra` is a list of (type, body) chunks put before IDAT."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    width = width or size
    if interlace:
        passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
        dims = [((width - x + dx - 1) // dx, (size - y + dy - 1) // dy) for x, y, dx, dy in passes]
    else:
        dims = [(width, size)]
    raw = b"".join(b"\0" + b"\x40" * ((w * channels * depth + 7) // 8) for w, h in dims if w > 0 and h > 0 for _ in range(h))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    chunks = [chunk(b"IHDR", struct.pack(">IIBBBBB", width, size, depth, color, 0, 0, int(interlace)))]
    if color == 3:
        chunks.append(chunk(b"PLTE", bytes(i % 256 for i in range(3 * (1 << depth)))))
    chunks += [chunk(kind, body) for kind, body in extra]
    chunks += [chunk(b"IDAT", zlib.compress(raw)), chunk(b"IEND", b"")]
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunks)


def png_info(data):
    """(width, height, distinct pixel bytes) of a PNG, decoded with the standard library (8-bit RGB/RGBA, filters applied)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width, height, depth, ctype = 8, b"", 0, 0, 0, 0
    while pos < len(data):
        n = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            width, height, depth, ctype = int.from_bytes(body[:4], "big"), int.from_bytes(body[4:8], "big"), body[8], body[9]
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    assert depth == 8 and ctype in (2, 6), (depth, ctype)
    bpp = 3 if ctype == 2 else 4
    raw = zlib.decompress(idat)
    stride = width * bpp
    prev = bytearray(stride)
    colors = set()
    for y in range(height):
        row = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        ft = raw[y * (stride + 1)]
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 1:
                row[i] = (row[i] + a) & 255
            elif ft == 2:
                row[i] = (row[i] + b) & 255
            elif ft == 3:
                row[i] = (row[i] + ((a + b) >> 1)) & 255
            elif ft == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        colors.update(bytes(row[i:i + bpp]) for i in range(0, stride, bpp))
        prev = row
    return width, height, len(colors)


def permission_lines_text(p):
    """What the review shows for these permissions, as one string."""
    from appjail import permargs
    return "; ".join(f"{label}: {text}" for label, text in permargs.permission_lines(p))
