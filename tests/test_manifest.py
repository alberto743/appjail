# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0


import pytest

from appjail import grants, manifest, runtimejail
from appjail.manifest import Manifest, ManifestError, Permissions

SHA = "a" * 64

GOOD = f"""
schema = 1
name = "gh"
source = "github:cli/cli"
asset_pattern = "*linux_amd64.tar.gz"
version = "v2.102.0"
sha256 = "{SHA}"
evidence_tier = 3
published_at = "2026-09-30T02:40:02Z"
owner_id = 59704711

[permissions]
network = true
audio = false
gpu = true
display = "wayland"
dbus_filter = ["org.freedesktop.Notifications"]
portals = false
dirs = ["~/Downloads:rw", "/mnt/data"]
"""


def make(**kw):
    base = {"name": "gh", "source": "github:cli/cli", "asset_pattern": "*.AppImage", "version": "v1",
                "sha256": SHA, "evidence_tier": 4, "published_at": "2026-09-30T02:40:02Z", "owner_id": 59704711}
    base.update(kw)
    return Manifest(**base)


# -- parsing -------------------------------------------------------------------------


def test_good_manifest():
    m = manifest.loads(GOOD)
    assert m.source == "github:cli/cli"
    assert m.evidence_tier == 3
    assert m.owner_id == 59704711
    assert m.permissions.network is True
    assert m.permissions.dirs == ("~/Downloads:rw", "/mnt/data")


def test_permissions_default_to_deny():
    p = manifest.loads(GOOD.split("[permissions]")[0]).permissions
    assert p == Permissions()
    assert not (p.network or p.audio or p.gpu or p.portals)


def test_unknown_top_key():
    with pytest.raises(ManifestError, match="unknown key"):
        manifest.loads(GOOD.replace('name = "gh"', 'name = "gh"\nurl = "http://x"'))


def test_unknown_permission_key():
    with pytest.raises(ManifestError, match="unknown key"):
        manifest.loads(GOOD + "shell = true\n")


def test_missing_key():
    with pytest.raises(ManifestError, match="missing"):
        manifest.loads(GOOD.replace(f'sha256 = "{SHA}"\n', ""))


def test_wrong_schema():
    with pytest.raises(ManifestError, match="schema"):
        manifest.loads(GOOD.replace("schema = 1", "schema = 2"))


def test_bad_toml():
    with pytest.raises(ManifestError, match="invalid TOML"):
        manifest.loads("schema = [")


@pytest.mark.parametrize("field,value", [
    *[("name", v) for v in ["", "Upper", "-x", "a/b", "a" * 65, "x\ny"]],
    *[("source", v) for v in ["cli", "cli/cli", "github:a/b/c", "github:a b/c", "github:../x", "github:a/..",
                              "github:a/.", "github:.a/b", "github:-a/b", "https://github.com/a/b",
                              "gitlab:a/b", "github:", "url:http://example.org/a.AppImage",
                              "url:https://user:pw@example.org/a", "url:https://example.org/a#frag",
                              "url:https://example.org/a b", "url:https:///a", "url:ftp://example.org/a"]],
    *[("sha256", v) for v in ["A" * 64, "a" * 63, "g" * 64, "sha256:" + "a" * 64]],
    *[("evidence_tier", v) for v in [0, 6, True, "3", 3.0]],
    *[("published_at", v) for v in ["2026-09-30", "2026-13-30T02:40:02Z", "2026-09-30T02:40:02+00:00"]],
    *[("asset_pattern", v) for v in ["", "a/b", "a\x00b"]],
    *[("version", v) for v in ["", "v" * 129, "v\n1"]],
    *[("owner_id", v) for v in [0, -1, True, "5", 1.5]],
])
def test_bad_values_rejected(field, value):
    base = make_url if str(value).startswith("url:") else make  # only the value under test is wrong
    with pytest.raises(ManifestError):
        manifest.validate(base(**{field: value}))


@pytest.mark.parametrize("src", ["github:cli/cli", "github:ivan-hc/AM", "github:a/b.c_d-e", "github:a/.github"])
def test_valid_sources(src):
    manifest.validate(make(source=src))


FP = manifest.Fingerprint(size=1234, chunks="c" * 64, etag='"abc"', last_modified="Tue, 20 Oct 2026 08:00:00 GMT")


