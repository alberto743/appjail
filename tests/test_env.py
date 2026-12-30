# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The manifest's [env] table: schema, policy, the jail's environment and `perms --set-env`."""

import pytest

from appjail import cli, grants, manifest, runtimejail, store
from appjail.console import Abort
from appjail.errors import RunError
from appjail.manifest import Manifest, ManifestError
from appjail.permargs import env_from_args

from .helpers import (
    FAKE_APPIMAGE,
    FakeClient,
    Script,
    UrlServer,
    build,
    install_file,
    install_url,
    release2,
    update,
)


def sample(**kw):
    return Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, **kw)


def perms(*argv, answers=("y",)):
    c = Script(answers)
    cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", *argv]), c)
    return c


def setenv(args):
    return {args[i + 1]: args[i + 2] for i, a in enumerate(args) if a == "--setenv"}


# -- manifest ----------------------------------------------------------------------------


def test_no_env_is_not_written_and_round_trips():
    assert "[env]" not in manifest.dumps(sample())
    assert manifest.loads(manifest.dumps(sample())).env == ()


def test_env_round_trips_sorted():
    m = sample(env=(("B_VAR", 'a "quoted" \\ value'), ("A_VAR", "1"), ("EMPTY", "")))
    text = manifest.dumps(m)
    assert text.index("A_VAR") < text.index("B_VAR")
    assert dict(manifest.loads(text).env) == dict(m.env)


