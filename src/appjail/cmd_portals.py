# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""`appjail portals`: list and revoke the files an app was granted through the document portal."""

import os
from pathlib import Path

from . import manifest, portal, store
from .console import Abort
from .errors import RunError


def names_for(doc, app, host_env):
    """File names the portal shows the app for this document (empty when the mount is not visible)."""
    rt = host_env.get("XDG_RUNTIME_DIR", "")
    try:
        return sorted(p.name for p in (Path(rt) / "doc" / "by-app" / app / doc).iterdir())
    except OSError:
        return []


def cmd_portals(args, console, host_env=None):
    host_env = dict(os.environ if host_env is None else host_env)
    name = manifest.check_name(args.app)
    removed = not store.manifest_path(name).is_file()
    if removed:  # perhaps with a cleanup that failed: what the portal keeps under its id can still be taken back
        console.note(f"no app named '{name}' is installed; these are the grants the portal keeps under its id")
    app = portal.app_id(name)
    try:
        granted = portal.granted_documents(app, host_env)
    except RunError as e:
        raise Abort(str(e)) from e
    wanted = list(granted) if args.revoke_all else args.revoke
    for doc in wanted:
        if doc not in granted:
            raise Abort(f"{name} has no grant on document '{doc}'")
    forget = removed and args.revoke_all  # an app of that name added later must not find the remembered decisions
    if not wanted and not forget:
        console.out(f"{app}: {len(granted)} document grant(s)" + (" (--revoke ID or --revoke-all to remove)" if granted else ""))
        if granted:
            console.out()
            console.table(("ID", "ACCESS", "FILES"), [(doc, ", ".join(perms), ", ".join(names_for(doc, app, host_env)))
                                                      for doc, perms in granted.items()], max_width=70)
        return
    console.out(f"This removes {name}'s access to {len(wanted)} document(s); the files themselves are not touched."
                + (" It also forgets the portal decisions remembered for it (camera, location, ...)." if forget else ""))
    if not args.yes and not console.confirm("Revoke?"):
        raise Abort("canceled")
    with store.app_lock(name):  # an app added under the name meanwhile shares the id: its grants are not touched
        if removed and store.manifest_path(name).is_file():
            raise Abort(f"an app named '{name}' was added meanwhile; nothing was revoked: run the command again")
        try:
            portal.revoke_documents(app, host_env, wanted)
            if forget:
                portal.forget_permissions(app, host_env)
        except RunError as e:
            raise Abort(str(e)) from e
    console.out(f"Revoked {len(wanted)} grant(s)" + (" and forgot the remembered decisions" if forget else "")
                + ". The app may still list those files as recent; it can no longer open them.")
