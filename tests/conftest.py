# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from appjail import history, portal, store
from appjail.errors import RunError

from .helpers import Harness


@pytest.fixture(autouse=True)
def no_history(monkeypatch):
    """Most tests do not need (or want) a git repository in the fake config directory."""
    monkeypatch.setattr(history, "enabled", False)


@pytest.fixture(autouse=True)
def no_portal_store(monkeypatch):
    """No test reaches the real session bus's permission store unless it installs its own double."""
    def unreachable(*a, **k):
        raise RunError("no permission store in tests")
    monkeypatch.setattr(portal, "bus_call", unreachable)


@pytest.fixture(scope="session")
def display():
    """One X server (Xvfb) for every window of the run. Tk keeps its connection to the first X server it opened until
    the process ends, so a second server, after the first stopped, makes Xlib end the whole run at the next event;
    stopping and restarting one on the same number races with its lock file."""
    if not shutil.which("Xvfb"):
        pytest.skip("Xvfb is not installed")
    num = f":{90 + os.getpid() % 500}"
    proc = subprocess.Popen(["Xvfb", num, "-screen", "0", "1024x768x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    old = os.environ.get("DISPLAY")
    os.environ["DISPLAY"] = num
    yield num
    proc.terminate()
    proc.wait()
    if old is None:
        os.environ.pop("DISPLAY", None)
    else:
        os.environ["DISPLAY"] = old


@pytest.fixture
def data(tmp_path, monkeypatch):
    """An empty data directory for tests that use the index or store directly (no config directory)."""
    monkeypatch.setenv("APPJAIL_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


@pytest.fixture
def h(tmp_path, monkeypatch):
    monkeypatch.setenv("APPJAIL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("APPJAIL_CONFIG_DIR", str(tmp_path / "config"))
    return Harness()


@pytest.fixture
def sandbox(monkeypatch):
    base = Path(tempfile.mkdtemp(prefix="bj"))
    monkeypatch.setenv("APPJAIL_DATA_DIR", str(base / "data"))
    monkeypatch.setenv("APPJAIL_CONFIG_DIR", str(base / "config"))
    yield base
    store.remove_tree(base)


@pytest.fixture
def runtime():
    """A fake XDG_RUNTIME_DIR holding real unix sockets (short path: sun_path is limited)."""
    base = Path(tempfile.mkdtemp(prefix="rt"))
    (base / "pulse").mkdir()
    socks = []

    def sock(rel):
        s = socket.socket(socket.AF_UNIX)
        s.bind(str(base / rel))
        s.listen(1)
        socks.append(s)

    sock("wayland-test")
    sock("pipewire-0")
    sock("pulse/native")
    yield base
    for s in socks:
        s.close()
    shutil.rmtree(base)