@pytest.mark.parametrize("key", ["lower", "1X", "A-B", "", "A" * 65, "PATH", "HOME", "DISPLAY", "WAYLAND_DISPLAY", "GDK_BACKEND",
                                 "LD_PRELOAD", "LD_LIBRARY_PATH", "BASH_ENV", "ENV", "PYTHONPATH", "PERL5LIB", "NODE_OPTIONS",
                                 "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER", "PERLLIB", "RUBYOPT", "LUA_INIT", "GTK_MODULES",
                                 "GIO_EXTRA_MODULES", "QT_PLUGIN_PATH", "GST_PLUGIN_PATH_1_0", "VK_LAYER_PATH",
                                 "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "ELECTRON_RUN_AS_NODE", "__EGL_VENDOR_LIBRARY_FILENAMES"])
def test_refused_names(key):
    with pytest.raises(ManifestError):
        manifest.validate(sample(env=((key, "x"),)))


@pytest.mark.parametrize("value", ["x" * 1025, "a\nb", "a\x00b", "\x1b[31m", 5])
def test_refused_values(value):
    with pytest.raises(ManifestError):
        manifest.validate(sample(env=(("OK", value),)))


def test_too_many_entries_and_duplicates():
    many = tuple((f"V{i}", "1") for i in range(grants.ENV_MAX_ENTRIES + 1))
    with pytest.raises(ManifestError, match="more than"):
        manifest.validate(sample(env=many))
    with pytest.raises(ManifestError, match="unique"):
        manifest.validate(sample(env=(("A", "1"), ("A", "2"))))


def test_hand_edited_manifest_is_checked_and_env_must_be_a_table():
    good = manifest.dumps(sample(env=(("A", "1"),)))
    with pytest.raises(ManifestError, match="refused"):
        manifest.loads(good.replace('A = "1"', 'LD_PRELOAD = "/x"'))
    with pytest.raises(ManifestError, match="env"):
        manifest.loads(manifest.dumps(sample()) + 'env = "x"\n')
    with pytest.raises(ManifestError, match="string"):
        manifest.loads(good.replace('A = "1"', "A = 1"))


# -- the jail ----------------------------------------------------------------------------


def test_user_env_reaches_the_jail(sandbox, runtime):
    kw = build(sandbox, runtime)
    env = setenv(runtimejail.runtime_args(**kw, user_env=(("MYAPP_USE_WAYLAND", "1"),)))
    assert env["MYAPP_USE_WAYLAND"] == "1" and env["HOME"] == runtimejail.APP_HOME
    assert "MYAPP_USE_WAYLAND" not in setenv(runtimejail.runtime_args(**kw))


@pytest.mark.parametrize("display", sorted(manifest.DISPLAYS))
def test_every_name_appjail_sets_is_refused_in_env(sandbox, runtime, display):
    """ENV_REFUSED must name every variable the jail sets, whatever the permissions, or [env] could override one."""
    kw = build(sandbox, runtime, display=display, portals=True, dbus_filter=("org.example.App",), accessibility=True)
    kw["host_env"]["TZ"] = "UTC"
    args = runtimejail.runtime_args(**kw, dbus_socket=sandbox / "bus", portal_docs=sandbox / "doc",
                                    audio_sockets=(sandbox / "pw", sandbox / "pulse"), a11y_socket=sandbox / "a11y")
    assert "AT_SPI_BUS_ADDRESS" in setenv(args)
    assert set(setenv(args)) - set(grants.ENV_REFUSED) == set()


@pytest.mark.parametrize("key", ["HOME", "LD_PRELOAD", "GDK_BACKEND", "TZ"])
def test_the_jail_refuses_names_appjail_sets(sandbox, runtime, key):
    with pytest.raises((RunError, ManifestError)):
        runtimejail.runtime_args(**build(sandbox, runtime), user_env=((key, "x"),))


# -- perms -------------------------------------------------------------------------------


def saved():
    return manifest.load(store.manifest_path("app"))


def test_perms_set_and_unset_env(h):
    h.add()
    c = perms("--set-env", "MYAPP_USE_WAYLAND=1", "--set-env", "B=2")
    assert saved().env == (("B", "2"), ("MYAPP_USE_WAYLAND", "1"))
    assert "plain text" in c.text and "+ B=2" in c.text
    c = perms("--unset-env", "B")
    assert saved().env == (("MYAPP_USE_WAYLAND", "1"),)
    assert "MYAPP_USE_WAYLAND=1" in perms().text


def test_perms_refuses_bad_env(h):
    h.add()
    for argv in (["--set-env", "NOVALUE"], ["--set-env", "PATH=/x"], ["--unset-env", "NOPE"]):
        with pytest.raises(cli.Abort):
            perms(*argv)
    assert saved().env == ()


# -- add --env ---------------------------------------------------------------------------


def test_add_sets_env_and_says_it_is_in_clear_text(h):
    c = h.add(extra=("--env", "MYAPP_USE_WAYLAND=1", "--env", "B=2"))
    assert saved().env == (("B", "2"), ("MYAPP_USE_WAYLAND", "1"))
    assert "B=2, MYAPP_USE_WAYLAND=1" in c.text and "plain text" in c.text
    assert "plain text" not in h.add(source="o/Other", extra=("--name", "other")).text


@pytest.mark.parametrize("spec", ["NOVALUE", "PATH=/x", "LD_PRELOAD=/x.so", "lower=1"])
def test_add_refuses_bad_env_before_any_network_access(h, spec):
    client = FakeClient()
    with pytest.raises(cli.Abort, match="--env"):
        h.add(client=client, extra=("--env", spec))
    assert client.calls == []
    h.assert_nothing_installed()


def test_add_file_sets_env_and_refuses_a_bad_one(h, tmp_path):
    image = tmp_path / "App.AppImage"
    image.write_bytes(FAKE_APPIMAGE)
    with pytest.raises(cli.Abort, match="--env PATH"):
        install_file(h, image, "--env", "PATH=/x")
    h.assert_nothing_installed()
    install_file(h, image, "--env", "A=1")
    assert saved().env == (("A", "1"),)


def test_add_url_sets_env(h):
    install_url(h, UrlServer(), "--env", "A=2")
    assert saved().env == (("A", "2"),)


def test_env_survives_a_permission_change_and_an_update(h):
    h.add()
    perms("--set-env", "A=1")
    perms("--allow", "network", answers=("y", "y"))
    assert saved().env == (("A", "1"),)
    update(h, FakeClient(release_=release2()), days=0)
    assert saved().version == "v2.0" and saved().env == (("A", "1"),)


def test_as_many_entries_as_the_limit_are_accepted():
    manifest.validate(sample(env=tuple((f"V{i}", "1") for i in range(grants.ENV_MAX_ENTRIES))))


@pytest.mark.parametrize("env", [[("A", "1")], (("A",),), (("A", "1", "2"),), (["A", "1"],)])
def test_env_must_be_a_tuple_of_pairs(env):
    with pytest.raises(ManifestError, match="must be a table"):
        manifest.validate(sample(env=env))


def test_the_changes_name_what_was_added_changed_and_removed():
    from appjail.console import ARROW
    from appjail.permargs import env_changes
    lines = env_changes((("KEEP", "1"), ("MOVE", "a"), ("GONE", "x")), (("KEEP", "1"), ("MOVE", "b"), ("NEW", "2")))
    assert lines == [("env", "+ NEW=2"), ("env", f"MOVE: a {ARROW} b"), ("env", "- GONE")]
    assert env_changes((("A", "1"),), (("A", "1"),)) == []


def test_too_many_variables_are_refused_with_the_options():
    specs = [f"V{i}=x" for i in range(grants.ENV_MAX_ENTRIES + 1)]
    with pytest.raises(Abort, match="more than"):
        env_from_args((), specs, (), flag="--env")
    assert len(env_from_args((), specs[1:], (), flag="--env")) == grants.ENV_MAX_ENTRIES
