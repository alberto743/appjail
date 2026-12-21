# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The window's own images, drawn ahead of time: the theme's shapes, the logo, the stand-ins, at the usual scales.

Drawing them in Python at every start costs a few hundred milliseconds. `tests/drawn_images.py --write` draws, once,
every image the window asks for at the scales in SCALES and stores them in drawn.zip, keyed by the drawing and its
arguments. `image()` returns the stored copy when there is one and draws it otherwise (an unusual scale, a palette
changed since). The archive records a digest of icons.py: when the drawing code changes and the archive was not
written again, it is ignored rather than trusted, and tests/test_gui_drawn.py fails until it is.

Only images made here from appjail's own code are stored; an app's icon is never cached."""

import hashlib
import zipfile
from pathlib import Path

from . import icons

ARCHIVE = Path(__file__).with_name("drawn.zip")
SCALES = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)  # the window's scale on common screens (geometry.window_scale)
STAMP = "stamp"
DRAWINGS = ("frame", "check", "radio", "switch", "switch_off", "logo", "stand_in", "update_dot", "folder", "document")

_archive = None  # the open archive once checked, False when it is missing or stale
asked = None  # set to a list by the generator and the tests: every (name, args) asked for is appended


def key(name, args):
    return f"{name}{args!r}"


def stamp():
    """What the archive must record to be used: the digest of the code that draws."""
    return hashlib.sha256(Path(icons.__file__).read_bytes()).hexdigest()


MAX_MEMBER = 4 * 1024 ** 2  # far above the largest drawing (a few kB at scale 3)


def _read(z, name, limit=MAX_MEMBER):
    """A member's bytes, decompressed up to `limit`: a larger one (whatever its header says) raises KeyError, so a few
    compressed bytes cannot expand into gigabytes in memory."""
    with z.open(name) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise KeyError(f"{name} is larger than {limit} bytes")
    return data


def _open():
    try:
        z = zipfile.ZipFile(ARCHIVE)
    except (OSError, zipfile.BadZipFile):
        return False
    try:
        if _read(z, STAMP, 64).decode() == stamp():
            return z
    except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError):
        pass
    z.close()
    return False


def _stored(k):
    global _archive
    if _archive is None:
        _archive = _open()
    if not _archive:
        return None
    try:
        return _read(_archive, k)
    except (OSError, KeyError, zipfile.BadZipFile):
        return None


def image(name, *args):
    """The PNG of icons.<name>(*args): the stored copy, or drawn now. Positional arguments only, so that one drawing
    has one key."""
    if name not in DRAWINGS:
        raise ValueError(f"not a drawing: {name}")
    if asked is not None:
        asked.append((name, args))
    png = _stored(key(name, args))
    return png if png is not None else getattr(icons, name)(*args)
