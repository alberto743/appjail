# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import os
import shutil

import pytest

from appjail import cli, history, store

from .helpers import Script, UrlServer, install_url, update

needs_git = pytest.mark.skipif(not (os.environ.get("APPJAIL_INTEGRATION") == "1" and shutil.which("git")),
                               reason="real bwrap and git: run in the test guest")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(history, "enabled", True)


@needs_git
def test_add_perms_and_remove_are_recorded(h, on):
    h.add()
    cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--allow", "network", "--yes"]), Script())
    cli.cmd_remove(cli.build_parser().parse_args(["remove", "app", "--yes"]), Script())
    messages = [line.split("  ", 1)[1] for line in history.log()]
    assert messages[:2] == ["remove app", "permissions app"] and messages[2].startswith("add app")
    assert len(history.log("app")) == 3


@needs_git
def test_outside_edit_is_detected(h, on):
    h.add()
    assert history.modified("app") is False
    path = store.manifest_path("app")
    path.write_text(path.read_text().replace("network = false", "network = true"))
    assert history.modified("app") is True


@needs_git
def test_new_validators_of_a_url_app_are_not_an_outside_edit(h, on):
    server = UrlServer()
    install_url(h, server)
    server.etag = '"e2"'  # same content, new validators: `update` rewrites the manifest
    code, c = update(h, None, **server.kw)
    assert code == 0 and "up to date" in c.text
    assert history.modified("app") is False
    assert history.log("app")[0].endswith("validators app")


@needs_git
def test_no_repository_inside_another_one(h, on):
    parent = store.config_dir().parent
    (parent / ".git").mkdir()
    h.add()
    assert not (store.config_dir() / ".git").exists() and history.modified("app") is None


@needs_git
def test_hostile_repo_config_stays_inside_the_jail(h, on, tmp_path):
    h.add()
    marker = tmp_path / "pwned"
    (store.config_dir() / ".git" / "config").write_text(
        f"[core]\n\tfsmonitor = touch {marker}\n[filter \"x\"]\n\tclean = touch {marker}\n")
    (store.config_dir() / ".gitattributes").write_text("* filter=x\n")
    history.record("again", "app")
    history.modified("app")
    assert not marker.exists()


def test_disabled_or_missing_git_is_silent(h):
    h.add()  # history disabled by the autouse fixture
    assert history.log() == [] and history.modified("app") is None
    assert not (store.config_dir() / ".git").exists()


def test_history_command_without_history(h):
    c = Script()
    cli.cmd_history(cli.build_parser().parse_args(["history"]), c)
    assert "No recorded history" in c.text


@needs_git
def test_gitignore_is_written_once_not_on_every_record(h, on):
    h.add()
    ignore = store.config_dir() / ".gitignore"
    assert ignore.read_text() == "*.tmp\n.*.tmp\n"
    os.utime(ignore, ns=(10**9, 10**9))  # an old mtime: a rewrite would change it
    history.record("second", "app")
    history.record("third", "app")
    assert ignore.stat().st_mtime_ns == 10**9 and ignore.read_text() == "*.tmp\n.*.tmp\n"


@needs_git
def test_a_change_of_one_app_does_not_record_an_outside_edit_of_another(h, on):
    h.add()
    other = store.manifest_path("other")
    other.write_text(store.manifest_path("app").read_text().replace('"app"', '"other"'))
    history.record("add other", "other")
    assert history.modified("other") is False
    other.write_text(other.read_text().replace("network = false", "network = true"))
    cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--allow", "network", "--yes"]), Script())
    assert history.modified("app") is False
    assert history.modified("other") is True  # still told by `run`


@needs_git
def test_what_another_command_staged_stays_out_of_the_commit(h, on):
    """Two commands at once, or one cut short between staging and committing."""
    h.add()
    other = store.manifest_path("other")
    other.write_text(store.manifest_path("app").read_text().replace('"app"', '"other"'))
    history.record("add other", "other")
    other.write_text(other.read_text().replace("network = false", "network = true"))
    history._git(["add", "-A"], store.config_dir())
    cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--allow", "network", "--yes"]), Script())
    assert history.modified("app") is False and history.log("app")[0].endswith("permissions app")
    assert history.modified("other") is True and history.log("other")[0].endswith("add other")
    cli.cmd_remove(cli.build_parser().parse_args(["remove", "app", "--yes"]), Script())
    assert history.log("app")[0].endswith("remove app") and history.modified("other") is True


@needs_git
def test_an_ignore_file_that_is_not_text_is_replaced(h, on):
    h.add()
    ignore = store.config_dir() / ".gitignore"
    ignore.write_bytes(b"\xff\xfe")
    history.record("again", "app")
    assert ignore.read_text() == history.IGNORE_TEXT
