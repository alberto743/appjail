# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import dataclasses

import pytest

from appjail import cli, manifest, portal, store
from appjail.cli import Abort
from appjail.errors import RunError

from .helpers import Script, installed

APP = "app.appjail.app"


class FakeStore:
    """Answers like `dbus-send --print-reply` for the PermissionStore (any table) and the document portal's revoke."""

    def __init__(self, docs, tables=None):
        self.tables = {"documents": {d: dict(a) for d, a in docs.items()}}
        self.tables |= {t: {i: dict(a) for i, a in ids.items()} for t, ids in (tables or {}).items()}
        self.docs, self.calls = self.tables["documents"], []

    def __call__(self, host_env, dest, path, member, *args, timeout=10.0):
        method = member.rsplit(".", 1)[1]
        values = [a.removeprefix("string:") for a in args]
        self.calls.append((method, *args))
        if method == "List":
            ids = "".join(f'      string "{d}"\n' for d in self.tables.get(values[0], {}))
            return f"method return time=1 sender=:1.1 -> destination=:1.2 serial=3 reply_serial=2\n   array [\n{ids}   ]\n"
        if method == "Lookup":
            entries = "".join(f'      dict entry(\n         string "{a}"\n         array [\n'
                              + "".join(f'            string "{p}"\n' for p in perms) + "         ]\n      )\n"
                              for a, perms in self.tables[values[0]][values[1]].items())
            return f"method return\n   array [\n{entries}   ]\n   variant       byte 0\n"
        if method == "DeletePermission":
            self.tables[values[0]][values[1]].pop(values[2])
            return "method return\n"
        if method == "RevokePermissions":
            assert args[2] == "array:string:read,write,grant-permissions,delete"
            self.docs[values[0]].pop(values[1])
            return "method return\n"
        raise AssertionError(method)


@pytest.fixture
def docs(monkeypatch):
    fake = FakeStore({"aaa": {APP: ["read"], "app.appjail.other": ["read"]},
                      "bbb": {APP: ["read", "write"]}, "ccc": {"app.appjail.other": ["read"]}})
    monkeypatch.setattr(portal, "bus_call", fake)
    return fake


def run(*argv, answers=()):
    c = Script(answers)
    cli.cmd_portals(cli.build_parser().parse_args(["portals", "app", *argv]), c, host_env={})
    return c


def test_lists_only_this_apps_grants(h, docs):
    installed(h)
    text = run().text
    assert "2 document grant(s)" in text and "aaa  read" in text and "bbb  read, write" in text and "ACCESS" in text
    assert "ccc" not in text


def test_revoke_one_leaves_other_apps_and_documents(h, docs):
    installed(h)
    run("--revoke", "aaa", answers=["y"])
    assert docs.docs["aaa"] == {"app.appjail.other": ["read"]} and docs.docs["bbb"] == {APP: ["read", "write"]}


def test_revoke_all_and_cancel(h, docs):
    installed(h)
    with pytest.raises(Abort):
        run("--revoke-all", answers=["n"])
    assert APP in docs.docs["aaa"]
    run("--revoke-all", "--yes")
    assert all(APP not in apps for apps in docs.docs.values()) and "ccc" in docs.docs


def test_revoking_a_document_without_a_grant_is_refused(h, docs):
    installed(h)
    with pytest.raises(Abort, match="no grant on document 'ccc'"):
        run("--revoke", "ccc", "--yes")


def test_an_invalid_app_name_is_refused(h):
    with pytest.raises(manifest.ManifestError, match="invalid app name"):
        cli.cmd_portals(cli.build_parser().parse_args(["portals", "../x"]), Script(), host_env={})


def test_the_grants_of_a_removed_app_can_be_listed_and_revoked(h, docs):
    c = run()  # no app of that name: what a remove whose cleanup failed leaves behind
    assert "no app named 'app' is installed" in c.text and "2 document grant(s)" in c.text
    run("--revoke-all", answers=["y"])
    assert all(APP not in apps for apps in docs.docs.values())


def test_revoke_all_for_a_removed_app_also_forgets_its_remembered_decisions(h, monkeypatch):
    fake = FakeStore({}, {"devices": {"camera": {APP: ["yes"], "app.appjail.other": ["yes"]}}})
    monkeypatch.setattr(portal, "bus_call", fake)
    c = run("--revoke-all", answers=["y"])  # no document left: the decisions are what a failed remove left
    assert "forgets the portal decisions remembered" in c.text and "forgot the remembered decisions" in c.text
    assert fake.tables["devices"] == {"camera": {"app.appjail.other": ["yes"]}}


