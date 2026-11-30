# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""src/appjail/gui/drawn.zip: the window's own images drawn ahead of time, at every scale in drawn.SCALES.

The list is not written by hand: the real window is built at each scale, in both palettes, with a stand-in of every
colour, the update dot and the file chooser, and every image it asks drawn.image for is drawn and stored. Run it in
the guest, with an X server (Xvfb is started when DISPLAY is unset):

    python3 tests/drawn_images.py --write    rewrite the archive
    python3 tests/drawn_images.py            only report what would change (exit 1 when the archive is not current)

tests/test_gui_drawn.py checks the archive is current."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from appjail import pngclean
from appjail.gui import drawn, icons

FIXED = (1980, 1, 1, 0, 0, 0)  # zip entries carry a date: a fixed one keeps the archive the same from run to run


def asked_at(scale):
    """Every (name, args) the window asks for at `scale`: start, the other palette, stand-ins, the dot, the chooser."""
    import tkinter as tk

    from appjail.gui import app, dialogs, files, theme
    real_scale, real_wait = theme.scale_of, dialogs._wait
    theme.scale_of = lambda _widget: scale
    dialogs._wait = lambda top, _focus=None: top.destroy()
    drawn.asked = []
    root = tk.Tk()
    try:
        window = app.App(root, dark=False, state_path=Path(os.environ["APPJAIL_DATA_DIR"]) / "gui.json")
        window.theme.apply(True)
        hues = {}
        for i in range(1000):  # a name for each stand-in colour
            hues.setdefault(icons.stand_in_hue(f"app{i}"), f"app{i}")
            if len(hues) == len(icons.STAND_IN_HUES):
                break
        for name in hues.values():
            for side in (app.LIST_ICON, app.CARD_ICON):
                window._plain_icon(name, side)
            window._with_dot(name, window._plain_icon(name, app.LIST_ICON))
        files.Chooser(root, "drawn", start=Path(os.environ["APPJAIL_DATA_DIR"]).parent)
        return list(dict.fromkeys(drawn.asked))
    finally:
        drawn.asked = None
        theme.scale_of, dialogs._wait = real_scale, real_wait
        root.destroy()


def smaller(png):
    """The same PNG with its image data compressed harder: drawn once, read at every start."""
    pos, out = 8, [png[:8]]
    while pos < len(png):
        n = int.from_bytes(png[pos:pos + 4], "big")
        kind, body = png[pos + 4:pos + 8], png[pos + 8:pos + 8 + n]
        if kind == b"IDAT":
            body = zlib.compress(zlib.decompress(body), 9)
        out.append(pngclean._chunk(kind, body))
        pos += 12 + n
    return b"".join(out)


def wanted():
    """{key: (name, args)} of every image the window asks for, at every scale."""
    out = {}
    for scale in drawn.SCALES:
        for name, args in asked_at(scale):
            out.setdefault(drawn.key(name, args), (name, args))
    return dict(sorted(out.items()))


def render():
    """{key: png} for every scale: what the archive should hold."""
    return {k: smaller(getattr(icons, name)(*args)) for k, (name, args) in wanted().items()}


def stored():
    """(stamp, {key: png}) of the archive as it is, or (None, {})."""
    try:
        with zipfile.ZipFile(drawn.ARCHIVE) as z:
            return z.read(drawn.STAMP).decode(), {n: z.read(n) for n in z.namelist() if n != drawn.STAMP}
    except (OSError, KeyError, zipfile.BadZipFile):
        return None, {}


def same_pixels(a, b):
    return icons.decode_png(a) == icons.decode_png(b)


def differences(images):
    """What keeps the archive from being current, one line each (empty when it is)."""
    stamp, have = stored()
    out = [] if stamp == drawn.stamp() else ["the archive was written for another icons.py"]
    out += [f"missing: {k}" for k in images if k not in have]
    out += [f"not asked for any more: {k}" for k in have if k not in images]
    out += [f"different pixels: {k}" for k in images if k in have and not same_pixels(images[k], have[k])]
    return out


def write(images):
    tmp = drawn.ARCHIVE.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo(drawn.STAMP, FIXED), drawn.stamp())
        for k, png in images.items():
            z.writestr(zipfile.ZipInfo(k, FIXED), png)
    tmp.replace(drawn.ARCHIVE)


def with_display(work):
    """work() with an X server: the one in DISPLAY, else an Xvfb started for it."""
    if os.environ.get("DISPLAY"):
        return work()
    num = f":{600 + os.getpid() % 300}"
    proc = subprocess.Popen(["Xvfb", num, "-screen", "0", "1366x768x24", "-nolisten", "tcp"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        os.environ["DISPLAY"] = num
        return work()
    finally:
        proc.terminate()
        proc.wait()


def main(argv):
    home = Path(tempfile.mkdtemp(prefix="appjail-drawn-"))  # an empty appjail of its own: no app, no saved state
    os.environ.update(HOME=str(home), APPJAIL_DATA_DIR=str(home / "data"), APPJAIL_CONFIG_DIR=str(home / "config"))
    try:
        images = with_display(render)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    if "--write" in argv:
        write(images)
        print(f"{drawn.ARCHIVE.name}: {len(images)} images, {drawn.ARCHIVE.stat().st_size} bytes")
        return 0
    problems = differences(images)
    print("\n".join(problems) or "current")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
