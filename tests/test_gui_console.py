# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from appjail.console import Abort
from appjail.gui import apps, worker
from appjail.gui.console import GuiConsole

from .helpers import wait_for


def answer_with(console, *values):
    """Play the Tk thread: answer each ("ask", request) with the next value. When it ends, for whatever reason, the
    window is gone: a prompt nobody answered is then canceled, and the test fails instead of waiting."""
    seen = []
    console.gone = threading.Event()

    def loop():
        try:
            for v in values:
                kind, req = console.events.get(timeout=5)
                assert kind == "ask"
                seen.append(req)
                req.reply(v)
        finally:
            console.gone.set()
    t = threading.Thread(target=loop)
    t.start()
    return t, seen


def test_out_is_cleaned_and_queued():
    events = queue.Queue()
    c = GuiConsole(events)
    c.out("hi \x1b[31mred\x1b[0m")
    c.warn("careful")
    assert [events.get_nowait() for _ in range(2)] == [("out", "hi red"), ("out", "! warning: careful")]


def test_confirm_default_no_and_review():
    events = queue.Queue()
    c = GuiConsole(events)
    c.out("before: a")
    events.get_nowait()
    t, seen = answer_with(c, False)
    assert c.confirm("Save?") is False
    t.join(10)
    assert seen[0].default is False and seen[0].review == ("before: a",)


def test_a_confirmation_defaults_to_no_even_when_the_command_asks_with_yes():
    c = GuiConsole(queue.Queue())
    t, seen = answer_with(c, True)
    assert c.confirm("Write the menu entry?", default=True) is True
    t.join(10)
    assert seen[0].default is False


def test_the_review_holds_everything_the_command_said():
    events = queue.Queue()
    c = GuiConsole(events)
    c.warn("the owner changed")
    for n in range(100):
        c.out(f"app {n}")
    while not events.empty():
        events.get_nowait()
    t, seen = answer_with(c, False)
    c.confirm("Install?")
    t.join(10)
    assert len(seen[0].review) == 101 and seen[0].review[0] == "! warning: the owner changed"


CLOSED_WINDOW = """
import os, queue, sys, time
from appjail.gui import worker
events = queue.Queue()
worker.spawn_detached([], events)
assert events.get(timeout=20) == ("out", "started")
os._exit(0)
"""


def test_an_app_goes_on_printing_after_the_window_is_gone(tmp_path):
    """The window's process ends with the app's output pipe open; a later write must not kill the app."""
    fake = tmp_path / "appjail"  # stands in for `python -m appjail`
    fake.write_text('#!/bin/sh\necho started\n'
                    'n=0; while [ ! -e "$0.go" ]; do [ $n -lt 1200 ] || exit 1; sleep 0.05; n=$((n+1)); done\n'
                    'i=0; while [ $i -lt 2000 ]; do echo "line $i"; i=$((i+1)); done\ntouch "$0.end"\n')
    fake.chmod(0o755)
    code = f"import sys; sys.executable = {str(fake)!r}\n" + CLOSED_WINDOW
    src = str(Path(worker.cli.__file__).resolve().parent.parent)
    try:
        subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": src}, check=True, timeout=50)
    finally:
        (tmp_path / "appjail.go").touch()  # also ends the fake app when the window's process failed
    assert wait_for((tmp_path / "appjail.end").exists, 10)


def test_an_app_that_cannot_start_leaves_no_process(monkeypatch):
    started, popen = [], subprocess.Popen

    def start(argv, **kw):
        if argv[0] != "tee":
            raise OSError("no process can be started")
        started.append(popen(argv, **kw))
        return started[-1]
    monkeypatch.setattr(worker.subprocess, "Popen", start)
    with pytest.raises(OSError, match="no process"):
        worker.spawn_detached(["run", "app"], queue.Queue())
    assert started[0].returncode is not None  # ended and reaped


def test_every_prompt_carries_the_review():
    events = queue.Queue()
    c = GuiConsole(events)
    c.out("1. text/plain")
    events.get_nowait()
    t, seen = answer_with(c, "text/plain", 0)
    c.ask("Types?")
    c.choose("pick", ["a"])
    t.join(10)
    assert all(r.review == ("1. text/plain",) for r in seen)


