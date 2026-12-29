# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import pytest

from appjail import cli
from appjail.gui import argv

STATE = {"network": False, "network_host": False, "audio": True, "mic": False, "gpu": True, "camera": False, "portals": False, "userns": False, "linger": False,
         "audio_mode": "pipewire", "display": "wayland", "dirs": ("~/a", "~/b:rw"), "dbus_filter": (), "dbus_own": (), "portal_interfaces": ()}


def parses(command):
    return cli.build_parser().parse_args(command)


def test_add_github_defaults():
    command = argv.add_argv({"kind": "github", "source": " o/App "})
    assert command == ["add", "o/App"]
    parses(command)


def test_add_all_options_parse():
    form = {"kind": "github", "source": "o/App", "tag": "v1", "prerelease": True, "name": "app", "allow": ["audio", "network"],
            "display": "xwayland", "dirs": ["~/x:rw"], "dbus": ["org.a.B"], "desktop": True, "mime_all": True}
    command = argv.add_argv(form)
    assert [command[i + 1] for i, a in enumerate(command) if a == "--allow"] == ["audio", "network"]
    args = parses(command)
    assert (args.tag, args.display, args.dir, args.desktop, args.mime_all) == ("v1", "xwayland", ["~/x:rw"], True, True)


@pytest.mark.parametrize("kind,flag", [("url", "--url"), ("file", "--file")])
def test_add_image_sources(kind, flag):
    command = argv.add_argv({"kind": kind, "source": "X", "sha256": "ab", "max_size": "5", "tag": "ignored", "allow": ["audio"]})
    assert command[:3] == ["add", flag, "X"]
    assert "--tag" not in command and ("--max-size" in command) == (kind == "url")
    parses(command)


def test_perms_no_change_is_bare():
    assert argv.perms_argv("app", STATE, dict(STATE)) == ["perms", "app"]


def test_perms_changes_parse_and_never_say_yes():
    new = dict(STATE, network=True, audio=False, display="xwayland", dirs=("~/b:rw", "~/c"), dbus_filter=("org.a.B",))
    command = argv.perms_argv("app", STATE, new)
    assert "--yes" not in command
    args = parses(command)
    assert (args.allow, args.deny, args.display) == (["network"], ["audio"], "xwayland")
    assert (args.rm_dir, args.add_dir, args.add_dbus) == (["~/a"], ["~/c"], ["org.a.B"])


def test_perms_dir_mode_change_removes_then_adds():
    args = parses(argv.perms_argv("app", STATE, dict(STATE, dirs=("~/a:rw", "~/b:rw"))))
    assert (args.rm_dir, args.add_dir) == (["~/a"], ["~/a:rw"])


def test_perms_env_changes_set_and_unset():
    old = dict(STATE, env=("A=1", "B=2", "C=3"))
    command = argv.perms_argv("app", old, dict(old, env=("A=1", "B=changed", "D=x y")))
    assert "--yes" not in command
    args = parses(command)
    assert (args.set_env, args.unset_env) == (["B=changed", "D=x y"], ["C"])
    assert argv.perms_argv("app", old, dict(old)) == ["perms", "app"]
    assert parses(argv.perms_argv("app", STATE, dict(STATE, env=("A=1",)))).set_env == ["A=1"]


def test_add_target():
    assert argv.add_target("github:o/r") == ("github", "o/r")
    assert argv.add_target("url:https://x.example/a.AppImage") == ("url", "https://x.example/a.AppImage")
    assert argv.add_target("gitlab:gitlab.com/g/p") is None
    assert argv.add_target("codeberg:o/r") is None
    assert argv.add_target("") is None


def test_update():
    assert argv.update_argv("app", True, "pinned") == ["update", "app", "--prerelease", "--channel", "pinned"]


def test_update_options_parse():
    command = argv.update_argv("app", True, "pinned", " 3 ", "/x/y.AppImage", " ab ", True)
    args = parses(command)
    assert (args.quarantine, args.file, args.sha256, args.verify, args.channel) == (3, "/x/y.AppImage", "ab", True, "pinned")
    assert argv.update_argv("app", quarantine="") == ["update", "app"]