def make_url(**kw):
    base = {"source": "url:https://example.org/dl/App-x86_64.AppImage", "asset_pattern": None, "owner_id": None, "evidence_tier": 5,
            "fingerprint": FP}
    base.update(kw)
    return make(**base)


def make_file(**kw):
    base = {"source": "file:My App.AppImage", "asset_pattern": None, "owner_id": None, "evidence_tier": 5}
    base.update(kw)
    return make(**base)


@pytest.mark.parametrize("m", [make_url(), make_url(evidence_tier=4), make_file(), make_file(evidence_tier=4),
                               make_url(fingerprint=manifest.Fingerprint(size=1, chunks="a" * 64))])
def test_url_and_file_sources_round_trip(m):
    assert manifest.loads(manifest.dumps(m)) == m
    assert (m.kind, m.target) == tuple(m.source.split(":", 1))


def test_url_manifest_text():
    text = manifest.dumps(make_url())
    assert 'source = "url:https://example.org/dl/App-x86_64.AppImage"' in text
    assert "asset_pattern" not in text and "owner_id" not in text
    assert 'fingerprint = { size = 1234, chunks = "' + "c" * 64 + '", etag = "\\"abc\\"", last_modified = ' in text


@pytest.mark.parametrize("bad", [
    make_url(evidence_tier=3), make_file(evidence_tier=1), make_file(evidence_tier=3),
    make_url(asset_pattern="*"), make_file(asset_pattern="*"), make_url(owner_id=5), make_file(owner_id=5),
    make_file(fingerprint=FP), make(fingerprint=FP),
    make_file(source="file:a/b"), make_file(source="file:.."), make_file(source="file:"),
    make_url(fingerprint=manifest.Fingerprint(size=0, chunks="c" * 64)),
    make_url(fingerprint=manifest.Fingerprint(size=5, chunks="zz")),
    make(asset_pattern=None), make(owner_id=None),
])
def test_kind_rules(bad):
    with pytest.raises(ManifestError):
        manifest.validate(bad)


def test_github_needs_an_asset_pattern_in_the_file():
    text = manifest.dumps(make()).replace('asset_pattern = "*.AppImage"\n', "")
    with pytest.raises(ManifestError, match="asset_pattern"):
        manifest.loads(text)


def test_fingerprint_table_is_strict():
    text = manifest.dumps(make_url())
    with pytest.raises(ManifestError):
        manifest.loads(text.replace("size = 1234, ", "size = 1234, extra = 1, "))
    with pytest.raises(ManifestError):
        manifest.loads(text.replace("size = 1234, ", ""))


@pytest.mark.parametrize("perms", [
    Permissions(network="yes"),
    Permissions(network_host=True),
    Permissions(display="x11"),
    Permissions(display="xwayland-rootful", display_size="100x100"),
    Permissions(display_size="1280*800"),
    Permissions(display_size="99999x800"),
    Permissions(display_size=""),
    Permissions(dbus_filter=("notaname",)),
    Permissions(dirs=("relative/path",)),
    Permissions(dirs=("/",)),
    Permissions(dirs=("~/",)),
    Permissions(dirs=("~/a/../../etc",)),
    Permissions(dirs=("~/a:wx",)),
    Permissions(dirs=("~/a\nb",)),
    Permissions(dirs=("/etc",)),
    Permissions(dirs=("/run/user/1000",)),
    Permissions(dirs=("/usr/share/fonts",)),
    Permissions(dirs=("/tmp",)),
    Permissions(dirs=("/tmp:rw",)),
    Permissions(dirs=("/tmp/.X11-unix",)),
    Permissions(dirs=("/tmp/tmux-1000",)),
    Permissions(dirs=("/var/tmp/work:rw",)),
    Permissions(dirs=("~/.ssh",)),
    Permissions(dirs=("~/.gnupg/private-keys-v1.d",)),
    Permissions(dirs=("~/.config",)),
    Permissions(dirs=("~/.local/bin:rw",)),
    Permissions(dirs=("~/.config/autostart:rw",)),
    Permissions(dirs=("~/.local/share/applications:rw",)),
])
def test_bad_permissions_rejected(perms):
    with pytest.raises(ManifestError):
        manifest.validate(make(permissions=perms))


