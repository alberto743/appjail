# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The window's images drawn ahead of time (gui/drawn.zip): used when current, ignored when not, and kept current."""

import ast
import zipfile

import pytest

from appjail.gui import drawn, icons

from . import drawn_images


@pytest.fixture
def archive(tmp_path, monkeypatch):
    """An archive of our own in place of the shipped one; returns a function that writes it."""
    path = tmp_path / "drawn.zip"
    monkeypatch.setattr(drawn, "ARCHIVE", path)
    monkeypatch.setattr(drawn, "_archive", None)

    def write(entries, stamp=None):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(drawn.STAMP, drawn.stamp() if stamp is None else stamp)
            for k, png in entries.items():
                z.writestr(k, png)
        monkeypatch.setattr(drawn, "_archive", None)
    return write


def test_a_stored_image_is_used_and_anything_else_is_drawn(archive):
    stored = icons.logo(48)
    archive({drawn.key("logo", (32,)): stored})
    assert drawn.image("logo", 32) == stored  # the stored copy, not a drawing at 32
    assert drawn.image("logo", 40) == icons.logo(40)


def test_an_archive_written_for_other_drawing_code_is_ignored(archive):
    archive({drawn.key("logo", (32,)): icons.logo(48)}, stamp="0" * 64)
    assert drawn.image("logo", 32) == icons.logo(32)


@pytest.mark.parametrize("content", [None, b"", b"PK\3\4 not a zip"])
def test_a_missing_or_broken_archive_means_drawing(archive, content):
    if content is not None:
        drawn.ARCHIVE.write_bytes(content)
    assert drawn.image("update_dot", 12) == icons.update_dot(12)


def test_a_member_that_expands_past_the_limit_is_not_read_into_memory(archive, monkeypatch):
    k = drawn.key("logo", (32,))
    archive({})
    with zipfile.ZipFile(drawn.ARCHIVE, "a") as z:
        z.writestr(k, b"\0" * 65536, compress_type=zipfile.ZIP_DEFLATED)  # a few hundred bytes in the archive
    monkeypatch.setattr(drawn, "_archive", None)
    monkeypatch.setattr(drawn, "MAX_MEMBER", 1024)
    monkeypatch.setattr(drawn._read, "__defaults__", (1024,))
    asked, read = [], zipfile.ZipExtFile.read
    monkeypatch.setattr(zipfile.ZipExtFile, "read", lambda self, n=-1: asked.append(n) or read(self, n))
    assert drawn._stored(k) is None  # refused
    assert asked and all(n is not None and 0 <= n <= 1024 + 1 for n in asked)  # never decompressed whole
    assert drawn.image("logo", 32) == icons.logo(32)  # drawn instead


def test_only_the_window_drawings_can_be_asked_for(archive):
    archive({})
    with pytest.raises(ValueError):
        drawn.image("decode_png", b"")


def test_the_shipped_archive_holds_what_the_window_asks_for_and_nothing_else(display, h):
    """Run `python3 tests/drawn_images.py --write` in the guest when this fails."""
    pytest.importorskip("tkinter")
    stamp, have = drawn_images.stored()
    assert stamp == drawn.stamp(), "icons.py changed since drawn.zip was written"
    assert sorted(have) == sorted(drawn_images.wanted())


def test_at_a_usual_scale_the_window_starts_without_drawing(display, h, monkeypatch):
    pytest.importorskip("tkinter")
    for name in drawn.DRAWINGS:
        monkeypatch.setattr(icons, name, lambda *a, _name=name: pytest.fail(f"drew {_name}{a}"))
    for scale in (1.0, 2.0):
        drawn_images.asked_at(scale)


def test_the_stored_images_are_the_drawings():
    """What is stored is what icons.py draws (compressed harder): a sample from each kind of drawing."""
    _, have = drawn_images.stored()
    firsts = {}
    for k in have:
        firsts.setdefault(k.split("(")[0], k)
    assert set(firsts) == set(drawn.DRAWINGS)
    for name, k in firsts.items():
        args = ast.literal_eval(k[len(name):])
        assert drawn_images.same_pixels(have[k], getattr(icons, name)(*args)), k
