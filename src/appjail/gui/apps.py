# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The installed apps as data for the Apps page (read from the manifests, like `appjail list`). No tkinter."""

import os
import struct
import zlib

from .. import catalog, desktop, index, manifest, portal, store, textsafe, updater
from ..cmd_apps import list_details, list_row
from ..cmd_desktop import file_type_state
from ..cmd_portals import names_for
from ..errors import RunError
from ..permargs import PERMISSION_FLAGS
from . import icons


def permission_state(p, env=()):
    """A Permissions (and the manifest's [env] pairs) as the dict argv.perms_argv compares."""
    state = {k: getattr(p, k) for k in PERMISSION_FLAGS}
    state.update(audio_mode=p.audio_mode, display=p.display, display_size=p.display_size,
                 **{k: getattr(p, k) for k in manifest.LIMIT_KEYS}, dirs=tuple(p.dirs), dbus_filter=tuple(p.dbus_filter), dbus_own=tuple(p.dbus_own),
                 portal_interfaces=tuple(p.portal_interfaces), schemes=tuple(p.schemes), env=tuple(f"{k}={v}" for k, v in env))
    return state


def load_permissions(name):
    m = manifest.load(store.manifest_path(name), lenient=True)
    return permission_state(m.permissions, m.env)


def card(name):
    """What the detail pane shows for an app, as cleaned text: {"name", "subtitle", "grants" (the flags granted),
    "badges" [(kind, text)], "lines" (what `list --long` prints besides the flags), "error"}."""
    try:
        m = manifest.load(store.manifest_path(name), lenient=True)
    except (manifest.ManifestError, OSError) as e:
        return {"name": name, "subtitle": "", "grants": [], "badges": [], "lines": [],
                "error": textsafe.clean(f"unreadable manifest ({e})", 300)}
    p = m.permissions
    seen = list_row(name, m)[5]
    badges = [("plain", f"tier {m.evidence_tier}")]
    if m.channel != "stable":
        badges.append(("plain", f"channel {m.channel}"))
    if seen:
        badges.append(("warn", f"update seen: {seen}"))
    lines = [line for line in list_details(m) if not line.startswith("grants:")]
    offered, _ignored, registered, _rw, has_entry = file_types(name)
    badges.append(("plain", "menu entry" if has_entry else "no menu entry"))
    if has_entry:
        lines.append(f"file types: {len(registered)} registered of {len(offered)} offered")
    return {"name": textsafe.clean(name, 120), "subtitle": textsafe.clean(f"{m.version}  ·  {m.source}", 300),
            "grants": [k for k in PERMISSION_FLAGS if getattr(p, k)],
            "badges": [(kind, textsafe.clean(text, 120)) for kind, text in badges],
            "lines": [textsafe.clean(line, 1000) for line in lines], "error": ""}


def icon_key(name):
    """(path, size, mtime) of the app's icon, or None: it changes when the icon does. appjail's private copy (made at
    `add` and `update`, with or without a menu entry), else the largest one the menu entry installed."""
    try:
        own = desktop.private_icon(name)
        files = [(own.stat(), own)] if own.is_file() else [(f.stat(), f) for f in desktop.icon_files(name)]
    except OSError:
        return None
    if not files:
        return None
    st, path = max(files, key=lambda pair: pair[0].st_size)
    return str(path), st.st_size, st.st_mtime_ns


def icon_pngs(key, sides, margins=None):
    """{side: png} of the icon `icon_key` found, re-checked, decoded and scaled in Python; None when it is not usable."""
    try:
        with open(key[0], "rb") as f:
            data = f.read(desktop.MAX_PNG_BYTES + 1)
    except OSError:
        return None
    if len(data) > desktop.MAX_PNG_BYTES:
        return None
    try:
        return icons.app_icon(data, sides, margins)
    except (ValueError, IndexError, struct.error, zlib.error):  # a file pngclean let through but the decoder cannot read
        return None


def file_types(name):
    """(offered, ignored, registered, rw, has_entry) of an app's menu entry, cleaned; ([], [], [], False, False) when unreadable."""
    try:
        offered, ignored, registered, rw, has_entry = file_type_state(name)
    except (OSError, ValueError):
        return [], [], [], False, False
    def clean(items):
        return [textsafe.clean(m, 255) for m in items]  # a well-formed type is at most 255: shown and submitted whole

    return clean(offered), clean(ignored), clean(registered), rw, has_entry


def rows():
    """(name, version, source, tier, summary, note) per installed app; an unreadable manifest gives a note instead."""
    result = []
    for name in updater.installed():
        try:
            m = manifest.load(store.manifest_path(name), lenient=True)
        except (manifest.ManifestError, OSError) as e:
            result.append((name, "", "", "", "", textsafe.clean(f"unreadable manifest ({e})", 120)))
            continue
        p = m.permissions
        summary = ", ".join([k for k in PERMISSION_FLAGS if getattr(p, k)] + [f"display={p.display}"]
                            + [f"portal:{i}" for i in p.portal_interfaces])
        pending = updater.load_pending(name)
        note = f"update seen: {pending['tag']}" if pending else ""
        if m.channel != "stable":
            note = (f"channel {m.channel}; " + note).rstrip("; ")
        result.append(tuple(textsafe.clean(str(v), 120) for v in (name, m.version, m.source, m.evidence_tier, summary, note)))
    return result


def updates_seen(names):
    """The apps for which the last `update` saw a newer release it has not installed yet (no network here)."""
    return {name for name in names if updater.load_pending(name)}


def portal_grants(name, host_env=None):
    """What the Portals dialog shows: (header lines, [(document id, line)]). The header has the interfaces granted in
    the manifest and the count of document grants of the permission store (or why either cannot be read: the store does
    not depend on the manifest)."""
    host_env = dict(os.environ if host_env is None else host_env)
    try:
        interfaces = manifest.load(store.manifest_path(name), lenient=True).permissions.portal_interfaces
    except (manifest.ManifestError, OSError) as e:
        header = [textsafe.clean(f"Portal interfaces: unknown, unreadable manifest ({e})", 300)]
    else:
        header = ["Portal interfaces: " + (", ".join(interfaces) if interfaces else "none beyond the defaults")]
    app = portal.app_id(name)
    try:
        granted = portal.granted_documents(app, host_env)
    except RunError as e:
        return header + [textsafe.clean(f"Document grants: unavailable ({e})", 300)], []
    header.append(f"Document grants: {len(granted)}")
    return header, [(doc, textsafe.clean(f"{doc}  [{', '.join(perms)}]  {', '.join(names_for(doc, app, host_env))}", 300))
                    for doc, perms in granted.items()]


def search_hits(words, limit, show_all):
    """(hits, total, catalogs searched) like `appjail search` (no limit: its default); texts cleaned. Raises catalog.IndexProblem."""
    hits, total, searched = index.search(words.split(), limit=10 ** 9 if show_all else limit or index.DEFAULT_LIMIT)
    # the source goes into the Add form: cut at the catalog's own bound, which it never exceeds, not at a display width
    clean = [index.Hit(*(textsafe.clean(v, catalog.SOURCE_MAX if i == 2 else 300)
                         for i, v in enumerate((h.name, h.description, h.source, h.note, h.catalog)))) for h in hits]
    return clean, total, searched
