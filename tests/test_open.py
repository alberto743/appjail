# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""`appjail open`: what the menu entry runs; every file is bound alone, read-only unless asked."""

import os

import pytest

from appjail import cli, cmd_open, desktop, grants, manifest, runner, store

from .helpers import Script


@pytest.fixture
def launched(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    calls = []
    monkeypatch.setattr(runner, "launch", lambda name, args=(), **kw: calls.append((name, [*kw.get("links", ()), *args], kw)) or 0)
    notes = []
    monkeypatch.setattr(cmd_open, "notify", notes.append)
    return calls, notes


def open_(argv, console=None):
    return cli.main(argv, console=console or Script())


def test_files_are_bound_read_only_by_default(h, launched, tmp_path):
    h.add()
    calls, _ = launched
    f = tmp_path / "doc.txt"
    f.write_text("x")
    assert open_(["open", "app", "--", str(f)]) == 0
    (name, args, kw), = calls
    assert (name, args, kw["extra_files"]) == ("app", [], (f"{f}:ro",))


def test_rw_is_explicit(h, launched, tmp_path):
    h.add()
    f = tmp_path / "doc.txt"
    f.write_text("x")
    open_(["open", "app", "--rw", "--", str(f)])
    assert launched[0][0][2]["extra_files"] == (f"{f}:rw",)


def test_a_file_named_like_a_mode_suffix_keeps_the_requested_mode(h, launched, tmp_path):
    h.add()
    f = tmp_path / "evil:rw"
    f.write_text("x")
    open_(["open", "app", "--", str(f)])
    spec = launched[0][0][2]["extra_files"][0]
    assert spec == f"{f}:ro" and grants.split_file_mode(spec) == (str(f), "")


def test_a_dash_leading_name_after_the_separator_is_a_file(h, launched, tmp_path, monkeypatch):
    h.add()
    monkeypatch.chdir(tmp_path)
    (tmp_path / "-x").write_text("x")
    open_(["open", "app", "--", "-x"])
    assert launched[0][0][2]["extra_files"] == (f"{tmp_path}/-x:ro",)


def test_several_files_and_no_files(h, launched, tmp_path):
    h.add()
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("1")
    b.write_text("2")
    open_(["open", "app", "--", str(a), str(b)])
    assert launched[0][0][2]["extra_files"] == (f"{a}:ro", f"{b}:ro")
    open_(["open", "app", "--"])  # a launch from the menu without a file is a plain start
    assert launched[0][1][2]["extra_files"] == ()


@pytest.mark.parametrize("bad", ["file:///nonexistent/file", "file://otherhost/etc/passwd", "https://example.org/x", "/nonexistent/file"])
def test_urls_and_missing_files_are_refused_and_notified(h, launched, bad):
    h.add()
    calls, notes = launched
    assert open_(["open", "app", "--", bad]) == 1
    assert calls == [] and len(notes) == 1


def test_a_file_url_with_a_query_is_refused_also_when_the_file_exists(h, launched, tmp_path):
    h.add()
    (tmp_path / "a").write_text("x")
    calls, notes = launched
    for bad in (f"file://{tmp_path}/a?x=1", f"file://{tmp_path}/a#part"):
        assert open_(["open", "app", "--", bad]) == 1
    assert calls == [] and len(notes) == 2
    assert open_(["open", "app", "--", f"file://{tmp_path}/a"]) == 0  # the file itself is fine


@pytest.mark.parametrize("sent", ["a%FF.txt", os.fsdecode(b"a\xff.txt")])  # escaped, or the raw byte in the argument
def test_a_file_url_keeps_the_bytes_of_the_file_name(h, launched, tmp_path, sent):
    h.add()
    name = os.fsdecode(b"a\xff.txt")  # not UTF-8
    (tmp_path / name).write_text("x")
    (tmp_path / "a\ufffd.txt").write_text("another file")  # what replacing the byte would have opened
    assert open_(["open", "app", "--", f"file://{tmp_path}/{sent}"]) == 0
    assert launched[0][0][2]["extra_files"] == (f"{tmp_path / name}:ro",)


@pytest.mark.parametrize("error", [OSError("disk gone"), manifest.ManifestError("broken manifest"),
                                   store.StoreBusy("'app' is busy: another appjail command holds its lock")])
def test_every_failure_of_a_menu_launch_is_notified(h, launched, monkeypatch, error):
    """A menu entry runs without a terminal: an error that is only printed is never seen."""
    h.add()
    monkeypatch.setattr(runner, "launch", lambda *a, **kw: (_ for _ in ()).throw(error))
    open_(["open", "app", "--"])
    assert launched[1] == [str(error)]


def test_directories_are_refused(h, launched, tmp_path):
    h.add()
    assert open_(["open", "app", "--", str(tmp_path)]) == 1 and launched[0] == []


def test_unknown_app(h, launched):
    assert open_(["open", "ghost"]) == 1
    assert "unknown app" in launched[1][0]


def test_a_removed_app_deletes_its_dangling_entry(h, launched, tmp_path):
    path = desktop.entry_path("gone")
    path.parent.mkdir(parents=True)
    path.write_text("[Desktop Entry]\nName=Gone\nX-Appjail-App=gone\n")
    console = Script()
    assert open_(["open", "gone", "--", "x"], console) == 1
    assert not path.exists() and "was removed" in console.text


def test_the_notice_carries_no_markup(monkeypatch):
    """A file name is shown in the notice; servers with body markup would turn <a href> into a link."""
    sent = []
    monkeypatch.setattr(cmd_open.shutil, "which", lambda tool: "/usr/bin/notify-send")
    monkeypatch.setattr(cmd_open.subprocess, "run", lambda argv, **kw: sent.append(argv))
    cmd_open.notify('not a regular file: <a href="https://example.test">x</a> & <img src="y">\x1b[2J')
    assert sent[0][-1] == 'not a regular file: a href="https://example.test"x/a  img src="y"'


def test_a_file_url_from_the_desktop_names_the_same_file(h, launched, tmp_path):
    h.add()
    f = tmp_path / "a b%.txt"
    f.write_text("x")
    from urllib.parse import quote
    assert open_(["open", "app", "--", "file://" + quote(str(f))]) == 0
    assert launched[0][0][2]["extra_files"] == (f"{f}:ro",)


def test_a_granted_scheme_is_passed_on_as_one_argument_and_files_still_bind(h, launched, tmp_path):
    h.add(extra=("--scheme", "gemini"))
    f = tmp_path / "doc.txt"
    f.write_text("x")
    link = 'GEMINI://example.org/a b?x="q"&y=%20#f'
    assert open_(["open", "app", "--", link, str(f)]) == 0
    (name, args, kw), = launched[0]
    assert (name, args, kw["extra_files"]) == ("app", [link], (f"{f}:ro",))


@pytest.mark.parametrize("bad", ["gopher://x/y", "gemini://x/\x01", "gemini://x/" + "a" * 5000, "https://example.org/"])
def test_other_schemes_and_malformed_links_are_refused(h, launched, bad):
    h.add(extra=("--scheme", "gemini"))
    calls, notes = launched
    assert open_(["open", "app", "--", bad]) == 1 and calls == [] and len(notes) == 1


def test_an_app_without_schemes_refuses_every_link(h, launched):
    h.add()
    assert open_(["open", "app", "--", "gemini://x/"]) == 1 and launched[0] == []
