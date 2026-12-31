# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The layout helpers of Console and the permission formatters."""

import os

import pytest

from appjail import console as console_mod
from appjail import manifest
from appjail.permargs import permission_changes, permission_lines


@pytest.fixture
def con(capsys):
    return console_mod.Console(), capsys


def test_kv_pads_the_label(con):
    c, cap = con
    c.kv("Size", "1 KiB")
    assert cap.readouterr().out == "Size        1 KiB\n"


def test_sizes_are_in_binary_units():
    assert [console_mod.human_size(n) for n in (512, 2048, 3 * 1024 ** 3)] == ["512 B", "2.0 KiB", "3.0 GiB"]


def test_table_aligns_cleans_and_drops_empty_columns(con):
    c, cap = con
    c.table(("NAME", "TIER", "CHANNEL"), [("a", "3", ""), ("long-name\x1b[2J", "4", "")])
    assert cap.readouterr().out.splitlines() == ["NAME       TIER", "a          3", "long-name  4"]


def test_table_cuts_long_cells(con):
    c, cap = con
    c.table(("X",), [("y" * 100,)], max_width=10)
    assert cap.readouterr().out.splitlines()[1] == "y" * 9 + "…"


def test_warn_is_prefixed_and_cleaned(con):
    c, cap = con
    c.warn("a\x1b[2Jb")
    assert cap.readouterr().out == "! warning: ab\n"


def test_error_goes_to_stderr_and_canceled_is_not_an_error(con):
    c, cap = con
    c.error("unknown app 'x'")
    c.error("canceled")
    out = cap.readouterr()
    assert out.out == "" and out.err == "error: unknown app 'x'\ncanceled\n"


def test_color_only_on_a_terminal_without_no_color(monkeypatch):
    class Tty:
        def isatty(self):
            return True

    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
    assert console_mod.color_enabled(Tty())
    monkeypatch.setenv("NO_COLOR", "1")
    assert not console_mod.color_enabled(Tty())
    monkeypatch.delenv("NO_COLOR")
    monkeypatch.setenv("TERM", "dumb")
    assert not console_mod.color_enabled(Tty())


def test_permission_lines_and_changes():
    old = manifest.Permissions(audio=True, dirs=("~/Music",))
    new = manifest.Permissions(audio=True, network=True, dirs=("~/Docs",), display="xwayland")
    assert permission_lines(old) == [("grants", "audio"), ("display", "wayland"), ("audio-mode", "pipewire"), ("dirs", "~/Music")]
    arrow = console_mod.ARROW
    assert permission_changes(old, new) == [("network", f"no {arrow} yes"), ("display", f"wayland {arrow} xwayland"),
                                             ("dirs", "+ ~/Docs"), ("dirs", "- ~/Music")]


def test_json_is_one_ascii_line(con):
    c, cap = con
    c.json({"a": "x\x1b[2Jé", "b": [1, None]})
    out = cap.readouterr().out
    assert out.count("\n") == 1 and out.isascii() and "\x1b" not in out
    import json
    assert json.loads(out) == {"a": "x\x1b[2Jé", "b": [1, None]}


def test_long_json_is_never_cut(con):
    c, cap = con
    data = [{"name": f"app{i}", "description": "d" * 100} for i in range(100)]
    c.json(data)
    out = cap.readouterr().out
    assert len(out) > 10000
    import json
    assert json.loads(out) == data


def test_gui_console_keeps_long_json_whole():
    import json
    import queue

    from appjail.gui.console import GuiConsole
    c = GuiConsole(queue.Queue())
    data = {"x": "y" * 5000}
    c.json(data)
    assert json.loads(c.lines[-1]) == data


def test_note_and_item(con):
    c, cap = con
    c.note("x")
    c.item("y")
    assert cap.readouterr().out.splitlines() == ["note: x", f"  {console_mod.BULLET} y"]


class FakeTty:
    def isatty(self):
        return True


def test_wrapped_only_on_a_terminal_and_never_inside_a_word(monkeypatch, capsys):
    monkeypatch.setattr(console_mod.shutil, "get_terminal_size", lambda *_, **__: os.terminal_size((40, 24)))
    text = "word " * 30 + "https://example.org/" + "x" * 80
    assert console_mod.wrapped(text, hang=4, stream=object.__new__(type("P", (), {"isatty": lambda s: False}))) == [text]
    lines = console_mod.wrapped(text, hang=4, stream=FakeTty())
    assert len(lines) > 3 and all(line.startswith("    ") for line in lines[1:])
    assert all(len(line) <= 59 for line in lines if "xxxx" not in line)  # the 60-column floor
    assert any("https://example.org/" + "x" * 80 in line for line in lines)  # a long word stays whole
    assert " ".join(l.strip() for l in lines).split() == text.split()


def test_wrapped_keeps_the_indent_of_a_line_whose_first_word_is_too_long(monkeypatch):
    monkeypatch.setattr(console_mod.shutil, "get_terminal_size", lambda *_, **__: os.terminal_size((80, 24)))
    value = console_mod.ARROW_NB + "9" * 64
    assert console_mod.wrapped(" " * 14 + value, hang=14, stream=FakeTty()) == [" " * 14 + value]
    assert console_mod.wrapped("  sha256      " + "a" * 64, hang=14, stream=FakeTty()) == ["  sha256      " + "a" * 64]


def test_table_without_rows_prints_nothing(con):
    c, cap = con
    c.table(["Name", "Size"], [])
    assert cap.readouterr().out == "\n"


def test_prompts_are_cleaned_of_untrusted_text(monkeypatch):
    """A name from the network reaches confirm() and choose(): it must not carry escape sequences into the prompt."""
    from appjail.console import Console
    seen = []
    monkeypatch.setattr("builtins.input", lambda prompt="": seen.append(prompt) or "y")
    c = Console()
    assert c.confirm("Copy evil\x1b]52;c;QQ==\x07\x1b[2J.AppImage?") is True
    assert c.ask("name\x1b[31m: ") == "y"
    assert all("\x1b" not in p and "\x07" not in p for p in seen)


def test_stack_prints_a_heading_and_a_bullet_per_filled_cell(con):
    c, cap = con
    b = console_mod.BULLET
    c.stack(("NAME", "VERSION", "UPDATE"), [("a", "v1", ""), ("b\x1b[2J", "v2", "v3")], extra={"a": ["grants: net"]})
    assert cap.readouterr().out.splitlines() == ["a", f"  {b} version: v1", f"  {b} grants: net", "",
                                                 "b", f"  {b} version: v2", f"  {b} update: v3"]
