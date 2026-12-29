# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""`appjail tools`, `history`, `list`, `remove`, `reset` and `perms`."""

import os
import shlex
from dataclasses import replace
from pathlib import Path

from . import (
    desktop,
    grants,
    history,
    jail,
    manifest,
    portal,
    store,
    tools,
    updater,
    valid,
)
from .cmd_desktop import forget, refresh_schemes
from .console import Abort, human_size
from .errors import RunError
from .install import save_manifest
from .permargs import (
    ENV_IN_CLEAR,
    PERMISSION_FLAGS,
    dbus_from_args,
    dirs_from_args,
    env_changes,
    env_from_args,
    env_lines,
    permission_changes,
    permission_lines,
    portals_from_args,
    require_network_isolation,
    resolved_dir,
    schemes_from_args,
    warn_new_grants,
)


def cmd_tools(args, console, download=jail.download):
    names = sorted(tools.TOOLS)
    if args.tools_command == "status":
        console.table(("TOOL", "STATUS", "PURPOSE"), [(n, tools.status(n), tools.TOOLS[n].purpose) for n in names], max_width=70)
        return
    tool = tools.TOOLS[args.tool]
    console.kv("Tool", f"{tool.name} ({tool.purpose})")
    console.kv("URL", tool.url)
    console.kv("Size", f"{human_size(tool.size)} ({tool.size} bytes)")
    console.kv("sha256", f"{tool.sha256} (pinned in appjail's source)")
    if not console.confirm("Download it in a network-only jail and keep it only if it matches?"):
        raise Abort("canceled")
    try:
        tools.install(args.tool, download)
    except tools.ToolError as e:
        raise Abort(str(e)) from e
    console.out(f"Installed {tool.name}.")


def cmd_history(args, console):
    if args.app:
        manifest.check_name(args.app)
    lines = history.log(args.app, args.limit)
    if not lines:
        console.out("No recorded history (git is missing, or the config directory is part of your own repository).")
    for line in lines:
        console.out(line)


def list_row(name, m):
    """The table row `list` prints for an app: name, version, source, tier, channel (blank when stable), update seen."""
    pending = updater.load_pending(name)
    return (name, m.version, m.source, str(m.evidence_tier), "" if m.channel == "stable" else m.channel,
            pending["tag"] if pending else "")


def list_details(m):
    """The lines `list --long` prints under an app: what it is granted."""
    return [f"{label}: {text}" for label, text in (*permission_lines(m.permissions), *env_lines(m.env))]


def list_json(name, m):
    """One app as plain data: the pins and what it is granted."""
    p = m.permissions
    perms = {k: getattr(p, k) for k in PERMISSION_FLAGS}
    perms.update(display=p.display, dirs=list(p.dirs), dbus=list(p.dbus_filter), dbus_own=list(p.dbus_own),
                 portal_interfaces=list(p.portal_interfaces), schemes=list(p.schemes))
    if p.rootful:
        perms["display_size"] = p.display_size
    perms.update({k: getattr(p, k) for k in manifest.LIMIT_KEYS if getattr(p, k)})
    pending = updater.load_pending(name)
    return {"name": name, "version": m.version, "source": m.source, "tier": m.evidence_tier, "channel": m.channel,
            "update_seen": pending["tag"] if pending else None, "permissions": perms,
            "env": dict(m.env)}


def cmd_list(console, long=False, as_json=False, table=False):
    names = updater.installed()
    if as_json:
        apps = []
        for name in names:
            try:
                apps.append(list_json(name, manifest.load(store.manifest_path(name), lenient=True)))
            except (manifest.ManifestError, OSError) as e:
                apps.append({"name": name, "error": f"unreadable manifest ({e})"})
        console.json(apps)
        return
    if not names:
        console.out("No apps installed.")
    rows, details = [], {}
    for name in names:
        try:
            m = manifest.load(store.manifest_path(name), lenient=True)
        except (manifest.ManifestError, OSError) as e:
            rows.append((name, "", f"(unreadable manifest: {e})", "", "", ""))
            continue
        rows.append(list_row(name, m))
        details[name] = list_details(m)
    headers = ("NAME", "VERSION", "SOURCE", "TIER", "CHANNEL", "UPDATE")
    if rows and not table:
        console.stack(headers, rows, max_width=60, extra=details if long else None)
    else:
        if rows:
            console.table(headers, rows, max_width=60)
        if long:
            for name, lines in details.items():
                console.out()
                console.out(name)
                for line in lines:
                    console.item(line)
    for app, path in desktop.dangling():
        console.note(f"menu entry of the missing app '{app}': {path} (`appjail desktop --prune` deletes it)")


