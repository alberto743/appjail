# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import contextlib
import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from appjail import (
    appimage,
    cli,
    desktop,
    github,
    install,
    manifest,
    services,
    store,
    treecheck,
    updater,
)
from appjail.cli import Abort
from appjail.services import Services

from .helpers import (
    FAKE_APPIMAGE,
    NEW_IMAGE,
    NEW_SHA,
    SHA,
    T0,
    FakeClient,
    Script,
    asset,
    info,
    installed,
    outside_dir,
    release,
    release2,
    update,
)


def test_up_to_date_downloads_nothing(h):
    installed(h)
    code, c = update(h, FakeClient(release_=release(asset())))
    assert code == 0 and "up to date" in c.text
    assert len(h.downloads) == 1  # only the original add


def test_new_release_waits_out_the_quarantine_without_downloading(h):
    path = installed(h)
    before = path.read_text()
    code, c = update(h, FakeClient(release_=release2()))
    assert code == 0 and "quarantine" in c.text and "2026-10-24T00:00:00Z" in c.text
    assert len(h.downloads) == 1 and path.read_text() == before
    assert updater.load_pending("app")["tag"] == "v2.0"


def test_first_seen_clock_is_kept_across_runs_and_resets_for_a_different_candidate(h):
    installed(h)
    update(h, FakeClient(release_=release2()))
    update(h, FakeClient(release_=release2()), now=T0 + timedelta(days=3))
    assert updater.load_pending("app")["first_seen"] == "2026-10-17T00:00:00Z"
    other = hashlib.sha256(b"other").hexdigest()
    update(h, FakeClient(release_=release2(sha=other)), now=T0 + timedelta(days=3))
    assert updater.load_pending("app")["first_seen"] == "2026-10-20T00:00:00Z"


def test_update_after_quarantine(h):
    path = installed(h)
    before = manifest.load(path).permissions
    update(h, FakeClient(release_=release2()))
    code, c = update(h, FakeClient(release_=release2()), now=T0 + timedelta(days=7))
    assert code == 0 and "updated app: v1.0 → v2.0" in c.text
    m = manifest.load(path)
    assert (m.version, m.sha256, m.evidence_tier, m.owner_id) == ("v2.0", NEW_SHA, 3, 42)
    assert store.appimage_path("app").read_bytes() == NEW_IMAGE
    assert store.root_marker("app").read_text().strip() == NEW_SHA
    assert (store.root_path("app") / "AppRun").exists()
    assert updater.load_pending("app") is None
    assert list(store.staging_root().iterdir()) == []
    assert m.permissions == before


def test_permissions_and_name_survive_an_update(h):
    path = installed(h, extra=("--allow", "network", "--allow", "gpu"))
    m = manifest.load(path)
    manifest.dump(path, dataclasses.replace(m, permissions=dataclasses.replace(m.permissions, dirs=(outside_dir(),), tasks_max="64")))
    before = manifest.load(path).permissions
    update(h, FakeClient(release_=release2()), days=0)
    m = manifest.load(path)
    assert m.version == "v2.0" and m.name == "app" and m.permissions == before and before.network and before.gpu


def test_quarantine_zero_installs_at_once_with_a_warning(h):
    installed(h)
    _code, c = update(h, FakeClient(release_=release2()), days=0)
    assert "updated app" in c.text and "quarantine shortened to 0 days" in c.text


def test_negative_quarantine_refused(h):
    installed(h)
    with pytest.raises(Abort):
        update(h, FakeClient(release_=release2()), days=-1)


def test_owner_change_blocks_even_without_quarantine(h):
    path = installed(h)
    before = path.read_text()
    code, c = update(h, FakeClient(info_=info(owner="evil", owner_id=666), release_=release2()), days=0)
    assert code == 1 and "OWNER CHANGE" in c.text and "BLOCKED" in c.text
    assert len(h.downloads) == 1 and path.read_text() == before
    assert updater.load_pending("app") is None


def test_tier_downgrade_blocks(h):
    path = installed(h)
    code, c = update(h, FakeClient(release_=release2(sha="")), days=0)
    assert code == 1 and "EVIDENCE DOWNGRADE" in c.text
    assert len(h.downloads) == 1 and manifest.load(path).version == "v1.0"


def test_older_release_is_not_installed(h):
    installed(h)
    code, c = update(h, FakeClient(release_=release2(published="2026-01-01T00:00:00Z")), days=0)
    assert code == 0 and "older than the installed" in c.text and len(h.downloads) == 1


def test_declined_changes_nothing(h):
    path = installed(h)
    before = path.read_text()
    code, _c = update(h, FakeClient(release_=release2()), answers=("n",), days=0)
    assert code == 0 and path.read_text() == before and len(h.downloads) == 1


def test_digest_mismatch_keeps_the_old_install(h):
    path = installed(h)
    bad = NEW_IMAGE[:-1] + b"X"
    code, c = update(h, FakeClient(release_=release2()), days=0, download=h.download(bad))
    assert code == 1 and "sha256 mismatch" in c.text
    assert manifest.load(path).sha256 == SHA
    assert store.appimage_path("app").read_bytes() == FAKE_APPIMAGE
    assert list(store.staging_root().iterdir()) == []


def test_extraction_failure_keeps_the_old_install(h):
    path = installed(h)

    def broken(image, dest, fallback=False):
        raise appimage.ExtractError("boom")

    code, c = update(h, FakeClient(release_=release2()), days=0, extract=broken)
    assert code == 1 and "cannot extract" in c.text
    assert manifest.load(path).sha256 == SHA and store.appimage_path("app").read_bytes() == FAKE_APPIMAGE
    assert (store.root_path("app") / "AppRun").exists()
    assert store.root_marker("app").read_text().strip() == SHA