def test_run_desktop_portals_history_parse():
    assert parses(argv.run_argv("app", ["~/d:rw"], ["/f:rw"])).dir == ["~/d:rw"]
    assert parses(argv.run_argv("app")).file == []
    args = parses(argv.desktop_argv("app", ["text/plain"], False, True))
    assert (args.mime, args.rw, args.remove) == (["text/plain"], True, False)
    assert parses(argv.desktop_argv(prune=True)).prune
    assert parses(argv.desktop_argv("app", show=True)).show
    assert parses(argv.desktop_argv("app", remove=True)).remove
    assert parses(argv.portals_argv("app", ["1", "2"])).revoke == ["1", "2"]
    assert parses(argv.portals_argv("app", (), True)).revoke_all
    assert argv.history_argv() == ["history"]
    assert parses(argv.history_argv("app", 5)).limit == 5


def test_add_followup_offers_the_declared_types():
    assert argv.defers_menu_entry({"desktop": True, "mime": []})
    assert not argv.defers_menu_entry({"desktop": True, "mime": ["text/plain"]})
    assert not argv.defers_menu_entry({"desktop": True, "mime_all": True})
    assert not argv.defers_menu_entry({"desktop": False})
    assert argv.add_followup(["a"], ["a", "b"]) == ["desktop", "b"]
    assert argv.add_followup(["a"], ["a"]) is None
    assert argv.add_followup([], ["a", "b"]) is None
    assert argv.add_followup(["a"], ["a", "b"], rw=True) == ["desktop", "b", "--rw"]
    args = parses(argv.add_argv({"source": "o/App", "desktop": True, "mime": ["text/plain"], "rw": True}))
    assert args.rw and args.mime == ["text/plain"]


def test_rootful_display_size_reaches_the_argv():
    command = argv.add_argv({"kind": "github", "source": "o/App", "allow": ["audio", "gpu"],
                             "display": "xwayland-rootful", "display_size": "1024x768"})
    assert command[-4:] == ["--display", "xwayland-rootful", "--display-size", "1024x768"]
    assert parses(command).display_size == "1024x768"
    command = argv.perms_argv("app", STATE, dict(STATE, display="xwayland-rootful", display_size="1024x768"))
    assert command[-4:] == ["--display", "xwayland-rootful", "--display-size", "1024x768"]
    assert parses(command).display_size == "1024x768"
    assert "--display-size" not in argv.perms_argv("app", STATE, dict(STATE, display_size="1024x768"))


def test_audio_mode_and_mic_reach_the_argv():
    command = argv.add_argv({"kind": "github", "source": "o/App", "allow": ["audio", "mic"], "audio_mode": "pulse"})
    args = parses(command)
    assert args.audio_mode == "pulse" and args.allow == ["audio", "mic"]
    assert "--audio-mode" not in argv.add_argv({"kind": "github", "source": "o/App", "allow": ["audio"], "audio_mode": "pipewire"})
    command = argv.perms_argv("app", STATE, dict(STATE, mic=True, audio_mode="pulse"))
    assert command == ["perms", "app", "--allow", "mic", "--audio-mode", "pulse"]
    assert parses(command).audio_mode == "pulse"
    assert "--audio-mode" not in argv.perms_argv("app", STATE, dict(STATE))


def test_every_opt_in_portal_has_a_one_line_description():
    from appjail import grants
    assert list(grants.PORTAL_DESCRIPTIONS) == list(grants.PORTAL_OPT_IN)
    assert all(text and "\n" not in text for text in grants.PORTAL_DESCRIPTIONS.values())
    assert "Not the V4L2" in grants.PORTAL_DESCRIPTIONS["Camera"]


def test_add_passes_the_limits_the_form_holds():
    command = argv.add_argv({"kind": "github", "source": "o/App", "memory_max": " 2G ", "cpu_quota": "", "tasks_max": "512"})
    assert command == ["add", "o/App", "--memory-max", "2G", "--tasks-max", "512"]
    args = parses(command)
    assert (args.memory_max, args.cpu_quota, args.tasks_max) == ("2G", "", "512")
    assert "--memory-max" not in argv.add_argv({"kind": "github", "source": "o/App", "memory_max": ""})