def test_canceled_dialog_aborts():
    events = queue.Queue()
    c = GuiConsole(events)
    t, _ = answer_with(c, None)
    with pytest.raises(Abort):
        c.confirm("Save?")
    t.join(10)


def test_choose_and_ask():
    events = queue.Queue()
    c = GuiConsole(events)
    t, seen = answer_with(c, 1, "  text ")
    assert c.choose("pick", ["a", "b\x1b[0m"]) == 1
    assert c.ask("name?") == "text"
    t.join(10)
    assert seen[0].options == ("a", "b")


def test_run_command_streams_output_and_done(h):
    events = queue.Queue()
    worker.run_command(["list"], events).join(timeout=10)
    items = []
    while not events.empty():
        items.append(events.get_nowait())
    assert items[0] == ("out", "No apps installed.")
    assert items[-1] == ("done", 0)


def test_run_command_invalid_arguments_do_not_kill_the_thread(h, capsys):
    events = queue.Queue()
    worker.run_command(["no-such-command"], events).join(timeout=10)
    items = [events.get_nowait() for _ in range(events.qsize())]
    assert items[-1] == ("done", 2)


def test_prompting_command_through_the_bridge(h):
    h.add()
    events = queue.Queue()
    gone = threading.Event()
    t = worker.run_command(["remove", "app"], events, gone)
    try:
        kind, req = events.get(timeout=10)  # the first "out" lines come first
        while kind == "out":
            kind, req = events.get(timeout=10)
        assert kind == "ask" and req.kind == "confirm" and req.default is False
        req.reply(False)
    finally:
        gone.set()  # a failed check above must not leave the worker, which is no daemon, waiting for an answer
        t.join(timeout=10)
    assert not t.is_alive()
    assert events.get(timeout=5)[0] == "out"  # "canceled"
    assert apps.rows()[0][0] == "app"


def test_rows_lists_installed_apps(h):
    h.add()
    (row,) = apps.rows()
    assert row[0] == "app" and "display=wayland" in row[4] and row[5] == ""
    assert apps.load_permissions("app")["display"] == "wayland"
    assert apps.load_permissions("app")["env"] == ()


def test_load_permissions_carries_the_env_pairs(h):
    from dataclasses import replace

    from appjail import manifest, store
    h.add()
    m = manifest.load(store.manifest_path("app"))
    manifest.dump(store.manifest_path("app"), replace(m, env=(("A", "1"), ("B", "x=y"))))
    assert apps.load_permissions("app")["env"] == ("A=1", "B=x=y")


def test_rows_marks_unreadable_manifest(h):
    from appjail import store
    p = store.manifest_path("bad")
    p.parent.mkdir(parents=True)
    p.write_text("not toml [")
    assert "unreadable" in apps.rows()[0][5]


def test_rows_shows_granted_portal_interfaces(h):
    h.add(extra=["--allow", "portals", "--portal", "Camera"])
    (row,) = apps.rows()
    assert "portals" in row[4] and "portal:" in row[4]


def test_portal_grants_lists_interfaces_and_documents(h, monkeypatch):
    from appjail import portal
    h.add(extra=["--allow", "portals", "--portal", "Camera"])
    monkeypatch.setattr(portal, "granted_documents", lambda app, env: {"abc": ["read", "write"]})
    header, grants = apps.portal_grants("app", {})
    assert header == ["Portal interfaces: Camera", "Document grants: 1"]
    assert [d for d, _ in grants] == ["abc"] and "abc  [read, write]" in grants[0][1]


def test_portal_grants_reports_unreachable_store(h):
    h.add()
    header, grants = apps.portal_grants("app", {})
    assert "none beyond the defaults" in header[0] and "unavailable" in header[1] and grants == []


def test_portal_grants_lists_documents_also_without_a_readable_manifest(h, monkeypatch):
    from appjail import portal, store
    h.add()
    store.manifest_path("app").write_text("not TOML")
    monkeypatch.setattr(portal, "granted_documents", lambda app, env: {"abc": ["read"]})
    header, grants = apps.portal_grants("app", {})
    assert "unreadable manifest" in header[0] and [d for d, _ in grants] == ["abc"]  # they can still be revoked one by one