def test_failure_while_swapping_restores_the_old_install(h, monkeypatch):
    path = installed(h)
    record = store.check_record("app").read_text()
    monkeypatch.setattr(manifest, "dump", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    code, _c = update(h, FakeClient(release_=release2()), days=0)
    assert code == 1
    assert store.appimage_path("app").read_bytes() == FAKE_APPIMAGE
    assert store.root_marker("app").read_text().strip() == SHA
    assert store.check_record("app").read_text() == record
    assert (store.root_path("app") / "AppRun").exists()
    assert manifest.load(path).sha256 == SHA


def test_a_restore_that_fails_keeps_the_original_and_finishes_the_rest(h, monkeypatch):
    path = installed(h)
    monkeypatch.setattr(manifest, "dump", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    replace = os.replace

    def flaky(src, dst):
        if Path(src).name == "old-root" and Path(dst) == store.root_path("app"):  # putting the old tree back fails
            raise OSError("I/O error")
        return replace(src, dst)

    monkeypatch.setattr(install.os, "replace", flaky)
    code, c = update(h, FakeClient(release_=release2()), days=0)
    assert code == 1 and "disk full" in c.text
    assert "could not restore root" in c.text and "is kept in" in c.text
    kept = list(store.rescue_dir().glob("app-*-old-root"))
    assert len(kept) == 1 and (kept[0] / "AppRun").exists()  # the original tree, out of the stage that is removed
    assert store.appimage_path("app").read_bytes() == FAKE_APPIMAGE  # the other steps of the rollback still ran
    assert store.root_marker("app").read_text().strip() == SHA
    assert manifest.load(path).sha256 == SHA


def test_an_original_that_cannot_reach_rescue_keeps_its_stage(h, monkeypatch):
    path = installed(h)
    monkeypatch.setattr(manifest, "dump", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    replace = os.replace

    def flaky(src, dst):
        if Path(src).name == "old-root":  # neither back into place nor into rescue/
            raise OSError("I/O error")
        return replace(src, dst)

    monkeypatch.setattr(install.os, "replace", flaky)
    code, c = update(h, FakeClient(release_=release2()), days=0)
    assert code == 1 and "could not move the original root" in c.text and "which appjail does not delete" in c.text
    assert "is kept in" not in c.text  # no claim about a rescue copy that does not exist
    kept = [p for p in store.staging_root().iterdir() if (p / "old-root" / "AppRun").exists()]
    assert len(kept) == 1 and (kept[0] / store.KEEP_STAGE).exists()
    assert manifest.load(path).sha256 == SHA


def test_an_image_changed_after_its_hash_is_not_recorded_as_verified(h, monkeypatch):
    installed(h)
    snapshot = treecheck.snapshot

    def snapshot_then_change(name):
        snap = snapshot(name)
        store.appimage_path(name).write_bytes(b"changed after the hash")
        return snap

    monkeypatch.setattr(treecheck, "snapshot", snapshot_then_change)
    code, _c = update(h, FakeClient(release_=release2()), days=0)
    assert code == 0 and not store.check_record("app").exists()  # the next start checks in full


def test_a_failed_swap_removes_a_record_that_was_not_there(h, monkeypatch):
    installed(h)
    store.check_record("app").unlink()  # installed by an appjail without the check by metadata
    monkeypatch.setattr(manifest, "dump", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    code, _c = update(h, FakeClient(release_=release2()), days=0)
    assert code == 1 and not store.check_record("app").exists()


def test_an_update_is_not_swapped_in_while_the_app_runs(h):
    path = installed(h)
    with store.running("app"):
        code, c = update(h, FakeClient(release_=release2()), days=0)
    assert code == 1 and "is running" in c.text
    assert manifest.load(path).sha256 == SHA and store.appimage_path("app").read_bytes() == FAKE_APPIMAGE
    assert (store.root_path("app") / "AppRun").exists()


def test_tier4_rolling_tag_unchanged_is_current(h):
    installed(h, client=FakeClient(release_=release(asset(sha=""))))
    same = github.Release("v1.0", "2026-09-30T02:40:02Z", False, "https://x", (asset(sha=""),))
    _code, c = update(h, FakeClient(release_=same), days=0)
    assert "up to date" in c.text and len(h.downloads) == 1


def test_tier4_update_shows_the_new_hash_and_asks_again(h):
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    _code, c = update(h, FakeClient(release_=release2(sha="")), answers=("y", "y"), days=0)
    assert "trust on first use" in c.text and manifest.load(path).evidence_tier == 4
    assert manifest.load(path).sha256 == NEW_SHA
    _code, c = update(h, FakeClient(release_=release2(sha="", tag="v3", published="2026-10-12T00:00:00Z")),
                     answers=("y", "n"), days=0, download=h.download(NEW_IMAGE[:-1] + b"X"))
    assert manifest.load(path).version == "v2.0"


def test_renamed_repo_is_noted_and_recorded(h):
    path = installed(h)
    _code, c = update(h, FakeClient(info_=info(full_name="o/App2", renamed=True), release_=release2()), days=0)
    assert "renamed or transferred" in c.text and manifest.load(path).source == "github:o/App2"


def test_an_update_repairs_an_app_whose_image_an_interrupted_one_had_moved_away(h):
    path = installed(h)
    store.appimage_path("app").unlink()
    code, c = update(h, FakeClient(release_=release2()), days=0)
    assert code == 0, c.text
    m = manifest.load(path)
    assert m.version == "v2.0" and store.sha256_file(store.appimage_path("app")) == m.sha256


def test_missing_owner_pin_is_noted_and_filled_in(h):
    path = installed(h)
    m = manifest.load(path)
    from dataclasses import replace
    manifest.dump(path, replace(m, owner_id=None))
    _code, c = update(h, FakeClient(release_=release2()), days=0)
    assert "before owner pinning" in c.text and manifest.load(path).owner_id == 42


def test_an_asset_replaced_in_the_installed_release_is_a_candidate_not_an_older_release(h):
    """Same release, same publish time, other content: it waits out the quarantine like any new candidate."""
    installed(h)
    code, c = update(h, FakeClient(release_=release2(tag="v1.0", published="2026-09-30T02:40:02Z")))
    assert code == 0 and "older than the installed one" not in c.text and "quarantine" in c.text


def test_an_archived_repository_is_noted_and_does_not_block(h):
    installed(h)
    code, c = update(h, FakeClient(info_=info(archived=True), release_=release2()), days=0)
    assert "the repository is archived" in c.text and code == 0
    assert manifest.load(store.manifest_path("app")).version == "v2.0"  # installed, not only allowed
    _code, c = update(h, FakeClient(release_=release2()), days=0)
    assert "archived" not in c.text


def test_update_all_reports_each_app_and_fails_if_one_does(h):
    installed(h)
    h.add(source="o/Other", extra=("--name", "other"))
    console = Script(["y"])
    args = cli.build_parser().parse_args(["update", "--quarantine", "0"])

    class Flaky(FakeClient):
        def repo_info(self, source):
            self.n = getattr(self, "n", 0) + 1
            if self.n == 2:  # apps are visited in name order: app, other
                raise github.GitHubError("HTTP 500")
            return super().repo_info(source)

    svc = Services(download=h.download(NEW_IMAGE), extract=h.extract, extract_ok=lambda: True)
    code = cli.cmd_update(args, Flaky(release_=release2()), console, svc, now=T0)
    assert code == 1 and "app    updated" in console.text and "other  failed" in console.text


def test_unknown_app(h):
    with pytest.raises(Abort):
        update(h, FakeClient(), app="nope")


# -- list / remove / perms --------------------------------------------------------------


def test_list(h):
    c = Script()
    cli.cmd_list(c)
    assert "No apps" in c.text
    installed(h, extra=("--allow", "network"))
    update(h, FakeClient(release_=release2()))
    c = Script()
    cli.cmd_list(c)
    assert c.lines[:5] == ["app", "  • version: v1.0", "  • source: github:o/App", "  • tier: 3", "  • update: v2.0"]
    c = Script()
    cli.cmd_list(c, table=True)
    header, row = c.lines[:2]
    assert header.split() == ["NAME", "VERSION", "SOURCE", "TIER", "UPDATE"]
    assert row.split() == ["app", "v1.0", "github:o/App", "3", "v2.0"]
    assert row.index("v1.0") == header.index("VERSION") and row.index("v2.0") == header.index("UPDATE")
    c = Script()
    cli.cmd_list(c, long=True)
    assert "grants: network" in c.text and "display: wayland" in c.text
    assert c.lines[0] == "app" and "NAME" not in c.text
    c = Script()
    cli.cmd_list(c, long=True, table=True)
    assert c.lines[0].split()[0] == "NAME" and "grants: network" in c.text


def test_list_json(h, capsys):
    installed(h, extra=("--allow", "network", "--dbus", "org.freedesktop.Notifications"))
    update(h, FakeClient(release_=release2()))
    capsys.readouterr()
    assert cli.main(["list", "--json"]) == 0
    (app,) = json.loads(capsys.readouterr().out)
    assert (app["name"], app["version"], app["tier"], app["update_seen"]) == ("app", "v1.0", 3, "v2.0")
    assert app["permissions"]["network"] is True and app["permissions"]["dbus"] == ["org.freedesktop.Notifications"]


def test_list_json_keeps_the_portals_flag_apart_from_the_interfaces(h, capsys):
    installed(h, extra=("--allow", "portals", "--portal", "OpenURI"))
    capsys.readouterr()
    assert cli.main(["list", "--json"]) == 0
    perms = json.loads(capsys.readouterr().out)[0]["permissions"]
    assert perms["portals"] is True and perms["portal_interfaces"] == ["OpenURI"]


def test_remove_deletes_everything_after_confirmation(h):
    installed(h)
    (store.home_path("app")).mkdir(parents=True)
    args = cli.build_parser().parse_args(["remove", "app"])
    with pytest.raises(Abort):
        cli.cmd_remove(args, Script(["n"]))
    assert store.manifest_path("app").exists()
    cli.cmd_remove(args, Script(["y"]))
    assert not store.manifest_path("app").exists() and not store.app_dir("app").exists()


def test_remove_is_refused_while_the_app_runs(h):
    installed(h)
    args = cli.build_parser().parse_args(["remove", "app", "--yes"])
    with store.running("app"), pytest.raises(store.StoreBusy, match="is running"):
        cli.cmd_remove(args, Script())
    assert store.manifest_path("app").exists() and store.app_dir("app").exists()


def test_remove_unknown_or_invalid(h):
    for name in ("nope", "../x"):
        with pytest.raises((Abort, manifest.ManifestError)):
            cli.cmd_remove(cli.build_parser().parse_args(["remove", name, "--yes"]), Script())


def perms(h, *argv, answers=("y",)):
    c = Script(answers)
    cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", *argv]), c)
    return c


def test_perms_show(h):
    installed(h)
    assert "grants" in perms(h).text and "display" in perms(h).text and "network" not in perms(h).text


def test_perms_change_and_confirm(h):
    path = installed(h)
    d = outside_dir()
    c = perms(h, "--allow", "network", "--deny", "gpu", "--add-dir", f"{d}:rw")
    p = manifest.load(path).permissions
    assert p.network and not p.gpu and p.dirs == (f"{d}:rw",)
    assert "grants network access" in c.text
    perms(h, "--rm-dir", str(d))
    assert manifest.load(path).permissions.dirs == ()
    assert manifest.load(path).sha256 == SHA


def test_perms_display_size(h):
    path = installed(h)
    c = perms(h, "--display", "xwayland-rootful", "--display-size", "1600x900")
    p = manifest.load(path).permissions
    assert (p.display, p.display_size) == ("xwayland-rootful", "1600x900")
    assert "display-size" in c.text and "1600x900" in c.text
    with pytest.raises(manifest.ManifestError):
        perms(h, "--display-size", "10x10")


class Meddling(Script):
    """A console that, at its first question, lets another appjail command grant network access to the app first."""

    def ask(self, prompt):
        if not getattr(self, "meddled", False):
            self.meddled = True
            path = store.manifest_path("app")
            m = manifest.load(path)
            with store.app_lock("app"):
                manifest.dump(path, dataclasses.replace(m, permissions=dataclasses.replace(m.permissions, network=True)))
        return super().ask(prompt)


def test_a_permission_edit_does_not_undo_one_made_during_its_confirmation(h):
    path = installed(h)
    c = Meddling(["y"])
    with pytest.raises(Abort, match="changed by another appjail command"):
        cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--allow", "gpu"]), c)
    p = manifest.load(path).permissions
    assert p.network and not p.gpu  # the other command's grant stays, and this edit was not saved over it


def test_an_update_does_not_undo_a_permission_edit_made_during_it(h):
    path = installed(h)
    c = Meddling(["y", "y"])
    args = cli.build_parser().parse_args(["update", "app", "--quarantine", "0"])
    code = cli.cmd_update(args, FakeClient(release_=release2()), c, Services(download=h.download(NEW_IMAGE),
                          extract=h.extract, extract_ok=lambda: True), now=T0)
    m = manifest.load(path)
    assert code == 1 and "changed by another appjail command" in c.text
    assert m.sha256 == SHA and m.permissions.network


def test_a_new_app_is_not_installed_over_one_added_meanwhile(h):
    installed(h)
    with pytest.raises(Abort, match="changed by another appjail command"):
        install.check_unchanged("app", None)


def test_a_new_app_does_not_inherit_the_menu_entry_left_by_an_earlier_one(h):
    """An entry of a removed app opens files read-write: an app added later under its name must not get those files."""
    for name in ("app", "other"):
        desktop.write_entry(name, desktop.build_entry(name, {}, ["text/plain"], rw=True, argv=["/x/appjail"]))
    h.add()
    assert desktop.marker_of(desktop.entry_path("app")) is None
    assert desktop.marker_of(desktop.entry_path("other")) == "other"  # only the entry of the name added


def refused_grants(path):
    """The manifest as an earlier appjail could have saved it: a folder and a D-Bus name this one refuses."""
    m = manifest.load(path)
    manifest.dump(path, dataclasses.replace(m, permissions=dataclasses.replace(
        m.permissions, dirs=("~/Documents",), dbus_filter=("org.example.Fine",))))
    path.write_text(path.read_text().replace('"~/Documents"', '"~/.ssh"')
                    .replace('"org.example.Fine"', '"org.freedesktop.a11y.Manager"'))


def test_a_grant_refused_since_it_was_saved_can_be_shown_and_removed(h):
    path = installed(h)
    refused_grants(path)
    with pytest.raises(manifest.ManifestError, match="perms app --rm-refused"):
        manifest.load(path)  # what a launch and an update read: refused, naming the way out
    shown = perms(h).text
    assert "`appjail perms app --rm-refused` removes what is refused" in shown
    with pytest.raises(manifest.ManifestError):
        perms(h, "--allow", "gpu")  # a save keeps every grant the policy refuses: none is saved
    c = perms(h, "--rm-refused")
    assert "removes what is refused" not in c.text  # it is being done
    p = manifest.load(path).permissions
    assert p.dirs == () and p.dbus_filter == ()


def test_a_folder_added_with_dot_dot_is_removed_the_same_way(h, monkeypatch, tmp_path):
    path = installed(h)
    home = tmp_path / "home"  # not the real one
    monkeypatch.setenv("HOME", str(home))
    work = home / "work"
    work.mkdir(parents=True)
    (home / "docs").mkdir()
    monkeypatch.chdir(work)
    perms(h, "--add-dir", "../docs")
    assert manifest.load(path).permissions.dirs == ("~/docs",)
    perms(h, "--rm-dir", "../docs")
    assert manifest.load(path).permissions.dirs == ()


def test_perms_declined_or_invalid_changes_nothing(h, tmp_path):
    path = installed(h)
    before = path.read_text()
    with pytest.raises(Abort):
        perms(h, "--allow", "network", answers=("n",))
    with pytest.raises(Abort):
        perms(h, "--allow", "network", "--deny", "network")
    with pytest.raises(Abort):
        perms(h, "--rm-dir", "/nowhere")
    with pytest.raises(Abort):
        perms(h, "--add-dir", str(tmp_path / "missing"))
    assert path.read_text() == before


def test_main_dispatch(h, capsys):
    installed(h)
    assert cli.main(["list"]) == 0
    assert "  • version: v1.0" in capsys.readouterr().out
    assert cli.main(["perms", "nope"]) == 1


# -- D-Bus names ------------------------------------------------------------------------


def test_add_records_dbus_names(h):
    path = installed(h, extra=("--dbus", "org.freedesktop.Notifications", "--dbus", "org.freedesktop.Notifications",
                               "--dbus", "org.mpris.MediaPlayer2.*"))
    assert manifest.load(path).permissions.dbus_filter == ("org.freedesktop.Notifications", "org.mpris.MediaPlayer2.*")


def test_add_refuses_dangerous_dbus_names_before_network(h):
    client = FakeClient()
    with pytest.raises(Abort, match="systemd1"):
        h.add(client=client, extra=("--dbus", "org.freedesktop.systemd1"))
    assert client.calls == []


def test_add_warns_about_secret_service(h):
    c = h.add(extra=("--dbus", "org.freedesktop.secrets"))
    assert "stored secrets" in c.text


def test_perms_add_and_remove_dbus(h):
    path = installed(h)
    c = perms(h, "--add-dbus", "org.freedesktop.Notifications", "--add-dbus", "org.freedesktop.secrets")
    assert "stored secrets" in c.text and "+ org.freedesktop.Notifications" in c.text
    assert manifest.load(path).permissions.dbus_filter == ("org.freedesktop.Notifications", "org.freedesktop.secrets")
    perms(h, "--rm-dbus", "org.freedesktop.secrets")
    assert manifest.load(path).permissions.dbus_filter == ("org.freedesktop.Notifications",)
    with pytest.raises(Abort, match="not allowed"):
        perms(h, "--rm-dbus", "org.example.Nope")
    with pytest.raises(Abort):
        perms(h, "--add-dbus", "org.gnome.Shell")
    assert manifest.load(path).permissions.dbus_filter == ("org.freedesktop.Notifications",)


def test_add_and_perms_dbus_own(h):
    client = FakeClient()
    with pytest.raises(Abort, match="impersonate"):
        h.add(client=client, extra=("--dbus-own", "org.freedesktop.Notifications"))
    assert client.calls == []
    path = installed(h, extra=("--dbus-own", "org.mpris.MediaPlayer2.*"))
    assert manifest.load(path).permissions.dbus_own == ("org.mpris.MediaPlayer2.*",)
    c = perms(h, "--add-dbus-own", "org.example.App")
    assert "may own this session-bus name" in c.text and "dbus-own" in c.text and "+ org.example.App" in c.text
    assert manifest.load(path).permissions.dbus_own == ("org.mpris.MediaPlayer2.*", "org.example.App")
    perms(h, "--rm-dbus-own", "org.mpris.MediaPlayer2.*")
    assert manifest.load(path).permissions.dbus_own == ("org.example.App",)
    with pytest.raises(Abort, match="not owned"):
        perms(h, "--rm-dbus-own", "org.example.Nope")
    with pytest.raises(Abort):
        perms(h, "--add-dbus-own", "org.gnome.Shell")
    c = Script()
    cli.cmd_list(c, long=True)
    assert "dbus-own: org.example.App" in c.text


def test_list_shows_dbus(h):
    installed(h, extra=("--dbus", "org.freedesktop.Notifications"))
    c = Script()
    cli.cmd_list(c, long=True)
    assert "dbus: org.freedesktop.Notifications" in c.text


def test_add_records_the_update_channel(h):
    h.add()
    assert manifest.load(store.manifest_path("app")).channel == "stable"
    h.add(extra=("--name", "pre", "--prerelease"))
    h.add(extra=("--name", "pin", "--tag", "v1.0"))
    assert manifest.load(store.manifest_path("pre")).channel == "prerelease"
    assert manifest.load(store.manifest_path("pin")).channel == "pinned"


def test_pinned_app_is_not_checked_or_downloaded(h):
    h.add(extra=("--tag", "v1.0"))
    client = FakeClient(release_=release2())
    code, c = update(h, client)
    assert code == 0 and "pinned to" in c.text and len(h.downloads) == 1
    assert not [call for call in client.calls if call[0] == "latest_release"]


def test_channel_option_changes_the_policy_and_is_saved(h):
    path = installed(h)
    update(h, FakeClient(release_=release2()), extra=("--channel", "pinned"))
    assert manifest.load(path).channel == "pinned"
    _code, c = update(h, FakeClient(release_=release2()), extra=("--channel", "stable"))
    assert manifest.load(path).channel == "stable" and "quarantine" in c.text


def test_prerelease_channel_asks_for_prereleases(h):
    installed(h, extra=("--prerelease",))
    seen = []

    class Spy(FakeClient):
        def latest_release(self, source, prereleases=False):
            seen.append(prereleases)
            return super().latest_release(source, prereleases)

    update(h, Spy(release_=release2()))
    assert seen == [True]


def test_rate_limit_stops_the_run_instead_of_hammering_the_api(h):
    installed(h)
    h.add(source="o/Other", extra=("--name", "other"))
    h.add(source="o/Third", extra=("--name", "third"))

    class Limited(FakeClient):
        def repo_info(self, source):
            self.calls.append(("repo_info", source))
            raise github.RateLimited("12:00:00Z")

    client = Limited(release_=release2())
    console = Script(["y"])
    args = cli.build_parser().parse_args(["update", "--quarantine", "0"])
    svc = Services(download=h.download(NEW_IMAGE), extract=h.extract, extract_ok=lambda: True)
    code = cli.cmd_update(args, client, console, svc, now=T0)
    assert code == 1 and len(client.calls) == 1
    assert "other  not checked (rate limited)" in console.text and "third  not checked (rate limited)" in console.text


def test_add_records_portals_and_opt_ins(h):
    c = h.add(extra=("--allow", "portals", "--portal", "OpenURI", "--portal", "OpenURI"))
    p = manifest.load(store.manifest_path("app")).permissions
    assert p.portals and p.portal_interfaces == ("OpenURI",)
    assert "OpenURI portal is privileged" in c.text


def test_add_portal_needs_portals_and_refuses_flatpak(h):
    with pytest.raises(Abort, match="needs --allow portals"):
        h.add(extra=("--portal", "OpenURI"))
    with pytest.raises(Abort, match="refused"):
        h.add(extra=("--allow", "portals", "--portal", "Flatpak"))
    assert not store.manifest_path("app").exists()


def test_perms_add_and_remove_portal_interfaces(h):
    path = installed(h, extra=("--allow", "portals"))

    def perms(*argv):
        c = Script()
        cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--yes", *argv]), c)
        return c

    c = perms("--add-portal", "Screenshot")
    assert manifest.load(path).permissions.portal_interfaces == ("Screenshot",) and "privileged" in c.text
    perms("--rm-portal", "Screenshot")
    assert manifest.load(path).permissions.portal_interfaces == ()
    with pytest.raises(Abort, match="not allowed"):
        perms("--rm-portal", "Screenshot")
    perms("--add-portal", "Camera")
    perms("--deny", "portals")  # turning portals off drops the opt-ins with it
    p = manifest.load(path).permissions
    assert not p.portals and p.portal_interfaces == ()


def test_perms_add_portal_without_portals_is_refused(h):
    installed(h)
    with pytest.raises(Abort, match="needs portals"):
        cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--yes", "--add-portal", "Camera"]), Script())


def tier4_client(**kw):
    return FakeClient(release_=release2(sha="", **kw))


def test_tier4_candidate_is_hashed_when_first_seen(h):
    installed(h, client=FakeClient(release_=release(asset(sha=""))))
    code, c = update(h, tier4_client())
    assert code == 0 and NEW_SHA in c.text
    assert updater.load_pending("app")["sha256"] == NEW_SHA
    assert len(h.downloads) == 2 and list(store.staging_root().iterdir()) == []  # the add, and the hash-only download
    update(h, tier4_client(), now=T0 + timedelta(days=3))
    assert len(h.downloads) == 2  # recorded once


def test_tier4_hash_is_optional_and_a_refusal_is_warned_about(h):
    installed(h, client=FakeClient(release_=release(asset(sha=""))))
    _code, c = update(h, tier4_client(), answers=("n",))
    assert "will not be detected" in c.text and "sha256" not in (updater.load_pending("app") or {})
    assert len(h.downloads) == 1


def test_tier4_asset_swapped_during_quarantine_is_blocked_and_restarts_the_clock(h):
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    update(h, tier4_client())
    swapped = NEW_IMAGE[:-1] + b"X"  # same size: only the content differs
    code, c = update(h, tier4_client(), now=T0 + timedelta(days=8), download=h.download(swapped))
    assert code == 1 and "CHANGED DURING QUARANTINE" in c.text and "updated" not in c.text
    assert manifest.load(path).version == "v1.0" and store.appimage_path("app").read_bytes() == FAKE_APPIMAGE
    p = updater.load_pending("app")
    assert p["first_seen"] == "2026-10-25T00:00:00Z" and p["sha256"] == hashlib.sha256(swapped).hexdigest()
    assert list(store.staging_root().iterdir()) == []


def test_a_restarted_quarantine_saves_its_clock_and_hash_in_one_write(h, monkeypatch):
    installed(h, client=FakeClient(release_=release(asset(sha=""))))
    update(h, tier4_client())
    first = updater.pending_path("app").read_text()
    writes = []
    monkeypatch.setattr(updater, "_write_pending", lambda name, data: writes.append(data) or (_ for _ in ()).throw(
        OSError("disk full")))
    swapped = NEW_IMAGE[:-1] + b"X"
    code, _c = update(h, tier4_client(), now=T0 + timedelta(days=8), download=h.download(swapped))
    assert code == 1 and len(writes) == 1 and writes[0]["sha256"] == hashlib.sha256(swapped).hexdigest()
    assert updater.pending_path("app").read_text() == first  # a failed write keeps the record that sees the change


def test_two_assets_of_a_release_without_digests_have_a_clock_each():
    rel = release2(sha="")
    other = github.Asset("App-2.0-aarch64.AppImage", rel.assets[0].size, "", rel.assets[0].url)
    assert updater.candidate_key(rel, rel.assets[0]) != updater.candidate_key(rel, other)


def test_each_app_of_a_batch_is_first_seen_when_it_is_checked(h):
    installed(h)
    h.add(source="o/Other", extra=("--name", "other"))
    times = iter([T0, T0 + timedelta(hours=2)])
    console = Script(["y"] * 10)
    args = cli.build_parser().parse_args(["update"])
    svc = Services(download=h.download(NEW_IMAGE), extract=h.extract, extract_ok=lambda: True)
    cli.cmd_update(args, FakeClient(release_=release2()), console, svc, now=lambda: next(times))
    assert updater.load_pending("app")["first_seen"] == "2026-10-17T00:00:00Z"
    assert updater.load_pending("other")["first_seen"] == "2026-10-17T02:00:00Z"


def test_a_new_pattern_reaches_the_installed_record(h):
    path = installed(h)
    code, _c = update(h, FakeClient(release_=release2()), days=0, extra=("--pattern", "App-*.AppImage"))
    assert code == 0 and manifest.load(path).asset_pattern == "App-*.AppImage" and manifest.load(path).version == "v2.0"


def test_a_new_pattern_without_digests_is_not_taken_for_the_installed_asset(h):
    # same tag and time as the installed release, another asset: only its bytes tell
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    rel = release(asset(sha=""), asset(name="App-1.0-aarch64.AppImage", sha="", size=len(NEW_IMAGE)))
    code, c = update(h, FakeClient(release_=rel), days=0, answers=("y", "y"),
                      extra=("--pattern", "App-1.0-aarch64.AppImage"))
    assert code == 0 and manifest.load(path).sha256 == NEW_SHA, c.text


def test_a_reselected_asset_stays_a_candidate_across_its_quarantine(h):
    # the pattern is saved on the first run; the runs after it must still tell the new asset from the installed one
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    rel = release(asset(sha=""), asset(name="App-1.0-aarch64.AppImage", sha="", size=len(NEW_IMAGE)))
    code, c = update(h, FakeClient(release_=rel), answers=("y",), extra=("--pattern", "App-1.0-aarch64.AppImage"))
    assert code == 0 and "can be installed from" in c.text
    code, c = update(h, FakeClient(release_=rel), answers=("y", "y"), now=T0 + timedelta(days=7))
    assert code == 0 and "up to date" not in c.text and manifest.load(path).sha256 == NEW_SHA


def test_a_new_pattern_does_not_install_an_older_release(h):
    path = installed(h, client=FakeClient(release_=release2(sha="")), download=h.download(NEW_IMAGE))  # v2.0 installed
    old = release(asset(sha=""), asset(name="App-1.0-aarch64.AppImage", sha=""))  # v1.0, published earlier
    _code, c = update(h, FakeClient(release_=old), days=0, answers=("y", "y"),
                      extra=("--pattern", "App-1.0-aarch64.AppImage"))
    assert "is older than the installed one" in c.text and manifest.load(path).version == "v2.0"


def test_a_new_pattern_without_digests_that_selects_the_same_bytes_is_current(h):
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    rel = release(asset(sha=""), asset(name="App-1.0-renamed.AppImage", sha=""))
    code, c = update(h, FakeClient(release_=rel), days=0, download=h.download(FAKE_APPIMAGE),
                     extra=("--pattern", "App-1.0-renamed.AppImage"))
    assert code == 0 and "the same content as the installed file" in c.text and manifest.load(path).sha256 == SHA


def test_tier4_unchanged_asset_installs_after_the_quarantine(h):
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    update(h, tier4_client())
    _code, c = update(h, tier4_client(), answers=("y", "y"), now=T0 + timedelta(days=7))
    assert "updated app" in c.text and manifest.load(path).sha256 == NEW_SHA


@pytest.mark.parametrize("bad", ['{"key": "k", "tag": "t", "first_seen": "2026-10-17T00:00:00Z", "sha256": "zz"}',
                                 '{"key": "k", "tag": "t", "first_seen": "2026-10-17T00:00:00Z", "extra": "x"}'])
def test_malformed_pending_is_ignored(h, bad):
    installed(h)
    updater.pending_path("app").write_text(bad)
    assert updater.load_pending("app") is None


# -- pasta is needed for network without network_host ------------------------------------------


@pytest.fixture
def no_pasta(monkeypatch):
    from appjail import jail
    monkeypatch.setattr(jail, "find_pasta", lambda: None)


def test_add_refuses_network_without_pasta_before_any_request(h, no_pasta):
    with pytest.raises(Abort, match="passt"):
        h.add(extra=("--allow", "network"))
    assert h.downloads == [] and not store.manifest_path("app").exists() and not store.app_dir("app").exists()


def test_add_with_network_host_or_without_network_needs_no_pasta(h, no_pasta):
    h.add(extra=("--allow", "network_host"))
    p = manifest.load(store.manifest_path("app")).permissions
    assert p.network and p.network_host
    h.add(extra=("--name", "offline"))


def test_perms_refuses_to_grant_network_without_pasta_but_not_other_changes(h, no_pasta):
    installed(h)
    with pytest.raises(Abort, match="passt"):
        perms(h, "--allow", "network")
    assert not manifest.load(store.manifest_path("app")).permissions.network
    perms(h, "--deny", "gpu")
    perms(h, "--allow", "network_host")
    assert manifest.load(store.manifest_path("app")).permissions.network_host
    perms(h, "--deny", "audio")  # an app already granted network_host is not blocked by other edits


@pytest.mark.parametrize("name", ["../x", "x/y", "A", ".hidden/.."])
def test_update_and_run_refuse_an_invalid_app_name_before_touching_any_path(h, name):
    from appjail import runner
    store.manifest_path("app").parent.mkdir(parents=True, exist_ok=True)
    h.add()
    (store.config_dir() / "x.toml").write_text(store.manifest_path("app").read_text())  # where ../x would resolve
    with pytest.raises(manifest.ManifestError, match="invalid app name"):
        update(h, None, app=name)
    with pytest.raises(manifest.ManifestError, match="invalid app name"):
        runner.prepare(name, say=lambda *_: None)


def test_an_unrecordable_release_keeps_the_old_install(h):
    path = installed(h)
    before = path.read_text()
    code, c = update(h, FakeClient(release_=release2(tag="v2\x07")), days=0)
    assert code == 1 and "app: cannot record this release: version is too long or contains control characters" in c.text
    assert path.read_text() == before and store.appimage_path("app").read_bytes() == FAKE_APPIMAGE
    assert list(store.staging_root().iterdir()) == []


def test_a_tier1_block_says_why_the_attestation_is_missing():
    m = SimpleNamespace(owner_id=7, evidence_tier=1)
    reasons = updater.blocks(m, SimpleNamespace(owner_id=7), SimpleNamespace(sha256="ab" * 32, base_tier=3),
                             attested=False)
    assert reasons == ["EVIDENCE DOWNGRADE: tier 1 → 3 (no build attestation for this asset on GitHub)"]


def test_a_tier1_candidate_without_a_digest_is_judged_on_its_downloaded_bytes():
    # GitHub gives no digest to look the attestation up by: that is not known missing, the download decides
    m = SimpleNamespace(owner_id=7, evidence_tier=1)
    assert updater.blocks(m, SimpleNamespace(owner_id=7), SimpleNamespace(sha256="", base_tier=4), attested=None) == []


def test_pattern_option_follows_a_renamed_asset_and_is_saved(h):
    path = installed(h)
    renamed = release2(name="App-2.0-linux-x64.AppImage")
    code, c = update(h, FakeClient(release_=renamed))
    assert code == 1 and "no asset in v2.0 matches" in c.text
    code, c = update(h, FakeClient(release_=renamed), extra=("--pattern", "App-*-linux-x64.AppImage"))
    assert code == 0 and "asset pattern is now App-*-linux-x64.AppImage" in c.text and "can be installed from" in c.text
    assert manifest.load(path).asset_pattern == "App-*-linux-x64.AppImage"


def test_a_pattern_that_selects_nothing_or_is_invalid_is_not_saved(h):
    path = installed(h)
    code, c = update(h, FakeClient(release_=release2()), extra=("--pattern", "Other-*"))
    assert code == 1 and "no asset in v2.0 matches 'Other-*'" in c.text
    code, c = update(h, FakeClient(release_=release2(name="x/App.AppImage")), extra=("--pattern", "x/*"))
    assert code == 1 and "cannot record this pattern" in c.text
    assert manifest.load(path).asset_pattern == "App-*-x86_64.AppImage"


@pytest.mark.parametrize("extra, message", [
    (("--pattern", "App-*"), "--pattern needs an app name"),
    (("--allow-private-redirects",), "--allow-private-redirects needs an app name"),
])
def test_new_update_options_need_an_app_name(h, extra, message):
    installed(h)
    with pytest.raises(Abort, match=message):
        update(h, FakeClient(release_=release2()), app=None, extra=extra)


def test_pattern_on_a_pinned_app_and_private_redirects_on_a_github_app_are_refused(h):
    installed(h)
    update(h, FakeClient(release_=release2()), extra=("--channel", "pinned"))
    code, c = update(h, FakeClient(release_=release2()), extra=("--pattern", "App-*"))
    assert code == 1 and "a pinned app is never updated" in c.text
    code, c = update(h, FakeClient(release_=release2()), extra=("--channel", "stable", "--allow-private-redirects"))
    assert code == 1 and "--allow-private-redirects applies to apps installed from a URL" in c.text


def test_add_and_perms_schemes(h):
    client = FakeClient()
    with pytest.raises(Abort, match="refused"):
        h.add(client=client, extra=("--scheme", "file"))
    assert client.calls == []
    path = installed(h, extra=("--scheme", "Gemini"))
    assert manifest.load(path).permissions.schemes == ("gemini",)

    def perms(*argv):
        c = Script()
        cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--yes", *argv]), c)
        return c

    c = perms("--add-scheme", "gopher")
    assert "+ gopher" in c.text and "gopher: link" in c.text
    assert manifest.load(path).permissions.schemes == ("gemini", "gopher")
    perms("--rm-scheme", "GEMINI")
    assert manifest.load(path).permissions.schemes == ("gopher",)
    with pytest.raises(Abort, match="not granted"):
        perms("--rm-scheme", "gemini")
    with pytest.raises(Abort, match="--add-scheme"):
        perms("--add-scheme", "bad scheme")


def test_a_quarantine_that_restarts_counts_from_when_the_change_was_seen(h, monkeypatch):
    """Not from the start of the command: a question left open for an hour is not an hour of quarantine."""
    installed(h, client=FakeClient(release_=release(asset(sha=""))))
    update(h, tier4_client())
    clock = [100.0]
    monkeypatch.setattr(services.time, "monotonic", lambda: clock[0])

    def slow(*args, **kw):
        clock[0] += 3600
        return h.download(NEW_IMAGE[:-1] + b"X")(*args, **kw)
    code, c = update(h, tier4_client(), now=T0 + timedelta(days=8), download=slow)
    assert code == 1 and "CHANGED DURING QUARANTINE" in c.text
    start = updater.parse_stamp(updater.load_pending("app")["first_seen"])
    assert start == (T0 + timedelta(days=8, hours=1)).replace(microsecond=0)


def test_a_variable_refused_by_a_later_appjail_can_be_seen_and_removed(h):
    """AT_SPI_BUS_ADDRESS and the like: an earlier appjail let `perms --set-env` save them."""
    path = installed(h)
    pinned = path.read_text()
    path.write_text(pinned + '\n[env]\nAT_SPI_BUS_ADDRESS = "unix:path=/x"\nGREETING = "hi"\n')
    with pytest.raises(manifest.ManifestError, match=r"AT_SPI_BUS_ADDRESS is refused.*perms app --rm-refused"):
        manifest.load(path)
    shown = perms(h).text
    assert "the app does not start with it" in shown and "AT_SPI_BUS_ADDRESS" in shown
    with pytest.raises(manifest.ManifestError, match="AT_SPI_BUS_ADDRESS is refused"):
        perms(h, "--allow", "gpu")  # nothing else is saved while it is there
    perms(h, "--rm-refused")
    assert manifest.load(path).env == (("GREETING", "hi"),)


@pytest.mark.parametrize("key,entries", [
    ("dirs", ("~/.ssh/", "~/.ssh/../.ssh", "--bad")), ("schemes", ("FILE", "file")), ("dbus_filter", ("--bad", "a b")),
    ("dbus_own", ("--bad",)), ("portal_interfaces", ("--bad",)), ("env", tuple(f"LD_{'X' * 57}{i:02}" for i in range(31)))])
def test_every_refused_entry_is_removed_however_it_is_spelled(h, key, entries):
    """Entries the other options cannot name: they would normalize them, or read them as options of their own."""
    path = installed(h)
    m = manifest.load(path)
    if key == "env":
        path.write_text(path.read_text() + "\n[env]\nFINE = \"1\"\n" + "".join(f'{n} = "x"\n' for n in entries))
    else:
        fine = {"dirs": "~/Documents", "schemes": "gemini", "dbus_filter": "org.example.Fine", "dbus_own": "org.example.Fine",
                "portal_interfaces": "Screenshot"}[key]
        p = dataclasses.replace(m.permissions, portals=True, **{key: (fine,)})
        manifest.dump(path, dataclasses.replace(m, permissions=p))
        text = path.read_text()
        assert text.count(f'"{fine}"') == 1
        path.write_text(text.replace(f'"{fine}"', ", ".join(f'"{v}"' for v in (*entries, fine))))
    assert {e for _, e, _ in manifest.refused(manifest.load(path, lenient=True))} == set(entries)
    perms(h, "--rm-refused", "--allow", "gpu")  # with another change in the same review
    m = manifest.load(path)
    assert m.permissions.gpu and (m.env == (("FINE", "1"),) if key == "env" else getattr(m.permissions, key) == (fine,))


def test_with_nothing_refused_the_option_changes_nothing(h):
    path = installed(h)
    before = path.read_text()
    assert "grants" in perms(h, "--rm-refused").text and path.read_text() == before


def test_a_release_with_the_installed_content_is_recorded(h):
    """Without a digest only the download tells: unless the release is recorded, each run would start over."""
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    rel = dataclasses.replace(release2(sha=""), assets=release(asset(sha="")).assets)
    code, c = update(h, FakeClient(release_=rel), days=0, download=h.download(FAKE_APPIMAGE))
    m = manifest.load(path)
    assert code == 0 and "the same content" in c.text and (m.version, m.published_at, m.sha256) == ("v2.0", rel.published_at, SHA)
    code, c = update(h, FakeClient(release_=rel), days=0, download=None)
    assert code == 0 and "up to date" in c.text and "candidate" not in c.text


def test_a_reselected_asset_replaced_while_it_waits_starts_a_new_quarantine(h):
    path = installed(h, client=FakeClient(release_=release(asset(sha=""))))
    name = "App-1.0-aarch64.AppImage"
    update(h, FakeClient(release_=release(asset(sha=""), asset(name=name, sha="", size=len(NEW_IMAGE)))), answers=("y",),
           extra=("--pattern", name))
    longer = NEW_IMAGE + b"X"
    rel = release(asset(sha=""), asset(name=name, sha="", size=len(longer)))
    late = T0 + timedelta(days=8)
    code, c = update(h, FakeClient(release_=rel), now=late, download=h.download(longer))
    assert code == 0 and "up to date" not in c.text and "can be installed from" in c.text
    assert updater.load_pending("app")["first_seen"] == updater.stamp(late) and manifest.load(path).sha256 == SHA


def test_the_pending_record_is_changed_under_the_lock_of_the_app(h, monkeypatch):
    installed(h)
    held, real = [], store.app_lock

    @contextlib.contextmanager
    def lock(name):
        with real(name):
            held.append(name)
            yield
            held.pop()
    monkeypatch.setattr(store, "app_lock", lock)

    def under_lock(change):
        def checked(*args):
            assert held == ["app"]
            return change(*args)
        return checked
    monkeypatch.setattr(updater, "_write_pending", under_lock(updater._write_pending))
    monkeypatch.setattr(updater, "_clear_pending", under_lock(updater._clear_pending))
    updater.note_seen("app", "k", "t", T0)
    updater.record_hash("app", "k", NEW_SHA)
    updater.restart("app", "k", "t", T0, NEW_SHA)
    updater.refresh_pending_validators("app", NEW_SHA, etag="e")
    assert updater.load_pending("app")["etag"] == "e"
    updater.clear_pending("app")
    assert updater.load_pending("app") is None and not held


def test_an_ignored_sigchld_does_not_hide_the_status_of_a_child():
    code = ("import signal, subprocess, sys; from appjail import cli\n"
            "signal.signal(signal.SIGCHLD, signal.SIG_IGN)\n"
            "cli.main(['version'])\n"
            "sys.exit(subprocess.run(['false']).returncode + 6)")
    src = str(Path(cli.__file__).resolve().parent.parent)
    assert subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": src}, timeout=30).returncode == 7