def test_revoke_all_for_a_removed_app_leaves_an_app_added_meanwhile_alone(h, docs, monkeypatch):
    def add_then_confirm(*_a, **_k):
        installed(h)  # an app added under the name while the question was shown: it shares the portal id
        return True
    c = Script()
    monkeypatch.setattr(c, "confirm", add_then_confirm)
    with pytest.raises(Abort, match="was added meanwhile; nothing was revoked"):
        cli.cmd_portals(cli.build_parser().parse_args(["portals", "app", "--revoke-all"]), c, host_env={})
    assert docs.docs["bbb"] == {APP: ["read", "write"]}


def test_remove_tells_a_failed_cleanup_also_for_an_app_without_portals(h, monkeypatch):
    monkeypatch.setattr(portal, "revoke_documents", lambda *a: (_ for _ in ()).throw(RunError("document portal down")))
    monkeypatch.setattr(portal, "granted_documents", lambda *a: {})
    monkeypatch.setattr(portal, "forget_permissions", lambda *a: None)
    installed(h)  # portals = false now; it may have had them before
    c = Script()
    cli.cmd_remove(cli.build_parser().parse_args(["remove", "app", "--yes"]), c)
    assert "document-portal grants were not revoked (document portal down)" in c.text


def test_an_unreachable_store(h):
    installed(h)
    with pytest.raises(Abort, match="no permission store"):
        run()


def test_remove_tries_each_cleanup_step_and_says_which_failed(h, monkeypatch):
    fake = FakeStore({}, {"devices": {"camera": {APP: ["yes"]}}})
    monkeypatch.setattr(portal, "bus_call", fake)
    monkeypatch.setattr(portal, "revoke_documents", lambda *a: (_ for _ in ()).throw(RunError("document portal down")))
    path = installed(h)
    m = manifest.load(path)
    manifest.dump(path, dataclasses.replace(m, permissions=dataclasses.replace(m.permissions, portals=True)))
    c = Script()
    cli.cmd_remove(cli.build_parser().parse_args(["remove", "app", "--yes"]), c)
    assert fake.tables["devices"] == {"camera": {}}  # the second step ran although the first failed
    assert "document-portal grants were not revoked (document portal down)" in c.text
    assert "appjail portals app --revoke-all" in c.text and not path.exists()


def test_remove_revokes_the_grants(h, docs):
    installed(h)
    cli.cmd_remove(cli.build_parser().parse_args(["remove", "app", "--yes"]), Script())
    assert all(APP not in apps for apps in docs.docs.values()) and not store.manifest_path("app").exists()


def test_remove_forgets_the_apps_other_portal_decisions(h, monkeypatch):
    """A later app with the same name must not inherit camera, location or screenshot decisions."""
    fake = FakeStore({}, {"devices": {"camera": {APP: ["yes"], "app.appjail.other": ["yes"]}, "microphone": {APP: ["no"]}},
                          "screenshot": {"screenshot": {APP: ["yes"]}},
                          "desktop-used-apps": {"image/png": {APP: ["org.x.Viewer", "3", "3"]}},
                          "not-a-portal-table": {"x": {APP: ["yes"]}}})
    monkeypatch.setattr(portal, "bus_call", fake)
    installed(h)
    cli.cmd_remove(cli.build_parser().parse_args(["remove", "app", "--yes"]), Script())
    assert fake.tables["devices"] == {"camera": {"app.appjail.other": ["yes"]}, "microphone": {}}
    assert fake.tables["screenshot"] == {"screenshot": {}} and fake.tables["desktop-used-apps"] == {"image/png": {}}
    assert fake.tables["not-a-portal-table"] == {"x": {APP: ["yes"]}}  # only the portal's own tables are touched
    assert {c[1] for c in fake.calls if c[0] == "List"} >= {f"string:{t}" for t in portal.STORE_TABLES}


def test_app_ids_of_colliding_names_now_see_only_their_own_grants(h, monkeypatch):
    """foo-bar and foo_bar used to share one id, and so each other's documents."""
    fake = FakeStore({"aaa": {portal.app_id("foo-bar"): ["read"]}})
    monkeypatch.setattr(portal, "bus_call", fake)
    assert portal.granted_documents(portal.app_id("foo_bar"), {}) == {}
    assert portal.granted_documents(portal.app_id("foo-bar"), {}) == {"aaa": ["read"]}
