# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from appjail import dbusproxy, grants, manifest, portal, runner, runtimejail
from appjail.errors import RunError
from appjail.manifest import Manifest, ManifestError, Permissions
from appjail.portal import bus_call as real_bus_call

from .helpers import (
    COMPOSITOR,
    build,
    integration,
    needs_pasta,
    needs_proxy,
    pairs,
    wait_for,
)

HERE = Path(__file__).parent / "portal"

# -- identity -----------------------------------------------------------------------------


@pytest.mark.parametrize("name,expected", [
    ("lagrange", "app.appjail.lagrange"),
    ("my-app", "app.appjail.my_happ"),
    ("my_app", "app.appjail.my_uapp"),
    ("a.b-c", "app.appjail.a.b_hc"),
    ("7zip", "app.appjail._7zip"),
    ("x7zip", "app.appjail.x7zip"),
    ("a..b", "app.appjail.a._e.b"),
    ("a.", "app.appjail.a._e"),
    ("a.1", "app.appjail.a._1"),
])
def test_app_id(name, expected):
    assert portal.app_id(name) == expected and portal.APP_ID_RE.fullmatch(expected)


@pytest.mark.parametrize("a,b", [("foo-bar", "foo_bar"), ("1app", "x1app"), ("a.b", "a..b"), ("a_h", "a-")])
def test_app_ids_of_different_names_differ(a, b):
    """Two apps sharing an id would share document grants and permission-store decisions."""
    assert portal.app_id(a) != portal.app_id(b)


def test_app_id_is_one_to_one_on_every_short_name():
    alphabet = "a1._-uhe"
    names = [""]
    for _ in range(4):
        names = [n + c for n in names for c in alphabet] + names
    valid = sorted({n for n in names if manifest.NAME_RE.fullmatch(n)})
    ids = [portal.app_id(n) for n in valid]
    assert len(set(ids)) == len(valid) and all(portal.APP_ID_RE.fullmatch(i) for i in ids)


def test_identity_file_is_minimal():
    text = portal.identity_file("app.appjail.x", "123")
    assert text.splitlines()[:2] == ["[Application]", "name=app.appjail.x"]
    assert "instance-id=123" in text and "network" not in text
    assert "shared=network;" in portal.identity_file("app.appjail.x", "123", network=True)
    assert "/home" not in text and "runtime" not in text.lower()


def test_instance_lifecycle(tmp_path):
    with portal.Instance(tmp_path, "app.appjail.x") as inst:
        assert inst.dir.parent == tmp_path / ".flatpak" and (inst.dir.stat().st_mode & 0o777) == 0o700
        assert f"instance-id={inst.id}" in inst.info.read_text()
        assert not (inst.dir / "bwrapinfo.json").exists()
        inst.child_started(4242)
        assert json.loads((inst.dir / "bwrapinfo.json").read_text()) == {"child-pid": 4242}
    assert not (tmp_path / ".flatpak").exists()


def test_instances_do_not_collide(tmp_path):
    with portal.Instance(tmp_path, "app.appjail.x") as a, portal.Instance(tmp_path, "app.appjail.x") as b:
        assert a.id != b.id and a.dir != b.dir


# -- policy -------------------------------------------------------------------------------


def test_no_portals_means_no_interfaces_and_no_rules():
    assert portal.interfaces(Permissions()) == () and portal.proxy_rules(Permissions()) == []


def test_safe_set_and_opt_ins():
    p = Permissions(portals=True)
    assert portal.interfaces(p) == grants.PORTAL_SAFE
    p = Permissions(portals=True, portal_interfaces=("OpenURI",))
    assert "OpenURI" in portal.interfaces(p) and "Screenshot" not in portal.interfaces(p)
    rules = portal.proxy_rules(p)
    assert "--call=org.freedesktop.portal.Desktop=org.freedesktop.portal.OpenURI.*@/org/freedesktop/portal/desktop" in rules
    assert not any("Flatpak" in r or "DynamicLauncher" in r or "Screenshot" in r for r in rules)
    assert "--talk=org.freedesktop.portal.Documents" in rules


@pytest.mark.parametrize("name", ["Flatpak", "DynamicLauncher", "Nonsense", "openuri", ""])
def test_never_and_unknown_interfaces_are_refused(name):
    with pytest.raises(ManifestError):
        grants.check_portal_interface(name)


