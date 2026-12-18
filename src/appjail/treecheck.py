# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The check by metadata: lets `run` skip hashing the stored AppImage and the extracted tree.

A full check (the AppImage against its pin, the tree against its digest) starts with a snapshot of their metadata and,
when it passes, records it with the pin and the time. Before a start, `unchanged` compares the metadata with the record;
any difference, any doubt or a full check older than FULL_CHECK_INTERVAL sends the caller to the full check
(docs/decisions/isolation/tree-check.md).

The snapshot is taken before the hashes, so a change made while they run shows up as a newer ctime, and only once the
clock has passed the newest ctime by GUARD_NS: the kernel stamps ctimes from a clock that moves in ticks of 1 to 10 ms,
and a change in the same tick as the snapshot would otherwise keep every field the same (Git calls this a racy entry).
"""

import json
import os
import time

from . import appimage, store

FULL_CHECK_INTERVAL = 30 * 86400
GUARD_NS = 50_000_000
MAX_WAIT_NS = 1_000_000_000  # a wait longer than this means a clock set back, not a recent change: no snapshot
VERSION = 1


def _image_key(name):
    return appimage.stat_key(os.lstat(store.appimage_path(name)))


def image_key(name):
    """The AppImage's metadata as a snapshot records it, or None when it cannot be read. Taken before a hash, it tells
    whether a snapshot taken after the hash still describes the image that was hashed."""
    try:
        return _image_key(name)
    except OSError:
        return None


def snapshot(name, clock=time.time_ns, sleep=time.sleep):
    """The metadata of the AppImage and the tree, taken once no ctime is within GUARD_NS of the clock; None when there
    is no tree to snapshot or it keeps changing."""
    for _ in range(3):
        start = clock()  # before the walk: an entry changed during it has a ctime past start - GUARD_NS
        try:
            image = _image_key(name)
            tree, newest = appimage.tree_metadata_digest(store.root_path(name))
        except OSError:
            return None
        wait = max(newest, image[3]) + GUARD_NS - start
        if wait <= 0:
            return {"image": image, "tree": tree}
        if wait > MAX_WAIT_NS:  # a ctime in the future (the clock was set back): no record, the next start checks fully
            return None
        sleep(min(wait, MAX_WAIT_NS) / 1e9)
    return None


def write(name, pin, snap, now=None):
    """Record `snap`, taken before a full check under `pin` that passed. Without a snapshot the record is removed, so
    the next start makes a full check. Call it under the app's lock."""
    path = store.check_record(name)
    if snap is None:
        path.unlink(missing_ok=True)
        return
    data = {"version": VERSION, "sha256": pin, **snap, "full_at": int(time.time() if now is None else now)}
    store.atomic_write(path, json.dumps(data, sort_keys=True) + "\n")


def unchanged(name, pin, now=None):
    """Whether the stored AppImage and tree are, by their metadata, those the last full check verified under `pin`,
    and that check is recent. No record, an unreadable one, another pin or a clock set back all answer False."""
    now = time.time() if now is None else now
    try:
        data = json.loads(store.check_record(name).read_text())
        if not isinstance(data, dict) or data.get("version") != VERSION or data.get("sha256") != pin:
            return False
        full_at = data.get("full_at")
        if type(full_at) is not int or not 0 <= now - full_at < FULL_CHECK_INTERVAL:
            return False
        if store.root_marker(name).read_text().strip() != pin:
            return False
        return (data.get("image") == _image_key(name)
                and data.get("tree") == appimage.tree_metadata_digest(store.root_path(name))[0])
    except (OSError, ValueError):  # ValueError: not JSON, or not UTF-8
        return False