def revoke_portal_grants(name, mpath, console):
    """Drop the app's document-portal grants and other remembered portal decisions, so a later app with the same name
    starts with none. Best effort: each step is tried on its own, and each failure is told (a warning when the app has
    portals, a note otherwise: it may have had them before, or the services may simply not run); the removal goes on."""
    app = portal.app_id(name)
    failures = []
    try:
        portal.revoke_documents(app, os.environ, portal.granted_documents(app, os.environ))
    except RunError as e:
        failures.append(f"its document-portal grants were not revoked ({e}); "
                        f"`appjail portals {name} --revoke-all` retries")
    try:
        portal.forget_permissions(app, os.environ)
    except RunError as e:
        failures.append(f"its remembered portal decisions were not forgotten ({e}); "
                        f"`appjail portals {name} --revoke-all` forgets them once the app is removed")
    if not failures:
        return
    try:
        had_portals = manifest.load(mpath, lenient=True).permissions.portals
    except (manifest.ManifestError, OSError):
        had_portals = True  # unknown: say it
    for failure in failures:
        (console.warn if had_portals else console.note)(f"{name}: {failure}")


def cmd_remove(args, console):
    name = manifest.check_name(args.app)
    mpath, adir = store.manifest_path(name), store.app_dir(name)
    if not mpath.exists() and not adir.exists():
        raise Abort(f"unknown app '{name}'")
    console.out(f"This deletes the manifest and the app's files, including its private home (its settings and data): {adir}")
    if not args.yes and not console.confirm(f"Remove {name}?"):
        raise Abort("canceled")
    with store.app_lock(name):
        store.refuse_if_running(name)
        revoke_portal_grants(name, mpath, console)
        store.remove_tree(adir, strict=True)  # the manifest stays when something is left, so the removal can be repeated
        mpath.unlink(missing_ok=True)
    history.record(f"remove {name}", name)
    console.out(f"Removed {name}.")
    forget(name, console)


def cmd_reset(args, console):
    name = manifest.check_name(args.app)
    mpath, home = store.manifest_path(name), store.home_path(name)
    if not mpath.exists():
        raise Abort(f"unknown app '{name}'")
    if not home.exists():
        console.out(f"{name} has no private home yet; nothing to reset.")
        return
    console.out(f"This deletes the app's private home (its settings and data): {home}")
    console.out("The app, its manifest, its permissions and its menu entry are kept; the next run starts with an empty home.")
    if not args.yes and not console.confirm(f"Reset {name}?"):
        raise Abort("canceled")
    with store.app_lock(name):
        store.refuse_if_running(name)
        store.remove_tree(home, strict=True)
    history.record(f"reset {name}", name)
    console.out(f"Reset {name}.")


def without(names, remove, what):
    """names minus remove; Abort(what: ...) when something to remove is not in names."""
    missing = [n for n in remove if n not in names]
    if missing:
        raise Abort(f"{what}: " + ", ".join(missing))
    return tuple(n for n in names if n not in remove)


def flag_changes(args):
    """The boolean permissions and the display mode and size that --allow, --deny, --display and --display-size change."""
    changes = {}
    for flag in sorted(set(args.allow) & set(args.deny)):
        raise Abort(f"{flag} cannot be both allowed and denied")
    for flag in args.allow:
        changes[flag] = True
    if changes.get("network_host"):
        changes["network"] = True
    if changes.get("mic"):
        changes["audio"] = True
    for flag in args.deny:
        changes[flag] = False
    if changes.get("network") is False:
        changes["network_host"] = False
    if changes.get("audio") is False:
        changes["mic"] = False
    if args.audio_mode:
        changes["audio_mode"] = args.audio_mode
    if args.display:
        changes["display"] = args.display
    if args.display_size:
        changes["display_size"] = args.display_size
    for key, check in (("memory_max", valid.memory_max), ("cpu_quota", valid.cpu_quota), ("tasks_max", valid.tasks_max)):
        value = getattr(args, key)
        if value == "infinity":
            changes[key] = ""
        elif value:
            try:
                changes[key] = check(value, "--" + key.replace("_", "-"))
            except manifest.ManifestError as e:
                raise Abort(str(e)) from e
    return changes


