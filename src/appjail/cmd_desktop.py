# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""`appjail desktop`: the menu entry of an app, and the hooks `add`, `update` and `remove` call."""

import shutil

from . import desktop, manifest, store
from .console import ARROW, INDENTED_LABEL, Abort


def _check(name):
    manifest.check_name(name)
    if not store.manifest_path(name).is_file():
        raise Abort(f"unknown app '{name}'")
    if not store.root_path(name).is_dir():
        raise Abort(f"'{name}' has no extracted tree; run it once (`appjail run {name}`) and retry")


def file_type_state(name, fields=None):
    """(offered, ignored, registered, rw, has_entry): the types the app declares that pass the filter and that do not, and
    what its installed entry registers. `fields`: the app's .desktop fields, if the caller has them already."""
    fields = desktop.read_app_desktop(store.root_path(name)) if fields is None else fields
    offered, ignored = desktop.split_mimes(fields.get("MimeType"))
    state = desktop.installed_state(name)
    return offered, ignored, (state[0] if state else []), bool(state and state[1]), state is not None


def scheme_state(name, fields=None):
    """(registrable, missing, registered): the granted schemes the app's own entry declares, the granted ones it does not,
    and the schemes the installed entry registers. `fields`: the app's .desktop fields, if the caller has them."""
    fields = desktop.read_app_desktop(store.root_path(name)) if fields is None else fields
    granted = manifest.load(store.manifest_path(name)).permissions.schemes
    declared = desktop.declared_schemes(fields.get("MimeType"))
    state = desktop.installed_state(name)
    registered = [m[len(desktop.SCHEME_PREFIX):] for m in (state[0] if state else []) if m.startswith(desktop.SCHEME_PREFIX)]
    return [s for s in granted if s in declared], [s for s in granted if s not in declared], registered


def show_file_types(name, console):
    _check(name)
    offered, ignored, registered, rw, has_entry = file_type_state(name)
    if not has_entry:
        console.out(f"{name} has no menu entry.")
    else:
        console.kv("Icon", desktop.icon_status(name, store.root_path(name)))
        mode = "read-write" if rw else "read-only"
        files = [m for m in registered if not m.startswith(desktop.SCHEME_PREFIX)]
        console.kv("Registered", f"{', '.join(files)} ({mode})" if files else "none (launcher only)", max_len=None)
    console.kv("Offered", ", ".join(m + (" *" if m in registered else "") for m in offered) or "none", max_len=None)  # 32 at most
    if registered and offered:
        console.kv("", "(* = registered)")
    registrable, missing, linked = scheme_state(name)
    ignored = [i for i in ignored if i not in {desktop.SCHEME_PREFIX + s for s in registrable}]
    console.kv("Not offered", desktop.some(ignored) or "none")
    if registrable or missing or linked:
        console.kv("Links", ", ".join(s + (" *" if s in linked else "") for s in registrable) or "none")
        if missing:
            console.kv("", f"granted but not declared by the app: {', '.join(missing)}")
        stale = [s for s in linked if s not in registrable]
        if stale:
            console.kv("", f"still registered, but not offered any more: {', '.join(stale)} (`appjail desktop {name}` refreshes the entry)")


def _select(console, declared, args, current, yes):
    """The MIME types to register: --mime-all, --mime TYPE, the current selection on a refresh, else ask."""
    if args.mime_all:
        return list(declared)
    if args.mime:
        unknown = [m for m in args.mime if m not in declared]
        if unknown:
            raise Abort(f"not offered by the app (or refused by appjail): {', '.join(unknown)}")
        return list(dict.fromkeys(args.mime))
    if current is not None:
        return [m for m in current if m in declared]
    if not declared or yes:
        return []
    mode = "read-write; an app that saves by renaming a new file will fail" if args.rw else "read-only"
    console.out(f"The app offers these file types (opening one of them hands that single file to the app, {mode}):")
    for i, m in enumerate(declared, 1):
        console.out(f"  {i}. {m}")
    answer = console.ask("Register: numbers separated by commas, 'all', or empty for none: ")
    if not answer:
        return []
    if answer == "all":
        return list(declared)
    picks = [p.strip() for p in answer.split(",")]
    if not all(p.isdigit() and 1 <= int(p) <= len(declared) for p in picks):
        raise Abort("invalid selection")
    return [declared[int(p) - 1] for p in dict.fromkeys(picks)]