def test_manifest_round_trip_and_consistency():
    m = Manifest("a", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1,
                 permissions=Permissions(portals=True, portal_interfaces=("OpenURI", "Screenshot")))
    assert manifest.loads(manifest.dumps(m)).permissions.portal_interfaces == ("OpenURI", "Screenshot")
    bad = Manifest("a", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1,
                   permissions=Permissions(portal_interfaces=("OpenURI",)))
    with pytest.raises(ManifestError, match="needs portals"):
        manifest.dumps(bad)
    text = manifest.dumps(m)
    with pytest.raises(ManifestError):
        manifest.loads(text.replace('"OpenURI"', '"Flatpak"'))
    with pytest.raises(ManifestError, match="needs portals"):
        manifest.loads(text.replace("portals = true", "portals = false"))


# -- proxy and jail arguments ---------------------------------------------------------------


def test_identity_is_bound_into_the_proxy_jail_only(sandbox, runtime, tmp_path):
    info = tmp_path / "info"
    info.write_text("x")
    perms = Permissions(portals=True)
    args = dbusproxy.proxy_args("/run/user/1/bus", tmp_path, perms, 7, identity=info)
    assert (str(info), "/.flatpak-info") in pairs(args, "--ro-bind")
    assert "--filter" in args and any(a.startswith("--call=org.freedesktop.portal.Desktop=") for a in args)
    app = runtimejail.runtime_args(**build(sandbox, runtime, portals=True), dbus_socket="/x/bus", portal_docs=sandbox)
    assert "/.flatpak-info" not in [a for a in app if isinstance(a, str)]
    assert (str(sandbox), f"/run/user/{os.getuid()}/doc") in pairs(app, "--bind")
    assert dict(pairs(app, "--setenv"))["GTK_USE_PORTAL"] == "1"


def test_portals_need_the_proxy_and_the_document_directory(sandbox, runtime):
    with pytest.raises(RunError, match="filtered bus socket"):
        runtimejail.runtime_args(**build(sandbox, runtime, portals=True))
    with pytest.raises(RunError, match="document portal"):
        runtimejail.runtime_args(**build(sandbox, runtime, portals=True), dbus_socket="/x/bus")


def test_status_and_block_fds_are_passed_to_bwrap(sandbox, runtime):
    args = runtimejail.runtime_args(**build(sandbox, runtime), status_fd=11, block_fd=12)
    assert args[args.index("--json-status-fd") + 1] == "11" and args[args.index("--block-fd") + 1] == "12"


def test_missing_document_portal_is_a_clear_error(tmp_path):
    with pytest.raises(RunError, match="document portal is not running"):
        portal.doc_dir(tmp_path, "app.appjail.x")


# -- the real portal (guest) -------------------------------------------------------------------

needs_portal = pytest.mark.skipif(
    not (Path("/usr/libexec/xdg-desktop-portal").exists() and Path("/usr/libexec/xdg-document-portal").exists()
         and shutil.which("fusermount3") and os.access("/dev/fuse", os.R_OK | os.W_OK)),
    reason="needs xdg-desktop-portal, its document portal and FUSE (run provision.sh)")


@pytest.fixture
def portal_stack(sandbox, runtime):
    """A private session bus with the real xdg-desktop-portal and document portal and a fake file chooser."""
    share = sandbox / "share"
    (share / "xdg-desktop-portal" / "portals").mkdir(parents=True)
    (share / "xdg-desktop-portal" / "portals" / "fake.portal").write_text(
        "[portal]\nDBusName=org.freedesktop.impl.portal.desktop.fake\n"
        "Interfaces=org.freedesktop.impl.portal.FileChooser;org.freedesktop.impl.portal.Access\nUseIn=fake\n")
    cfg = sandbox / "cfg"
    (cfg / "xdg-desktop-portal").mkdir(parents=True)
    (cfg / "xdg-desktop-portal" / "portals.conf").write_text("[preferred]\ndefault=fake\n")
    chosen = sandbox / "chosen.txt"
    chosen.write_text("hello from the host")
    log = sandbox / "backend.log"
    env = {"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(runtime), "XDG_DATA_DIRS": f"{share}:/usr/share",
           "XDG_CONFIG_HOME": str(cfg), "XDG_CURRENT_DESKTOP": "fake", "HOME": str(sandbox),
           "XDG_DATA_HOME": str(sandbox / "data")}
    daemon = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1",
                               f"--address=unix:path={runtime}/bus"], stdout=subprocess.PIPE, text=True, env=env)
    daemon.stdout.readline()
    env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime}/bus"
    backend = subprocess.Popen([sys.executable, str(HERE / "fake_backend.py"), str(log), str(chosen)],
                               stdout=subprocess.PIPE, text=True, env=env)
    assert backend.stdout.readline().strip() == "ready"
    yield env, log
    backend.terminate()
    backend.wait()
    daemon.terminate()
    daemon.wait()
    subprocess.run(["fusermount3", "-u", "-z", str(runtime / "doc")], capture_output=True)