def test_permission_types_from_toml():
    with pytest.raises(ManifestError):
        manifest.loads(GOOD.replace("network = true", 'network = "true"'))
    with pytest.raises(ManifestError):
        manifest.loads(GOOD.replace('dirs = ["~/Downloads:rw", "/mnt/data"]', "dirs = 5"))


# -- writing -------------------------------------------------------------------------


def test_round_trip():
    m = manifest.loads(GOOD)
    assert manifest.loads(manifest.dumps(m)) == m


def test_rootful_display_size_round_trips_and_default_is_not_written():
    m = make(permissions=Permissions(display="xwayland-rootful", display_size="1024x768"))
    assert manifest.loads(manifest.dumps(m)) == m
    assert "display_size" in manifest.dumps(m) and "display_size" not in manifest.dumps(make())


def test_dumps_is_deterministic():
    m = make(permissions=Permissions(audio=True, dirs=("~/x:rw",)))
    assert manifest.dumps(m) == manifest.dumps(manifest.loads(manifest.dumps(m)))


def test_a_github_app_needs_its_owner_id():
    with pytest.raises(ManifestError, match="missing key.*owner_id"):
        manifest.loads(GOOD.replace("owner_id = 59704711\n", ""))
    assert manifest.loads(manifest.dumps(make(owner_id=7))).owner_id == 7


def test_quoting():
    m = make(asset_pattern='a"b\\c*.AppImage', version="v1 ü")
    assert manifest.loads(manifest.dumps(m)) == m


def test_dumps_refuses_invalid():
    with pytest.raises(ManifestError):
        manifest.dumps(make(sha256="zz"))


def test_a_manifest_that_is_not_utf8_is_a_manifest_error(tmp_path):
    """Like any other broken manifest: the list, the window and every command handle ManifestError, not UnicodeError."""
    path = tmp_path / "gh.toml"
    path.write_bytes(b'name = "gh"\ndescription = "\xff"\n')
    with pytest.raises(ManifestError, match="not valid UTF-8"):
        manifest.load(path)


def test_dump_and_load_are_atomic(tmp_path):
    path = tmp_path / "sub" / "gh.toml"
    m = make()
    manifest.dump(path, m)
    assert manifest.load(path) == m
    assert [p.name for p in path.parent.iterdir()] == ["gh.toml"]


# -- --dir helpers -----------------------------------------------------------------------


@pytest.mark.parametrize("spec,expected", [
    ("/home/u/Docs", "~/Docs"),
    ("/home/u/Docs:rw", "~/Docs:rw"),
    ("/home/u/Docs:ro", "~/Docs"),
    ("~/Docs", "~/Docs"),
    ("Docs", "~/work/Docs"),
    ("/mnt/data:rw", "/mnt/data:rw"),
])
def test_normalize_dir(spec, expected):
    assert grants.normalize_dir(spec, "/home/u", "/home/u/work") == expected


@pytest.mark.parametrize("spec", ["/", "~/", "/home/u", "..", "~/..", "", ":rw", "/a\nb", "/home", "../x/", "/home/u/Docs/../Music"])
def test_normalize_dir_rejects_broad_or_odd_paths(spec):
    with pytest.raises(ManifestError):
        grants.normalize_dir(spec, "/home/u", "/home/u/work")


def test_merge_dirs_read_write_wins_and_order_is_kept():
    assert grants.merge_dirs(("~/A", "~/B:rw"), ("~/A:rw", "~/B", "~/C")) == ("~/A:rw", "~/B:rw", "~/C")
    assert grants.merge_dirs((), ()) == ()