def install_entry(name, console, args, yes=False):
    """Show what the entry will say, ask unless `yes`, then write it. `args` carries mime, mime_all and rw."""
    _check(name)
    if not manifest.load(store.manifest_path(name)).permissions.windowed:
        raise Abort(f"{name} has display = none: it has no window, so a menu entry would start it invisibly")
    root = store.root_path(name)
    fields = desktop.read_app_desktop(root)
    declared, ignored, current, was_rw, has_entry = file_type_state(name, fields)
    mimes = _select(console, declared, args, current if has_entry else None, yes)
    rw = bool(args.rw) or bool(was_rw and not args.mime and not args.mime_all)
    schemes, missing, _ = scheme_state(name, fields)
    ignored = [i for i in ignored if i not in {desktop.SCHEME_PREFIX + s for s in schemes}]
    shown = desktop.display_fields(fields, name)
    console.kv("Menu entry", f"{shown['Name']} (appjail) {ARROW} {' '.join(desktop.launcher_argv())} {'open' if mimes or schemes else 'run'} {name}")
    console.kv("File types", ", ".join(mimes) + (" (read-write)" if rw else " (read-only)") if mimes else "none (launcher only)", max_len=None)
    if schemes:
        console.kv("Links", ", ".join(schemes))
    if missing:
        console.note(f"granted but not declared by the app, so not registered: {', '.join(missing)}")
    if ignored:
        console.kv("Not offered", desktop.some(ignored))
    if rw and mimes:
        console.warn("read-write: the app may change the opened file, but an app that saves by writing a new file and renaming it will fail")
    if not yes and not console.confirm("Write the menu entry?", default=True):
        raise Abort("canceled")
    try:
        path, size, note = desktop.install(name, root, mimes, rw, schemes=schemes)
    except desktop.DesktopError as e:
        raise Abort(str(e)) from e
    console.kv("Entry", path)
    console.kv("Icon", f"{size} PNG" if size else "none")
    if note:
        console.note(note)
    if size and not shutil.which(desktop.ICON_CACHE_TOOL):
        console.note("gtk-update-icon-cache (package libgtk-3-bin, or gtk-update-icon-cache on Fedora) is not installed; the icon may appear only after the next login")
    if (mimes or schemes) and not shutil.which(desktop.DESKTOP_DB_TOOL):
        console.note("update-desktop-database (package desktop-file-utils) is not installed; the file types may appear after the next login")


def cmd_desktop(args, console):
    if args.prune and args.show:
        raise Abort("--show cannot be combined with --prune")
    if args.prune:
        removed = kept = 0
        for app, path in desktop.dangling():
            try:
                with store.app_lock(app):  # `add` installs under it: an app that came back meanwhile keeps its new entry
                    if not desktop.app_is_gone(app) or not desktop.remove(app):
                        continue
            except store.StoreBusy as e:
                console.note(f"{path} stays: {e}")
                kept += 1
                continue
            removed += 1
            console.out(f"Removed the entry of the missing app '{app}': {path}")
        if not removed:
            console.out("No menu entries removed." if kept else "No dangling menu entries.")
        return
    name = args.app
    if not name:
        raise Abort("name an app, or use --prune")
    if args.show:
        if args.remove or args.mime or args.mime_all or args.rw:
            raise Abort("--show cannot be combined with --remove, --mime, --mime-all or --rw")
        show_file_types(name, console)
        return
    if args.remove:
        manifest.check_name(name)
        console.out(f"Removed the menu entry of {name}." if desktop.remove(name) else f"{name} has no menu entry.")
        return
    install_entry(name, console, args, yes=args.yes)


def refresh_after_update(name, console):
    """`update` replaced the tree: regenerate an existing entry, keeping the chosen types the app still offers."""
    try:
        state = desktop.installed_state(name)
        if state is None:
            return
        mimes, rw = state
        declared = file_type_state(name)[0]
        kept = [m for m in mimes if m in declared]
        _, _, note = desktop.install(name, store.root_path(name), kept, rw, schemes=scheme_state(name)[0])
    except (desktop.DesktopError, OSError) as e:  # the app itself is updated: say it, and go on
        console.kv("  menu entry", f"not refreshed: {e}", INDENTED_LABEL)
        return
    if note:
        console.kv("  menu entry", note, INDENTED_LABEL)
    if dropped := [m for m in mimes if m not in declared]:
        console.kv("  menu entry", f"no longer offered by the app: {', '.join(dropped)}", INDENTED_LABEL)
    if new := [m for m in declared if m not in mimes]:
        console.kv("  menu entry", f"new file types offered: {', '.join(new)} (`appjail desktop {name} --mime TYPE` to register)", INDENTED_LABEL)


def forget(name, console):
    """`remove` deletes the app: its entry and icons go with it."""
    if desktop.remove(name):
        console.out("Removed the menu entry.")
        if desktop.mimeapps_mentions(name):
            console.note(f"your mimeapps.list still names appjail-{name}.desktop; desktops ignore a missing entry, "
                         "you can delete the line")


def refresh_schemes(name, console):
    """`perms` changed the schemes: bring an existing entry in line, when the tree is there to read the app's own file from."""
    if desktop.installed_state(name) is None:
        return
    if not store.root_path(name).is_dir():
        console.note(f"the menu entry of {name} is not updated: run `appjail run {name}` once, then `appjail desktop {name}`")
        return
    refresh_after_update(name, console)