def dir_changes(args, dirs):
    """The directories after --rm-dir and --add-dir."""
    if args.rm_dir:
        drop = set()
        for spec in args.rm_dir:
            try:
                # not checked against the policy: a grant it now refuses must still be removable
                entry = grants.normalize_dir(resolved_dir(spec, Path.home(), Path.cwd()), Path.home(), Path.cwd(),
                                             check=False)
            except manifest.ManifestError as e:
                raise Abort(f"--rm-dir {spec}: {e}") from e
            drop.add(entry.partition(":")[0])
        missing = drop - {d.partition(":")[0] for d in dirs}
        if missing:
            raise Abort("not granted: " + ", ".join(sorted(missing)))
        dirs = tuple(d for d in dirs if d.partition(":")[0] not in drop)
    if args.add_dir:
        dirs = grants.merge_dirs(dirs, dirs_from_args(args.add_dir))
    return dirs


def bus_and_portal_changes(args, p, changes):
    """Add the changed D-Bus names and portal interfaces to `changes`."""
    bus = without(dbus_from_args(args.add_dbus, p.dbus_filter), args.rm_dbus, "not allowed")
    if bus != p.dbus_filter:
        changes["dbus_filter"] = bus
    own = dbus_from_args(args.add_dbus_own, p.dbus_own, grants.check_dbus_own, "--add-dbus-own")
    own = without(own, args.rm_dbus_own, "not owned")
    if own != p.dbus_own:
        changes["dbus_own"] = own
    portal_names = without(portals_from_args(args.add_portal, p.portal_interfaces), args.rm_portal, "not allowed")
    if changes.get("portals") is False:
        portal_names = ()
    if portal_names != p.portal_interfaces:
        changes["portal_interfaces"] = portal_names
    if portal_names and not changes.get("portals", p.portals):
        raise Abort("--add-portal needs portals to be allowed (--allow portals)")
    schemes = without(schemes_from_args(args.add_scheme, p.schemes, "--add-scheme"), [s.lower() for s in args.rm_scheme], "not granted")
    if schemes != p.schemes:
        changes["schemes"] = schemes


def cmd_perms(args, console):
    name = manifest.check_name(args.app)
    if not store.manifest_path(name).is_file():
        raise Abort(f"unknown app '{name}'")
    m = manifest.load(store.manifest_path(name), lenient=True)  # a refused grant can be shown and removed
    p = m.permissions
    refused = manifest.refused(m)  # saved by an earlier appjail: the app does not start until all are removed
    for _key, _entry, reason in refused:
        console.warn(f"{reason}; the app does not start with it")
    if refused:  # one command for all of them: a save is refused while any is left
        words = [w for key, entry, _ in refused
                 for w in (manifest.GRANT_FLAGS[key], entry.partition(":")[0] if key == "dirs" else entry)]
        console.warn("this removes them: " + shlex.join(["appjail", "perms", name, *words]), max_len=None)  # to be copied: whole or useless
    changes = flag_changes(args)
    dirs = dir_changes(args, p.dirs)
    if dirs != p.dirs:
        changes["dirs"] = dirs
    bus_and_portal_changes(args, p, changes)
    env = env_from_args(m.env, args.set_env, args.unset_env)
    if not changes and env == m.env:
        console.out(f"{name} permissions")
        for label, text in (*permission_lines(p), *env_lines(m.env)):
            console.kv("  " + label, text, width=10)
        return
    new = replace(m, permissions=replace(p, **changes), env=env)
    manifest.validate(new)
    if new.permissions.network != p.network or new.permissions.network_host != p.network_host:
        require_network_isolation(new.permissions)
    console.out(f"{name} permissions")
    for label, text in (*permission_changes(p, new.permissions), *env_changes(m.env, env)):
        console.kv("  " + label, text, width=10)
    if env != m.env:
        console.warn(ENV_IN_CLEAR)
    warn_new_grants(console, p, new.permissions)
    if not args.yes and not console.confirm("Save these permissions?"):
        raise Abort("canceled")
    save_manifest(name, m, new)  # unless another command changed it during the confirmation
    history.record(f"permissions {name}", name)
    console.out("Saved. The pinned release is unchanged.")
    if new.permissions.schemes != p.schemes:
        refresh_schemes(name, console)