@pytest.mark.parametrize("path,mode,refused", [
    ("~/.local/bin", "", False),  # reading binaries is not an escape
    ("~/.local/bin", "rw", True),
    ("~/.config/myapp", "rw", False),
    ("~/.config/autostart/x", "rw", True),
    # a directory that holds a startup file is as dangerous as the file: git reads ~/.config/git/config
    ("~/.config/git", "rw", True),
    ("~/.config/git", "", False),
    ("~/.config/git/other", "rw", False),
    # more places a host program reads code or commands from
    ("~/.cargo/bin", "rw", True),
    ("~/.cargo/bin", "", False),
    ("~/.vim", "rw", True),
    ("~/.vim/colors", "rw", True),
    ("~/.emacs.d", "rw", True),
    ("~/.config/tmux", "rw", True),
    ("~/.tmux.conf", "rw", True),
    ("~/.emacs", "rw", True),
    ("~/.inputrc", "rw", True),
    ("~/.tmux.conf", "", False),
    ("~/.local/lib", "", False),
    ("~/.local/lib/python3.13/site-packages", "rw", True),  # a .pth there runs in every host Python
    ("~/.local/share/thumbnailers", "rw", True),
    ("~/.local/share/kio/servicemenus", "rw", True),
    ("~/.local/share/kservices5/ServiceMenus", "rw", True),
    ("~/.local/share/nautilus/scripts", "rw", True),
    ("~/.local/share/nemo/actions", "rw", True),
    ("~/.local/share/nemo/scripts", "rw", True),
    ("~/.local/share/nautilus", "rw", True),  # holds the scripts directory
    ("~/.local/share/myapp", "rw", False),
    ("~/.local/share/icons", "", False),
    ("~/.local/share/icons/hicolor", "rw", True),  # decoded by the desktop, cached by gtk-update-icon-cache
    ("~/.icons", "rw", True),
    ("~/.config/gtk-3.0", "", False),  # sharing the look read-only is fine
    ("~/.config/gtk-3.0", "rw", True),  # gtk.css applies to every GTK app of the user
    ("~/.config/gtk-4.0/gtk.css", "rw", True),
    ("~/.local/share/themes", "", False),
    ("~/.local/share/themes/MyTheme", "rw", True),
    ("~/.themes", "rw", True),
    ("~/.config/fontconfig", "rw", True),
    ("~/.local/share/fonts", "", False),
    ("~/.local/share/fonts", "rw", True),  # parsed by the host's font loaders
    ("~/.fonts", "rw", True),
    ("~/.gtkrc-2.0", "rw", True),
    ("~/.config/kdeglobals", "rw", True),
    ("~/.config/kdeglobals", "", False),
    ("~/.config/qt6ct", "rw", True),
    ("~/.config/gtk-30", "rw", False),  # a prefix of a rule is not the rule
    ("~/.ssh", "", True),
    ("~/Documents", "rw", False),
    ("/mnt/data", "rw", False),
    ("/dev/dri", "", True),
    ("~/.bash_history", "", True),
    ("~/.git-credentials", "", True),
    ("~/.pki/nssdb", "", True),
    ("~/.mozilla/firefox", "", True),
    ("~/.config/google-chrome/Default", "", True),
    ("~/.thunderbird", "", True),
    ("~/.var/app/org.x.App", "", True),
    ("~/Vault/pass.KDBX", "", True),
    ("~/.npmrc", "", True),  # registry tokens
    ("~/.pypirc", "", True),
    ("~/.cargo/credentials.toml", "", True),
    ("~/.cargo", "", True),  # contains the credentials file
    ("~/.cargo/registry", "", False),
    ("~/.m2", "", True),
    ("~/.m2/repository", "", False),
    ("~/.gradle", "", True),
    ("~/.config/rclone", "", True),
    ("~/.config/rclone/rclone.conf", "", True),
    ("~/.azure", "", True),
    ("~/.oci", "", True),
    ("~/.terraform.d", "", True),
    ("~/.config/keepassxc", "", True),
    ("~/.local/share/keepassxc", "", True),
    ("~/.config/op", "", True),
    ("~/.config/Signal", "", True),
    ("~/.configuration", "", False),  # prefix of a rule is not the rule
    ("~/.varnish", "", False),
])
def test_sensitive_reason(path, mode, refused):
    assert bool(grants.sensitive_reason(path, mode)) is refused


@pytest.mark.parametrize("path,refused", [("/tmp", True), ("/tmp/x/y", True), ("/var/tmp", True), ("/tmpfiles", False),
                                          ("/var/tmpl", False), ("/mnt/tmp", False), ("~/tmp", False)])
def test_directory_reason_refuses_the_shared_temp_dirs(path, refused):
    assert bool(grants.directory_reason(path, "")) is refused
    assert grants.sensitive_reason(path, "") is None  # single files there are fine