def app_root(sandbox, runtime, perms):
    kw = build(sandbox, runtime, **perms)
    (kw["root"] / "AppRun").write_text("#!/usr/bin/python3\n" + (HERE / "client.py").read_text())
    (kw["root"] / "AppRun").chmod(0o755)
    return kw


@integration
@needs_proxy
@needs_portal
def test_file_chooser_through_the_real_portal(sandbox, runtime, portal_stack, monkeypatch, capfd):
    env, log = portal_stack
    perms = {"portals": True}
    kw = app_root(sandbox, runtime, perms)
    m = Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, permissions=Permissions(**perms))
    monkeypatch.setattr(runner, "prepare", lambda *a, **k: (m, kw["root"], kw["home"], kw["etc_dir"]))
    code = runner.launch("app", host_env=env | {"WAYLAND_DISPLAY": "wayland-test"}, **COMPOSITOR)
    out = capfd.readouterr()
    assert code == 0, out.err
    r = json.loads(out.out.strip().splitlines()[-1])
    assert log.read_text().split() == ["app.appjail.app"]  # the portal knew who called, from our identity only
    assert r["response"] == 0 and r["uris"][0].startswith(f"file://{runtime}/doc/")
    assert r["content"] == "hello from the host"  # read through the document-portal mount in the jail
    assert r["flatpak_info"] is False
    assert "AccessDenied" in r["OpenURI"]  # not in the safe set: the proxy refuses it
    assert "AccessDenied" in r["host_control"] and "ServiceUnknown" in r["Flatpak"]
    assert not (runtime / ".flatpak").exists()
    assert [p for p in runtime.iterdir() if p.name.startswith("appjail-")] == []


@integration
@needs_proxy
@needs_portal
def test_revoking_a_grant_made_through_the_real_portal(sandbox, runtime, portal_stack, monkeypatch, capfd):
    env, _log = portal_stack
    perms = {"portals": True}
    kw = app_root(sandbox, runtime, perms)
    m = Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, permissions=Permissions(**perms))
    monkeypatch.setattr(runner, "prepare", lambda *a, **k: (m, kw["root"], kw["home"], kw["etc_dir"]))
    assert runner.launch("app", host_env=env | {"WAYLAND_DISPLAY": "wayland-test"}, **COMPOSITOR) == 0
    capfd.readouterr()
    monkeypatch.setattr(portal, "bus_call", real_bus_call)
    app = portal.app_id("app")
    granted = portal.granted_documents(app, env)
    assert len(granted) == 1 and "read" in next(iter(granted.values()))
    doc = next(iter(granted))
    view = runtime / "doc" / "by-app" / app / doc
    assert view.is_dir()
    portal.revoke_documents(app, env, granted)
    assert portal.granted_documents(app, env) == {}
    assert not view.exists()  # the document portal stops showing the file at once


@integration
@needs_portal
def test_forgetting_an_apps_decisions_in_the_real_permission_store(portal_stack, monkeypatch):
    env, _ = portal_stack
    monkeypatch.setattr(portal, "bus_call", real_bus_call)
    app, other = portal.app_id("app"), portal.app_id("other")
    for table, entry, who, value in (("devices", "camera", app, "yes"), ("devices", "camera", other, "yes"),
                                     ("screenshot", "screenshot", app, "yes")):
        portal.store_call(env, "SetPermission", f"string:{table}", "boolean:true", f"string:{entry}", f"string:{who}",
                          f"array:string:{value}")
    removed = portal.forget_permissions(app, env)  # also lists every table this system never used: no error
    assert sorted(removed) == [("devices", "camera"), ("screenshot", "screenshot")]
    camera = portal.store_call(env, "Lookup", "string:devices", "string:camera")
    assert f'"{other}"' in camera and f'"{app}"' not in camera
    assert portal.forget_permissions(app, env) == []


@integration
@needs_proxy
@needs_portal
def test_opt_in_interface_reaches_the_portal(sandbox, runtime, portal_stack, monkeypatch, capfd):
    env, _ = portal_stack
    perms = {"portals": True, "portal_interfaces": ("OpenURI",)}
    kw = app_root(sandbox, runtime, perms)
    m = Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, permissions=Permissions(**perms))
    monkeypatch.setattr(runner, "prepare", lambda *a, **k: (m, kw["root"], kw["home"], kw["etc_dir"]))
    assert runner.launch("app", host_env=env | {"WAYLAND_DISPLAY": "wayland-test"}, **COMPOSITOR) == 0
    r = json.loads(capfd.readouterr().out.strip().splitlines()[-1])
    # The answer is the portal's own: this desktop has no backend for OpenURI, so the portal does not offer the interface. The
    # proxy would have answered AccessDenied.
    assert "UnknownMethod" in r["OpenURI"] and "No such interface" in r["OpenURI"], r["OpenURI"]


