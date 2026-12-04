# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""`appjail verify`: the full check of the stored AppImage and the extracted tree, now (docs/decisions/isolation/
tree-check.md). A start checks only their metadata; this hashes both, as after a disk error or a restored backup."""

from . import appimage, manifest, runner, store, updater
from .console import Abort
from .errors import RunError


def cmd_verify(args, console, extract=None):
    if args.app:
        names = [manifest.check_name(args.app)]
        if not store.manifest_path(names[0]).is_file():
            raise Abort(f"unknown app '{names[0]}'")
    else:
        names = updater.installed()
        if not names:
            console.out("No apps installed.")
            return 0
    failed = 0
    for name in names:
        try:
            with store.app_lock(name):
                m = runner.load_installed(name)
                extracted = runner.full_check(name, m, extract or appimage.extract, console.out, console.warn,
                                              before_extract=lambda name=name: store.refuse_if_running(name))
        except (RunError, manifest.ManifestError, OSError) as e:  # OSError: StoreBusy (running, or locked) included
            console.error(f"{name}: {e}" if not str(e).startswith(f"{name}:") else str(e))
            failed += 1
            continue
        console.out(f"{name}: extracted again from the verified AppImage" if extracted else f"{name}: intact")
    return 1 if failed else 0