@pytest.mark.parametrize("path, user, refused", [
    ("/run/media/alice/PHOTOS", "alice", False),  # udisks' mount point of the user's own drive (Fedora, Arch)
    ("/run/media/alice/PHOTOS/2026/trip", "alice", False),
    ("/run/media/alice/PHOTOS", grants.ANY_USER, False),  # where the user is not known: a manifest, a typed path
    ("/run/media/bob/PHOTOS", "alice", True),  # another user's drive
    ("/run/media/bob/PHOTOS", grants.ANY_USER, False),
    ("/run/media/alice/PHOTOS", None, True),  # no exception unless a user is named
    ("/run/media/alice", "alice", True),  # the directory of mount points is not a mount point
    ("/run/media", "alice", True),
    ("/run/media", grants.ANY_USER, True),
    ("/run/media/alice", grants.ANY_USER, True),
    ("/run/media/alice2/PHOTOS", "alice", True),  # a prefix of the name is not the name
    ("/run/mediaX/alice/PHOTOS", "alice", True),
    ("/run/user/1000", "alice", True),
    ("/run/user/1000/bus", grants.ANY_USER, True),
    ("/run/media/alice/PHOTOS", "", True),
    ("/media/alice/PHOTOS", None, False),  # Debian and Ubuntu: never needed an exception
])
def test_removable_media_is_the_only_part_of_run_that_can_be_granted(path, user, refused):
    assert bool(grants.sensitive_reason(path, "rw", user)) is refused
    assert bool(grants.directory_reason(path, "ro", user)) is refused


def test_a_manifest_and_a_typed_path_accept_a_mount_point_but_not_the_run_tree():
    assert grants.check_dir("/run/media/alice/PHOTOS:rw") == "/run/media/alice/PHOTOS:rw"
    assert grants.normalize_dir("/run/media/alice/PHOTOS", "/home/alice", "/home/alice") == "/run/media/alice/PHOTOS"
    for spec in ("/run/media", "/run/media/alice", "/run", "/run/user/1000", "/run/media/alice/../../user/1000"):
        with pytest.raises(manifest.ManifestError):
            grants.check_dir(spec)


def test_the_launch_names_the_user_whose_drives_may_be_granted(monkeypatch):
    monkeypatch.setattr(runtimejail.pwd, "getpwuid", lambda uid: type("P", (), {"pw_name": "alice"})())
    assert runtimejail._user_name() == "alice"

    def unknown(uid):
        raise KeyError(uid)
    monkeypatch.setattr(runtimejail.pwd, "getpwuid", unknown)
    assert runtimejail._user_name() is None


@pytest.mark.parametrize("spec", ["~/.ssh", "~/.config", "~/.local/bin:rw", "/etc/ssl", "/proc", "/tmp", "/var/tmp/x"])
def test_normalize_dir_refuses_sensitive(spec):
    with pytest.raises(manifest.ManifestError, match="refused"):
        grants.normalize_dir(spec, "/home/u", "/home/u/work")


def test_userns_defaults_to_denied_and_round_trips():
    assert Permissions().userns is False
    m = make(permissions=Permissions(userns=True))
    assert manifest.loads(manifest.dumps(m)).permissions.userns is True
    assert "userns = false" in manifest.dumps(make())


def test_linger_defaults_to_off_is_written_only_when_on_and_round_trips():
    assert Permissions().linger is False
    assert "linger" not in manifest.dumps(make())
    m = make(permissions=Permissions(linger=True))
    assert "linger = true" in manifest.dumps(m)
    assert manifest.loads(manifest.dumps(m)).permissions.linger is True


def test_linger_must_be_a_boolean():
    text = manifest.dumps(make(permissions=Permissions(linger=True))).replace("linger = true", 'linger = "yes"')
    with pytest.raises(manifest.ManifestError, match="linger"):
        manifest.loads(text)


def test_channel_defaults_to_stable_and_round_trips():
    assert make().channel == "stable" and "channel" not in manifest.dumps(make())
    m = make(channel="pinned")
    assert manifest.loads(manifest.dumps(m)).channel == "pinned"
    with pytest.raises(ManifestError):
        manifest.validate(make(channel="nightly"))