@integration
@needs_proxy
@needs_portal
@needs_pasta
@pytest.mark.parametrize("host_net", [False, True])
def test_portals_work_for_an_app_in_the_pasta_namespace(sandbox, runtime, portal_stack, monkeypatch, capfd, host_net):
    env, log = portal_stack
    perms = {"portals": True, "network": True, "network_host": host_net}  # without network_host the app runs behind pasta
    kw = app_root(sandbox, runtime, perms)
    m = Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, permissions=Permissions(**perms))
    monkeypatch.setattr(runner, "prepare", lambda *a, **k: (m, kw["root"], kw["home"], kw["etc_dir"]))
    code = runner.launch("app", host_env=env | {"WAYLAND_DISPLAY": "wayland-test"}, **COMPOSITOR)
    out = capfd.readouterr()
    assert code == 0, out.err
    r = json.loads(out.out.strip().splitlines()[-1])
    assert log.read_text().split() == ["app.appjail.app"] and r["response"] == 0
    assert [p for p in runtime.iterdir() if p.name.startswith("appjail-")] == []


def end_clients_of(bus):
    """End what this private bus started (the portals, their backends): processes whose environment names its address. The
    user's own portals have another one."""
    for entry in Path("/proc").iterdir():
        with contextlib.suppress(OSError):  # gone meanwhile, or another user's
            if entry.name.isdigit() and int(entry.name) != os.getpid() and entry.stat().st_uid == os.getuid() \
                    and f"DBUS_SESSION_BUS_ADDRESS={bus}".encode() in (entry / "environ").read_bytes().split(b"\0"):
                os.kill(int(entry.name), signal.SIGTERM)


@pytest.fixture
def gtk_portal_stack(sandbox, runtime):
    """A private session bus with the real portal frontend and the real GTK backend, which needs a display: headless weston."""
    wl = f"appjail-portal-{os.getpid()}"
    weston = subprocess.Popen(["weston", "--backend=headless", "--renderer=pixman", f"--socket={wl}"],
                              env={"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(runtime)},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_for(lambda: (runtime / wl).exists(), 5.0)
    cfg = sandbox / "cfg"
    (cfg / "xdg-desktop-portal").mkdir(parents=True)
    (cfg / "xdg-desktop-portal" / "portals.conf").write_text("[preferred]\ndefault=gtk\n")
    env = {"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(runtime), "XDG_CONFIG_HOME": str(cfg),
           "XDG_CURRENT_DESKTOP": "GNOME", "HOME": str(sandbox), "XDG_DATA_HOME": str(sandbox / "data"),
           "WAYLAND_DISPLAY": wl, "GDK_BACKEND": "wayland"}
    daemon = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1",
                               f"--address=unix:path={runtime}/bus"], stdout=subprocess.PIPE, text=True, env=env)
    daemon.stdout.readline()
    env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime}/bus"
    yield env
    daemon.terminate()
    daemon.wait()
    weston.terminate()
    weston.wait()
    subprocess.run(["fusermount3", "-u", "-z", str(runtime / "doc")], capture_output=True)
    end_clients_of(env["DBUS_SESSION_BUS_ADDRESS"])


@integration
@needs_proxy
@needs_portal
@pytest.mark.skipif(not Path("/usr/libexec/xdg-desktop-portal-gtk").exists() or not shutil.which("weston"),
                    reason="needs xdg-desktop-portal-gtk and weston (run provision.sh)")
def test_real_gtk_backend_answers_through_the_filtered_bus(sandbox, runtime, gtk_portal_stack, monkeypatch, capfd):
    env = gtk_portal_stack
    perms = {"portals": True}
    kw = build(sandbox, runtime, **perms)
    (kw["root"] / "AppRun").write_text("#!/usr/bin/python3\n" + (HERE / "client_real.py").read_text())
    (kw["root"] / "AppRun").chmod(0o755)
    m = Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, permissions=Permissions(**perms))
    monkeypatch.setattr(runner, "prepare", lambda *a, **k: (m, kw["root"], kw["home"], kw["etc_dir"]))
    code = runner.launch("app", host_env=env, say=lambda *_: None, **COMPOSITOR)
    out = capfd.readouterr()
    assert code == 0, out.err
    r = json.loads(out.out.strip().splitlines()[-1])
    assert "settings_error" not in r, r  # the GTK backend answered Settings from GSettings, through the proxy
    assert r["read_all"] == ["org.freedesktop.appearance"] and r["color_scheme"] in (0, 1, 2)
    assert "open_error" not in r, r
    assert r["request"].startswith("/org/freedesktop/portal/desktop/request/") and r["request"].endswith("/appjailreal")