def test_perms_sets_changes_and_removes_limits_and_leaves_alone_what_did_not_change():
    old = dict(STATE, memory_max="2G", cpu_quota="", tasks_max="64")
    assert argv.perms_argv("app", old, dict(old)) == ["perms", "app"]
    command = argv.perms_argv("app", old, dict(old, memory_max="4G", cpu_quota="150%", tasks_max=""))
    assert command == ["perms", "app", "--memory-max", "4G", "--cpu-quota", "150%", "--tasks-max", "infinity"]
    assert "--yes" not in command
    args = parses(command)
    assert (args.memory_max, args.cpu_quota, args.tasks_max) == ("4G", "150%", "infinity")
    # a state without the keys (an older caller) is the same as no limits
    assert argv.perms_argv("app", STATE, dict(STATE, tasks_max="")) == ["perms", "app"]


def test_the_options_that_widen_a_fetch_or_an_open_are_sent_only_where_they_apply():
    url = {"kind": "url", "source": "https://x.example/a.AppImage", "allow_private_redirects": True}
    assert "--allow-private-redirects" in argv.add_argv(url) and parses(argv.add_argv(url)).allow_private_redirects
    assert "--allow-private-redirects" not in argv.add_argv({**url, "kind": "github", "source": "o/a"})
    assert "--allow-private-redirects" not in argv.add_argv({**url, "allow_private_redirects": False})
    command = argv.update_argv("app", pattern=" *x86_64.AppImage ", allow_private_redirects=True)
    args = parses(command)
    assert (args.pattern, args.allow_private_redirects) == ("*x86_64.AppImage", True)
    assert argv.update_argv("app", pattern="") == ["update", "app"]


def test_index_commands_carry_the_commit_and_the_private_redirects_for_update_only():
    command = argv.index_argv("update", "appjail-db", " " + "a" * 40 + " ", True)
    assert command == ["index", "update", "appjail-db", "--commit", "a" * 40, "--allow-private-redirects"]
    args = parses(command)
    assert (args.commit, args.allow_private_redirects) == ("a" * 40, True)
    assert argv.index_argv("rollback", "x", "a" * 40, True) == ["index", "rollback", "x"]
    assert argv.index_argv("update") == ["index", "update"]
    assert parses(argv.index_add_argv("n", "--url", "https://x.example/c.json", True)).allow_private_redirects
    assert argv.index_add_argv("n", "--file", "/c.json", True) == ["index", "add", "n", "--file", "/c.json"]


def test_open_is_read_only_unless_asked():
    assert argv.open_argv("app", "/f/-x") == ["open", "app", "--", "/f/-x"]
    command = argv.open_argv("app", "/f/-x", True)
    assert command == ["open", "app", "--rw", "--", "/f/-x"] and parses(command).rw and parses(command).files == ["/f/-x"]


def test_env_goes_to_add():
    out = argv.add_argv({"source": "o/r", "env": ("A=1", "B=x y")})
    assert out == ["add", "o/r", "--env", "A=1", "--env", "B=x y"]
    assert parses(out).env == ["A=1", "B=x y"]


def test_schemes_go_to_add_and_to_perms():
    out = argv.add_argv({"source": "o/r", "schemes": ("gemini", "gopher")})
    assert [a for i, a in enumerate(out) if a == "--scheme" or out[i - 1] == "--scheme"] == ["--scheme", "gemini", "--scheme", "gopher"]
    parses(out)
    old = {**STATE, "schemes": ("gemini",)}
    new = {**STATE, "schemes": ("gopher",)}
    out = argv.perms_argv("app", old, new)
    assert out == ["perms", "app", "--rm-scheme", "gemini", "--add-scheme", "gopher"]
    parses(out)


def test_refused_entries_taken_out_in_the_window_go_by_their_own_option():
    old = {**STATE, "schemes": ("FILE", "gemini"), "dbus_filter": ("--bad",), "env": ("LD_PRELOAD=x", "A=1")}
    out = argv.perms_argv("app", old, {**old, "schemes": (), "dbus_filter": (), "env": ("A=1",)})
    assert out == ["perms", "app", "--rm-refused", "--rm-scheme", "gemini"]
    assert parses(out).rm_refused
    # one is kept: the command refuses to save it, and says so
    assert "--rm-refused" not in argv.perms_argv("app", old, {**old, "schemes": ("FILE",)})