def test_a_manifest_must_be_named_after_its_app(tmp_path):
    good, other = tmp_path / "gh.toml", tmp_path / "other.toml"
    good.write_text(GOOD)
    other.write_text(GOOD)
    assert manifest.load(good).name == "gh"
    with pytest.raises(ManifestError, match="in a file named other.toml"):
        manifest.load(other)


@pytest.mark.parametrize("build", [make_url, make_file])
def test_a_url_or_file_app_has_no_channel_to_choose(build):
    assert build().channel == "stable"
    with pytest.raises(ManifestError, match="channel applies to a github source only"):
        manifest.validate(build(channel="pinned"))


def test_url_source_needs_a_fingerprint():
    with pytest.raises(ManifestError, match="needs a fingerprint"):
        manifest.validate(make_url(fingerprint=None))
    text = manifest.dumps(make_url()).replace(manifest._fingerprint_line(FP) + "\n", "")
    with pytest.raises(ManifestError, match="needs a fingerprint"):
        manifest.loads(text)


@pytest.mark.parametrize("entry", ["~/./.ssh", "~//.ssh", "/srv/./data", "/srv//data:rw"])
def test_dirs_entries_must_be_normalized(entry):
    with pytest.raises(manifest.ManifestError, match="not normalized"):
        grants.check_dir(entry)


@pytest.mark.parametrize("spec", ["/mnt/a:b", "/mnt/a:rw:ro", "/mnt/a:b:rw", "~/x:y"])
def test_normalize_dir_refuses_a_colon_in_the_path(spec):
    with pytest.raises(ManifestError, match="':'"):
        grants.normalize_dir(spec, "/home/u", "/home/u/work")


def test_schemes_round_trip_and_default_to_none(tmp_path):
    assert make().permissions.schemes == ()
    assert "schemes" not in manifest.dumps(make())  # nothing written for an app without any
    m = make(permissions=Permissions(schemes=("gemini", "x-appjail+test")))
    path = tmp_path / "gh.toml"
    manifest.dump(path, m)
    assert manifest.load(path).permissions.schemes == ("gemini", "x-appjail+test")


@pytest.mark.parametrize("schemes", [("File",), ("file",), ("1abc",), ("a b",), ("",), ("gemini", "gemini"), ("x" * 33,),
                                     tuple(f"s{i}" for i in range(17))])
def test_bad_schemes_are_refused(schemes):
    with pytest.raises(ManifestError):
        manifest.validate(make(permissions=Permissions(schemes=schemes)))


def test_check_link_compares_the_scheme_in_lower_case_and_keeps_the_link():
    link = 'GEMINI://example.org/a b?x="q"&y=%20#f'
    assert grants.check_link(link, ("gemini",)) == link
    for bad in ("", "gopher://x", "gemini", "-gemini://x", "gemini://x\n", "gemini://x\x7f", "gemini://" + "a" * 4090):
        with pytest.raises(ManifestError):
            grants.check_link(bad, ("gemini",))
    with pytest.raises(ManifestError):
        grants.check_link("gemini://x", ())


def test_a_link_that_is_not_text_is_refused_as_such():
    for bad in (None, 5, b"gemini://x"):
        with pytest.raises(ManifestError, match="1 to"):
            grants.check_link(bad, ("gemini",))


# -- limits: what a limit allows is accepted at the limit itself, refused one past it ------------------------------


def test_the_display_size_limits_are_inclusive():
    for size in ("320x320", "8192x8192", "320x8192"):
        manifest.validate(make(permissions=Permissions(display="xwayland-rootful", display_size=size)))
    for size in ("319x320", "320x319", "8193x800", "800x8193"):
        with pytest.raises(ManifestError, match="between 320 and 8192"):
            manifest.validate(make(permissions=Permissions(display="xwayland-rootful", display_size=size)))


def test_a_string_may_be_as_long_as_its_limit():
    from appjail import valid
    assert valid.string("x" * 256, "field") == "x" * 256
    with pytest.raises(ManifestError, match="too long"):
        valid.string("x" * 257, "field")


@pytest.mark.parametrize("url", ["https://example.org/a b.AppImage", "https://example.org/a b"])
def test_a_url_with_whitespace_is_refused(url):
    with pytest.raises(ManifestError, match="whitespace"):
        manifest.check_url(url)
