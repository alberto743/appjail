# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Menu entries: generated from sanitized fields only, optional file types, icons, lifecycle."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from appjail import cli, desktop, pngclean, store
from appjail.cmd_desktop import refresh_after_update
from appjail.console import Abort
from appjail.errors import JailError

from .helpers import Script, make_png

ARGV = ["/opt/appjail/bin/appjail"]


def png(size=64):
    return make_png(size)


@pytest.fixture
def xdg(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdgconf"))
    monkeypatch.setattr(desktop, "launcher_argv", lambda: ARGV)
    return tmp_path / "xdg"


def extractor(desktop_text=None, icon=None, icon_name="myicon"):
    def extract(image, dest, fallback=False):
        dest = Path(dest)
        (dest / "usr").mkdir(parents=True)
        (dest / "AppRun").write_text("#!/bin/sh\n")
        if desktop_text is not None:
            (dest / "app.desktop").write_text(desktop_text)
        if icon is not None:
            (dest / f"{icon_name}.png").write_bytes(icon)
        return 2, 20
    return extract


DESKTOP = ("[Desktop Entry]\nName=My Viewer\nName[de]=Mein Betrachter\nComment=Views things\nExec=evil --steal %U\n"
           "TryExec=/bin/evil\nIcon=myicon\nCategories=Graphics;Viewer;\nMimeType=image/png;image/jpeg;x-scheme-handler/http;"
           "application/x-shellscript;text/plain;\n[Desktop Action x]\nExec=rm -rf ~\nName=X\n")


def added(h, **kw):
    h.add(extract=extractor(DESKTOP, png(), **kw))


def run(argv, console=None):
    console = console or Script()
    parsed = cli.build_parser().parse_args(argv)
    cli.cmd_desktop(parsed, console)
    return console


def test_mime_types_are_filtered():
    kept, ignored = desktop.split_mimes(
        "image/png;IMAGE/JPEG;x-scheme-handler/http;inode/directory;application/x-shellscript;text/x-python;"
        "image/png;bad type/x;a/b\nc;application/x-appimage;image/svg+xml;")
    assert kept == ["image/png", "image/svg+xml"]
    assert len(ignored) == 8 and "x-scheme-handler/http" in ignored


def test_at_most_32_types_are_kept():
    kept, ignored = desktop.split_mimes(";".join(f"application/x-t{i}" for i in range(40)))
    assert len(kept) == 32 and len(ignored) == 8


def test_only_display_fields_are_read_and_unlocalized():
    fields = desktop.parse_desktop(DESKTOP)
    assert set(fields) == {"Name", "Comment", "Icon", "Categories", "MimeType"}
    assert fields["Name"] == "My Viewer"


def test_entry_is_generated_not_copied():
    text = desktop.build_entry("viewer", desktop.parse_desktop(DESKTOP), argv=ARGV)
    assert "evil" not in text and "TryExec" not in text and "Desktop Action" not in text
    assert "Name=My Viewer (appjail)" in text and "X-Appjail-App=viewer" in text
    assert "Exec=/opt/appjail/bin/appjail run viewer\n" in text and "MimeType" not in text
    assert "Categories=Graphics;Viewer;" in text


def test_field_injection_is_neutralized():
    fields = {"Name": "Calc\nExec=evil\r\n[Desktop Action x]", "Comment": "hi\x1b[31m\nTerminal=true",
              "Categories": "Utility;\nExec=evil", "Icon": "../../x"}
    text = desktop.build_entry("calc", fields, argv=ARGV)
    lines = text.splitlines()
    assert sum(line.startswith("Exec=") for line in lines) == 1 and "Categories" not in text
    assert "Terminal=false" in lines and "Terminal=true" not in lines
    assert sum(line.startswith("[") for line in lines) == 1


def test_exec_quoting():
    assert desktop.exec_line("a", [], argv=["/p q/appjail"]) == '"/p q/appjail" run a'
    assert desktop.exec_line("a", [], argv=["/p$/100%/appjail"]) == '"/p\\$/100%%/appjail" run a'
    assert desktop.exec_line("a", ["image/png"], argv=ARGV) == "/opt/appjail/bin/appjail open a -- %F"
    assert desktop.exec_line("a", ["image/png"], rw=True, argv=ARGV) == "/opt/appjail/bin/appjail open a --rw -- %F"
    text = desktop.build_entry("a", {}, ["image/png"], argv=['/a\\b/appjail'])
    assert "Exec=\"/a\\\\\\\\b/appjail\" open a -- %F" in text  # quoted for the Exec value, then for the file format


@pytest.mark.skipif(not shutil.which("desktop-file-validate"), reason="desktop-file-utils not installed")
def test_generated_entries_validate(h, xdg, tmp_path):
    added(h)
    run(["desktop", "app", "--mime-all", "--yes"])
    proc = subprocess.run(["desktop-file-validate", str(desktop.entry_path("app"))], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_install_writes_entry_icon_and_nothing_else(h, xdg):
    added(h)
    out = run(["desktop", "app", "--mime", "image/png", "--yes"]).text
    entry = desktop.entry_path("app").read_text()
    assert "MimeType=image/png;" in entry and "open app -- %F" in entry and "Icon=appjail-app" in entry
    assert (xdg / "icons/hicolor/64x64/apps/appjail-app.png").read_bytes() == pngclean.sanitize(png())[0]  # a canonical copy
    assert "not offered" in out.lower() and "x-scheme-handler/http" in out
    assert not (tmp := xdg.parent / "xdgconf" / "mimeapps.list").exists(), tmp


def test_without_selection_the_entry_is_a_launcher_only(h, xdg):
    added(h)
    run(["desktop", "app", "--yes"])
    assert "MimeType" not in desktop.entry_path("app").read_text()


def test_interactive_selection(h, xdg):
    added(h)
    run(["desktop", "app"], Script(["1,3", "y"]))
    assert "MimeType=image/png;text/plain;" in desktop.entry_path("app").read_text()


def test_the_type_prompt_states_the_mode_that_will_apply(h, xdg):
    added(h)
    assert "read-only)" in run(["desktop", "app"], Script(["1", "y"])).text
    run(["desktop", "app", "--remove"])
    text = run(["desktop", "app", "--rw"], Script(["1", "y"])).text
    assert "read-write; an app that saves by renaming a new file will fail)" in text and "read-only)" not in text


def test_undeclared_or_refused_types_are_rejected(h, xdg):
    added(h)
    for bad in ("x-scheme-handler/http", "audio/mpeg"):
        with pytest.raises(cli.Abort, match="not offered"):
            run(["desktop", "app", "--mime", bad, "--yes"])
    assert not desktop.entry_path("app").exists()


def test_show_lists_registered_offered_and_refused_types(h, xdg):
    added(h)
    before = run(["desktop", "app", "--show"]).text
    assert "app has no menu entry." in before and "Offered     image/png, image/jpeg, text/plain" in before
    assert "Not offered x-scheme-handler/http, application/x-shellscript" in before
    run(["desktop", "app", "--mime", "image/png", "--rw", "--yes"])
    after = run(["desktop", "app", "--show"]).text
    assert "Registered  image/png (read-write)" in after and "image/png *, image/jpeg, text/plain" in after
    assert desktop.installed_state("app") == (["image/png"], True)  # nothing was written


def test_show_excludes_the_writing_options(h, xdg):
    added(h)
    with pytest.raises(cli.Abort, match="--show"):
        run(["desktop", "app", "--show", "--mime", "image/png"])
    with pytest.raises(cli.Abort, match="--show"):
        run(["desktop", "--show", "--prune"])
    assert not desktop.entry_path("app").exists()


def test_rw_is_recorded_in_the_exec_and_kept_on_refresh(h, xdg):
    added(h)
    run(["desktop", "app", "--mime", "image/png", "--rw", "--yes"])
    assert desktop.installed_state("app") == (["image/png"], True)
    run(["desktop", "app", "--yes"])
    assert desktop.installed_state("app") == (["image/png"], True)


def test_icon_is_validated(h, xdg):
    h.add(extract=extractor(DESKTOP, png(4)))  # too small
    run(["desktop", "app", "--yes"])
    assert "Icon=" not in desktop.entry_path("app").read_text()
    assert desktop.icon_files("app") == []


def test_icon_symlink_cannot_leave_the_tree(h, xdg):
    def extract(image, dest, fallback=False):
        dest = Path(dest)
        dest.mkdir(parents=True)
        (dest / "AppRun").write_text("#!/bin/sh\n")
        (dest / "app.desktop").write_text("[Desktop Entry]\nName=X\nIcon=myicon\n")
        (dest / "myicon.png").symlink_to("/etc/passwd")
        (dest / ".DirIcon").symlink_to("../../etc/hostname")
        return 1, 1
    h.add(extract=extract)
    run(["desktop", "app", "--yes"])
    assert desktop.icon_files("app") == []


def test_svg_without_converter_gives_a_note_not_a_failure(h, xdg, monkeypatch):
    def extract(image, dest, fallback=False):
        dest = Path(dest)
        dest.mkdir(parents=True)
        (dest / "AppRun").write_text("#!/bin/sh\n")
        (dest / "app.desktop").write_text("[Desktop Entry]\nName=X\nIcon=logo\n")
        (dest / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        return 1, 1
    monkeypatch.setattr(desktop, "RSVG", "/nonexistent/rsvg-convert")
    added_out = h.add(extract=extract).text
    assert "no icon: rsvg-convert is not installed" in added_out and store.manifest_path("app").is_file()
    assert not desktop.private_icon("app").exists()
    out = run(["desktop", "app", "--yes"]).text
    assert "rsvg-convert is not installed" in out and desktop.entry_path("app").is_file()
    assert "Icon=" not in desktop.entry_path("app").read_text()


def test_the_apps_desktop_file_is_read_up_to_its_limit_and_only_when_regular(tmp_path):
    entry = "[Desktop Entry]\nName=X\n"
    (tmp_path / "a.desktop").write_text(entry + "#" * (desktop.MAX_DESKTOP_BYTES - len(entry) - 1) + "\n")
    assert desktop.read_app_desktop(tmp_path).get("Name") == "X"  # exactly at the limit
    (tmp_path / "a.desktop").write_text(entry + "#" * (desktop.MAX_DESKTOP_BYTES - len(entry)) + "\n")
    assert desktop.read_app_desktop(tmp_path) == {}  # one byte over
    (tmp_path / "a.desktop").unlink()
    (tmp_path / "a.desktop").mkdir()  # not a regular file: skipped, the next one is read
    (tmp_path / "b.desktop").write_text("[Desktop Entry]\nName=B\n")
    assert desktop.read_app_desktop(tmp_path).get("Name") == "B"


def test_an_svg_renderer_that_hangs_costs_the_icon_not_the_install(h, xdg, monkeypatch):
    """`add` makes the icon after the app is in place: a jail that times out must not turn the install into a failure
    (no history entry, no menu entry) for an app that is installed."""
    def extract(image, dest, fallback=False):
        dest = Path(dest)
        dest.mkdir(parents=True)
        (dest / "AppRun").write_text("#!/bin/sh\n")
        (dest / "app.desktop").write_text("[Desktop Entry]\nName=X\nIcon=logo\n")
        (dest / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        return 1, 1

    def hang(*_a, **_k):
        raise JailError("jailed command aborted: timed out")
    monkeypatch.setattr(desktop, "RSVG", "/bin/true")  # executable: the conversion is attempted
    monkeypatch.setattr(desktop.jail, "run", hang)
    out = h.add(extract=extract, extra=["--desktop"]).text
    assert "no icon: could not convert the SVG icon: jailed command aborted: timed out" in out
    assert store.manifest_path("app").is_file() and not desktop.private_icon("app").exists()
    assert "Added 'app'" in out  # the report after the history entry: the install finished
    assert desktop.entry_path("app").is_file() and "Icon=" not in desktop.entry_path("app").read_text()


def test_a_file_that_is_not_ours_is_never_overwritten_or_deleted(h, xdg):
    added(h)
    path = desktop.entry_path("app")
    path.parent.mkdir(parents=True)
    path.write_text("[Desktop Entry]\nName=Mine\n")
    with pytest.raises(cli.Abort, match="not touching"):
        run(["desktop", "app", "--yes"])
    run(["desktop", "app", "--remove"])
    assert path.read_text() == "[Desktop Entry]\nName=Mine\n"


def test_unknown_app_and_missing_name(h, xdg):
    with pytest.raises(cli.Abort, match="unknown app"):
        run(["desktop", "ghost", "--yes"])
    with pytest.raises(cli.Abort, match="--prune"):
        run(["desktop"])


def test_add_can_create_the_entry(h, xdg):
    console = h.add(extra=("--desktop", "--mime", "image/png"), extract=extractor(DESKTOP, png()))
    assert desktop.installed_state("app") == (["image/png"], False)
    assert "Entry" in console.text


def test_add_without_desktop_creates_none(h, xdg):
    added(h)
    assert not desktop.entry_path("app").exists()


def test_update_refresh_keeps_known_types_and_only_lists_new_ones(h, xdg):
    added(h)
    run(["desktop", "app", "--mime", "image/png", "--mime", "text/plain", "--yes"])
    (store.root_path("app") / "app.desktop").write_text(
        "[Desktop Entry]\nName=My Viewer 2\nIcon=myicon\nMimeType=image/png;image/gif;\n")
    console = Script()
    refresh_after_update("app", console)
    assert desktop.installed_state("app") == (["image/png"], False)
    assert "no longer offered by the app: text/plain" in console.text and "new file types offered: image/gif" in console.text


def test_svg_without_converter_is_explained_by_show_and_fixed_by_update(h, xdg, monkeypatch):
    def extract(image, dest, fallback=False):
        dest = Path(dest)
        dest.mkdir(parents=True)
        (dest / "AppRun").write_text("#!/bin/sh\n")
        (dest / "app.desktop").write_text("[Desktop Entry]\nName=X\nIcon=logo\n")
        (dest / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        return 1, 1
    monkeypatch.setattr(desktop, "RSVG", "/nonexistent/rsvg-convert")
    h.add(extract=extract)
    run(["desktop", "app", "--yes"])
    console = Script()
    refresh_after_update("app", console)
    assert "rsvg-convert is not installed" in console.text
    assert "rsvg-convert missing" in run(["desktop", "app", "--show"]).text


def test_add_keeps_a_rewritten_icon_without_a_menu_entry(h, xdg):
    added(h)
    assert pngclean.sanitize(desktop.private_icon("app").read_bytes())[1] == (64, 64)
    assert desktop.icon_files("app") == [] and not desktop.entry_path("app").exists()


def test_the_menu_entry_icon_is_made_from_the_private_copy(h, xdg):
    from appjail.install import save_icon
    added(h)
    (store.root_path("app") / "myicon.png").write_bytes(png(128))  # the tree changes, the copy does not yet
    run(["desktop", "app", "--yes"])
    assert "64x64" in str(desktop.icon_files("app")[0])
    save_icon("app", Script())  # what `update` does with the new tree, before it refreshes the entry
    assert pngclean.sanitize(desktop.private_icon("app").read_bytes())[1] == (128, 128)
    refresh_after_update("app", Script())
    assert "128x128" in str(desktop.icon_files("app")[0])


def test_an_app_installed_before_the_private_copy_gets_one_from_desktop(h, xdg):
    added(h)
    desktop.private_icon("app").unlink()
    run(["desktop", "app", "--yes"])
    assert desktop.private_icon("app").is_file() and desktop.icon_files("app")


def test_a_release_without_an_icon_drops_the_old_copy(h, xdg):
    from appjail.install import save_icon
    added(h)
    (store.root_path("app") / "myicon.png").unlink()
    save_icon("app", Script())
    assert not desktop.private_icon("app").exists()


def test_a_private_copy_that_is_not_a_clean_png_is_not_used(h, xdg):
    added(h)
    desktop.private_icon("app").write_bytes(b"not a png")
    run(["desktop", "app", "--yes"])  # made again from the tree, as for an app with no copy
    assert pngclean.sanitize(desktop.private_icon("app").read_bytes()) is not None and desktop.icon_files("app")


def test_show_reports_the_installed_icon(h, xdg):
    added(h)
    run(["desktop", "app", "--yes"])
    assert "Icon        64x64 PNG" in run(["desktop", "app", "--show"]).text


def test_the_icon_cache_is_refreshed_with_the_gtk_tool(h, xdg, tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls"
    tool = bin_dir / "gtk-update-icon-cache"
    tool.write_text(f'#!/bin/sh\necho "$@" >> {log}\n')
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    added(h)
    run(["desktop", "app", "--yes"])
    assert log.read_text().splitlines() == [f"-q -t -f {xdg / 'icons/hicolor'}"]  # once per change


def test_update_refresh_does_nothing_without_an_entry(h, xdg):
    added(h)
    refresh_after_update("app", Script())
    assert not desktop.entry_path("app").exists()


def test_remove_deletes_entry_and_icons(h, xdg):
    added(h)
    run(["desktop", "app", "--mime", "image/png", "--yes"])
    (xdg.parent / "xdgconf").mkdir()
    (xdg.parent / "xdgconf" / "mimeapps.list").write_text("[Default Applications]\nimage/png=appjail-app.desktop\n")
    console = Script()
    cli.cmd_remove(cli.build_parser().parse_args(["remove", "app", "--yes"]), console)
    assert not desktop.entry_path("app").exists() and desktop.icon_files("app") == []
    assert "mimeapps.list still names" in console.text


def test_prune_removes_entries_of_missing_apps_only(h, xdg):
    added(h)
    run(["desktop", "app", "--yes"])
    other = desktop.entry_path("gone")
    other.write_text("[Desktop Entry]\nName=Gone\nX-Appjail-App=gone\n")
    foreign = desktop.applications_dir() / "appjail-foreign.desktop"
    foreign.write_text("[Desktop Entry]\nName=Foreign\n")
    console = Script()
    cli.cmd_list(console)
    assert "missing app 'gone'" in console.text
    out = run(["desktop", "--prune"]).text
    assert "'gone'" in out and not other.exists()
    assert desktop.entry_path("app").exists() and foreign.exists()


@pytest.mark.skipif(os.environ.get("APPJAIL_INTEGRATION") != "1" or not os.access(desktop.RSVG, os.X_OK),
                    reason="needs bubblewrap and rsvg-convert (APPJAIL_INTEGRATION=1)")
def test_svg_icon_is_rendered_to_png_inside_a_jail(h, xdg):
    def extract(image, dest, fallback=False):
        dest = Path(dest)
        dest.mkdir(parents=True)
        (dest / "AppRun").write_text("#!/bin/sh\n")
        (dest / "app.desktop").write_text("[Desktop Entry]\nName=X\nIcon=logo\n")
        (dest / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg' width='32' height='32'>"
                                       "<rect width='32' height='32' fill='red'/></svg>")
        return 1, 1
    h.add(extract=extract)
    out = run(["desktop", "app", "--yes"]).text
    icon = xdg / "icons/hicolor/256x256/apps/appjail-app.png"
    assert pngclean.sanitize(icon.read_bytes(), *desktop.ICON_SIZE_RANGE)[1] == (256, 256), out


def test_a_menu_entry_is_refused_for_an_app_without_a_window(h, xdg):
    h.add(extract=extractor(DESKTOP, png()), extra=["--display", "none"])
    with pytest.raises(Abort, match="display = none"):
        run(["desktop", "app", "--yes"])
    assert not desktop.entry_path("app").exists()


LINK_DESKTOP = DESKTOP.replace("x-scheme-handler/http;", "x-scheme-handler/http;x-scheme-handler/gemini;x-scheme-handler/Bad;")


def test_declared_schemes_are_lower_case_well_formed_and_not_file():
    raw = "x-scheme-handler/gemini;x-scheme-handler/GEMINI;x-scheme-handler/file;x-scheme-handler/a b;x-scheme-handler/gemini;text/plain;"
    assert desktop.declared_schemes(raw) == ["gemini"]
    assert desktop.declared_schemes(None) == []


def test_a_granted_and_declared_scheme_is_registered_with_a_url_list(h, xdg):
    h.add(extract=extractor(LINK_DESKTOP, png()), extra=("--scheme", "gemini", "--scheme", "gopher"))
    out = run(["desktop", "app", "--yes"]).text
    entry = desktop.entry_path("app").read_text()
    assert "MimeType=x-scheme-handler/gemini;" in entry and "gopher" not in entry and "x-scheme-handler/http" not in entry
    assert "open app -- %U" in entry and "granted but not declared" in out and "gopher" in out
    assert "Not offered" in out and "x-scheme-handler/gemini" not in out.split("Not offered")[1].split("\n")[0]
    shown = run(["desktop", "app", "--show"]).text
    assert "Links" in shown and "gemini *" in shown
    assert "still registered" not in shown
    path = store.manifest_path("app")  # the grant goes, and the entry was not refreshed (`perms` warns when that fails)
    path.write_text(path.read_text().replace('"gemini", ', ""))
    shown = run(["desktop", "app", "--show"]).text
    assert "gemini *" not in shown and shown.endswith("still registered, but not offered any more: gemini")


def test_files_and_links_share_one_entry(h, xdg):
    h.add(extract=extractor(LINK_DESKTOP, png()), extra=("--scheme", "gemini"))
    run(["desktop", "app", "--mime", "image/png", "--yes"])
    entry = desktop.entry_path("app").read_text()
    assert "MimeType=image/png;x-scheme-handler/gemini;" in entry and "open app -- %U" in entry
    run(["desktop", "app", "--yes"])  # a refresh keeps the file type chosen before
    assert "MimeType=image/png;x-scheme-handler/gemini;" in desktop.entry_path("app").read_text()


def test_without_schemes_the_entry_still_uses_the_file_list(h, xdg):
    added(h)
    run(["desktop", "app", "--mime", "image/png", "--yes"])
    assert "open app -- %F" in desktop.entry_path("app").read_text()


def test_perms_keep_an_existing_entry_in_line_with_the_schemes(h, xdg):
    h.add(extract=extractor(LINK_DESKTOP, png()))
    run(["desktop", "app", "--yes"])
    assert "x-scheme" not in desktop.entry_path("app").read_text()
    cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--yes", "--add-scheme", "gemini"]), Script())
    assert "x-scheme-handler/gemini;" in desktop.entry_path("app").read_text()
    cli.cmd_perms(cli.build_parser().parse_args(["perms", "app", "--yes", "--rm-scheme", "gemini"]), Script())
    assert "x-scheme" not in desktop.entry_path("app").read_text() and "run app" in desktop.entry_path("app").read_text()


def test_icons_beside_an_entry_that_is_not_ours_are_left_alone(h, xdg):
    added(h)
    path = desktop.entry_path("app")
    path.parent.mkdir(parents=True)
    path.write_text("[Desktop Entry]\nName=Mine\nIcon=appjail-app\n")
    icon = xdg / "icons/hicolor/64x64/apps/appjail-app.png"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"mine")
    with pytest.raises(cli.Abort, match="not touching"):
        run(["desktop", "app", "--yes"])
    run(["desktop", "app", "--remove"])
    assert icon.read_bytes() == b"mine"


def test_an_entry_that_cannot_be_written_does_not_fail_the_add_or_the_update(h, xdg):
    xdg.mkdir()
    desktop.applications_dir().write_text("not a directory")
    console = h.add(extra=("--desktop",), extract=extractor(DESKTOP, png()))
    assert "Added 'app'" in console.text and "menu entry not created: cannot write the menu entry" in console.text
    assert store.manifest_path("app").is_file()


def test_a_refresh_that_cannot_write_is_told_and_not_raised(h, xdg, monkeypatch):
    added(h)
    run(["desktop", "app", "--yes"])

    def full(*_a, **_kw):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(desktop, "write_entry", full)
    console = Script()
    refresh_after_update("app", console)
    assert "not refreshed" in console.text and "No space left" in console.text


def test_an_icon_that_cannot_be_written_costs_only_the_icon(h, xdg):
    added(h)
    (xdg / "icons").mkdir(parents=True)
    (xdg / "icons/hicolor").write_text("not a directory")
    console = run(["desktop", "app", "--yes"])
    assert "no icon" in console.text
    assert desktop.entry_path("app").is_file() and "Icon=" not in desktop.entry_path("app").read_text()


def test_rw_is_read_from_the_option_not_from_the_launcher_path(h, xdg, monkeypatch):
    monkeypatch.setattr(desktop, "launcher_argv", lambda: ["/opt/a --rw b/appjail"])
    added(h)
    run(["desktop", "app", "--yes", "--mime", "image/png"])
    assert desktop.installed_state("app") == (["image/png"], False)
    run(["desktop", "app", "--yes", "--mime", "image/png", "--rw"])
    assert desktop.installed_state("app") == (["image/png"], True)


def test_the_windows_entry_does_not_replace_an_icon_that_is_not_ours(xdg):
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'/>"
    icon = desktop.gui_icon_path()
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"mine")
    with pytest.raises(desktop.DesktopError, match="may not be appjail's"):
        desktop.install_gui(svg)
    assert icon.read_bytes() == b"mine" and not desktop.gui_entry_path().exists()
    icon.write_bytes(svg)  # what an interrupted install leaves
    desktop.install_gui(svg)
    desktop.install_gui(svg + b"\n")  # ours: a newer one replaces it
    assert icon.read_bytes() == svg + b"\n"


def test_an_entry_whose_app_directory_is_gone_is_dangling(h, xdg):
    added(h)
    run(["desktop", "app", "--yes"])
    assert desktop.dangling() == []
    shutil.rmtree(store.app_dir("app"))
    assert [name for name, _path in desktop.dangling()] == ["app"]


def test_long_lists_of_types_are_shown_whole_or_counted(h, xdg):
    offered = [f"application/x-{'long' * 20}-{i}" for i in range(32)]
    refused = [f"x-scheme-handler/s{i}" for i in range(100)]
    h.add(extract=extractor(f"[Desktop Entry]\nName=A\nMimeType={';'.join(offered + refused)};\n"))
    text = "".join(run(["desktop", "app", "--show"]).text.split())
    assert all(m in text for m in offered) and "(+80)" in text


def test_prune_keeps_the_entry_of_an_app_that_came_back_after_the_list_was_made(h, xdg, monkeypatch):
    added(h)
    run(["desktop", "app", "--yes"])
    monkeypatch.setattr(desktop, "dangling", lambda: [("app", desktop.entry_path("app"))])  # as seen before it was restored
    out = run(["desktop", "--prune"]).text
    assert "No dangling" in out and desktop.entry_path("app").exists()


def test_prune_leaves_an_entry_whose_app_another_command_is_working_on(h, xdg, monkeypatch):
    desktop.applications_dir().mkdir(parents=True, exist_ok=True)
    for name in ("busy", "gone"):
        desktop.entry_path(name).write_text(f"[Desktop Entry]\nName=X\nX-Appjail-App={name}\n")
    monkeypatch.setattr(store, "LOCK_TIMEOUT", 0.2)
    with store.app_lock("busy"):
        out = run(["desktop", "--prune"]).text
    assert "stays" in out and "No dangling" not in out
    assert desktop.entry_path("busy").exists() and not desktop.entry_path("gone").exists()
