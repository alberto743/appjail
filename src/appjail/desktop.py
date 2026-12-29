# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Menu entries (.desktop) that start an app through appjail, optionally for chosen MIME types.

The AppImage's own .desktop file is untrusted: its Exec, Actions, TryExec and MimeType would act outside the jail. Only a
few display fields are read from it (and sanitized); the entry itself is generated here and written by the host-side CLI.
Only files carrying the X-Appjail-App marker are ever touched.
"""

import contextlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from . import appimage, grants, jail, pngclean, store
from .errors import JailError
from .textsafe import clean

MARKER = "X-Appjail-App"
MAX_DESKTOP_BYTES = 64 * 1024
MAX_PNG_BYTES = 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_SVG_BYTES = 2 * 1024 * 1024
ICON_SIZE_RANGE = (16, 1024)
SVG_SIZE = 256
RSVG = "/usr/bin/rsvg-convert"
ICON_CACHE_TOOL = "gtk-update-icon-cache"
DESKTOP_DB_TOOL = "update-desktop-database"
MAX_MIMES = 32
MAX_FIELD = 200

DISPLAY_KEYS = ("Name", "Comment", "GenericName", "Categories", "Keywords", "Icon", "MimeType")
_CATEGORIES = re.compile(r"[A-Za-z0-9._-]+(;[A-Za-z0-9._-]+)*;?")
_ICON_NAME = re.compile(r"[A-Za-z0-9._+-]{1,100}")
_MIME = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}")
SCHEME_PREFIX = "x-scheme-handler/"
# Types that must never be advertised as file types: URL handlers (only the granted `schemes` are, by their own path),
# things that run code, launchers of other programs.
_MIME_DENY_PREFIX = (SCHEME_PREFIX, "inode/")
_MIME_DENY = frozenset({
    "application/x-desktop", "application/x-executable", "application/x-sharedlib", "application/x-pie-executable",
    "application/x-shellscript", "application/x-appimage", "application/vnd.appimage", "application/x-ms-dos-executable",
    "application/x-msdos-program", "application/x-java-archive", "application/x-java", "application/x-perl",
    "application/x-php", "application/x-python", "application/x-python-code", "application/x-ruby",
    "application/x-awk", "application/x-csh", "application/x-sh", "application/x-bat", "application/x-msi",
    "application/vnd.debian.binary-package", "application/x-rpm", "application/x-ms-shortcut", "application/x-executable-script",
    "text/x-python", "text/x-python3", "text/x-perl", "text/x-shellscript", "text/x-sh", "text/x-csh", "text/x-ruby",
    "text/x-php", "text/x-java", "text/x-lua", "text/x-awk", "text/x-bat", "text/x-msdos-batch",
})


class DesktopError(Exception):
    """Something the user has to be told; the message is shown as is."""


# -- locations ----------------------------------------------------------------------

def data_home():
    base = os.environ.get("XDG_DATA_HOME")
    return Path(base) if base else Path.home() / ".local/share"


def applications_dir():
    return data_home() / "applications"


def entry_path(name):
    return applications_dir() / f"appjail-{name}.desktop"


def icon_files(name):
    return sorted((data_home() / "icons/hicolor").glob(f"*/apps/appjail-{name}.png"))


# -- reading the app's own .desktop file ---------------------------------------------

def parse_desktop(text):
    """The unlocalized DISPLAY_KEYS of the [Desktop Entry] group (the last assignment wins)."""
    found, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            if key.strip() in DISPLAY_KEYS:
                found[key.strip()] = value.strip()
    return found


def read_app_desktop(root):
    """Fields of the first top-level *.desktop file of the extracted tree (symlinks are not followed), or {}."""
    root = Path(root)
    for path in sorted(root.glob("*.desktop")):
        try:
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_DESKTOP_BYTES:
                continue
            return parse_desktop(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return {}


def _text(value, limit=MAX_FIELD):
    return clean(value or "", limit).replace("\\", "").strip()


def display_fields(fields, name):
    """The sanitized subset of the app's fields that goes into the entry."""
    out = {"Name": _text(fields.get("Name"), 80) or name}
    if comment := _text(fields.get("Comment")):
        out["Comment"] = comment
    if generic := _text(fields.get("GenericName"), 80):
        out["GenericName"] = generic
    categories = (fields.get("Categories") or "").strip()
    if categories and len(categories) <= MAX_FIELD and _CATEGORIES.fullmatch(categories):
        out["Categories"] = categories if categories.endswith(";") else categories + ";"
    if keywords := _text(fields.get("Keywords")):
        out["Keywords"] = keywords if keywords.endswith(";") else keywords + ";"
    return out


# -- MIME types -----------------------------------------------------------------------

def split_mimes(raw):
    """(kept, ignored) from a MimeType value: well-formed, not on the deny list, no duplicates, at most MAX_MIMES."""
    kept, ignored = [], []
    for item in (raw or "").split(";"):
        item = item.strip()
        if not item or item in kept or item in ignored:
            continue
        low = item.lower()
        if (not _MIME.fullmatch(item) or low != item or item in _MIME_DENY or item.startswith(_MIME_DENY_PREFIX)
                or len(kept) >= MAX_MIMES):
            ignored.append(clean(item, 60))
        else:
            kept.append(item)
    return kept, ignored


def some(items, limit=20):
    """The first items on one line, and how many more there are: the refused types are as many as the app declares."""
    return ", ".join(items[:limit]) + (f", … (+{len(items) - limit})" if len(items) > limit else "")


def declared_schemes(raw):
    """The URL schemes a MimeType value declares as `x-scheme-handler/S`: well-formed, lower case, not refused, no duplicates."""
    out = []
    for item in (raw or "").split(";"):
        item = item.strip()
        scheme = item[len(SCHEME_PREFIX):] if item.startswith(SCHEME_PREFIX) else ""
        if scheme and grants.SCHEME_RE.fullmatch(scheme) and scheme not in grants.SCHEMES_REFUSED and scheme not in out:
            out.append(scheme)
    return out


# -- the entry -----------------------------------------------------------------------

def launcher_argv():
    """How the entry starts appjail: the installed command, or the interpreter running this package."""
    found = shutil.which("appjail")
    # The installed script is resolved to its real path. The interpreter is not: the python of a virtual environment is
    # a symlink to one that does not have appjail, so its own path (abspath) is kept.
    return [os.path.realpath(found)] if found else [os.path.abspath(sys.executable), "-m", "appjail"]


def _quote_arg(arg):
    """One Exec argument as the Desktop Entry spec wants it (before the string-level escaping of the file format)."""
    arg = arg.replace("%", "%%")
    if re.fullmatch(r"[A-Za-z0-9_@%+=:,./-]+", arg):
        return arg
    return '"' + re.sub(r'(["`$\\])', r"\\\1", arg) + '"'


def exec_line(name, mimes, rw=False, argv=None, schemes=()):
    """Exec= value. With types, files come as %F after `--` (so a file named -x is not an option); with schemes the list is
    %U, since links come too; without either, a plain run."""
    argv = argv or launcher_argv()
    if mimes or schemes:
        field = "%U" if schemes else "%F"
        words = [*argv, "open", name, *(["--rw"] if rw else []), "--", field]
        return " ".join(_quote_arg(w) if w != field else w for w in words)
    return " ".join(_quote_arg(w) for w in [*argv, "run", name])


def _escape(value):
    return value.replace("\\", "\\\\")


def build_entry(name, fields, mimes=(), rw=False, argv=None, icon=False, schemes=()):
    lines = ["[Desktop Entry]", "Type=Application", f"{MARKER}={name}"]
    shown = display_fields(fields, name)
    lines.append(f"Name={_escape(shown['Name'])} (appjail)")
    for key in ("Comment", "GenericName", "Categories", "Keywords"):
        if key in shown:
            lines.append(f"{key}={_escape(shown[key])}")
    lines.append("Exec=" + _escape(exec_line(name, mimes, rw, argv, schemes)))
    lines.append("Terminal=false")
    if icon:
        lines.append(f"Icon=appjail-{name}")
    if mimes or schemes:
        lines.append("MimeType=" + ";".join([*mimes, *(SCHEME_PREFIX + s for s in schemes)]) + ";")
    return "\n".join(lines) + "\n"


def marker_of(path):
    """The app name in the X-Appjail-App marker of an entry file, or None if it is not ours."""
    try:
        info = os.lstat(path)  # a symlink is somebody else's file, whatever it points at
        if info.st_size > MAX_DESKTOP_BYTES or not stat.S_ISREG(info.st_mode):
            return None
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith(MARKER + "="):
                return line.partition("=")[2].strip()
    except OSError:
        pass
    return None


def installed_state(name):
    """(mimes, rw) of the installed entry of an app, or None when there is none (or the file is not ours)."""
    path = entry_path(name)
    if marker_of(path) != name:
        return None
    mimes, rw = [], False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("MimeType="):
            mimes = [m for m in line.partition("=")[2].split(";") if m]  # the registered schemes are in it, as x-scheme-handler/S
        elif line.startswith("Exec=") and f" open {name} --rw -- %" in line:  # the option, not a launcher path that holds it
            rw = True
    return mimes, rw


def _refuse_foreign(name):
    path = entry_path(name)
    if os.path.lexists(path) and marker_of(path) != name:
        raise DesktopError(f"{path} exists and was not created by appjail; not touching it")


def write_entry(name, text):
    """Write the entry atomically; never replace a file that is not ours."""
    path = entry_path(name)
    _refuse_foreign(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    store.atomic_write(path, text)
    return path


# -- icons ---------------------------------------------------------------------------

def _is_svg(data):
    return b"<svg" in data[:4096].lower()


def find_icon(root, fields):
    """Bytes of the app's icon (PNG or SVG) read from the tree without leaving it, or None."""
    names = []
    icon = fields.get("Icon", "")
    if _ICON_NAME.fullmatch(icon):
        names += [f"{icon}.png", f"{icon}.svg", icon]
        names += [f"usr/share/icons/hicolor/{s}/apps/{icon}.png" for s in ("256x256", "512x512", "128x128", "64x64", "48x48")]
        names += [f"usr/share/icons/hicolor/scalable/apps/{icon}.svg"]
    names.append(".DirIcon")
    for rel in names:
        try:
            path = appimage.resolve_entry(root, rel, executable=False)
            if os.stat(path).st_size > MAX_SVG_BYTES:
                continue
            return Path(path).read_bytes()
        except (appimage.UnsafeTree, OSError):
            continue
    return None


def svg_to_png(svg, convert=None):
    """PNG bytes for an SVG, rendered by rsvg-convert inside a jail with no network; the host never decodes the SVG."""
    convert = convert or RSVG
    if not os.access(convert, os.X_OK):
        raise DesktopError("rsvg-convert is not installed (package librsvg2-bin, or librsvg2-tools on Fedora): no icon")
    # a renderer that hangs or writes too much, or a jail that cannot start, costs the app its icon and nothing else:
    # `add` and `update` call this after the app is already in place
    try:
        with tempfile.TemporaryDirectory(prefix="appjail-icon-") as work:
            src, out = Path(work, "in.svg"), Path(work, "out")
            out.mkdir()
            src.write_bytes(svg)
            cmd = [convert, "-w", str(SVG_SIZE), "-h", str(SVG_SIZE), "-f", "png", "-o", "/out/icon.png", "/app.AppImage"]
            proc = jail.run(jail.extract_args(src, out, cmd, tools=()), timeout=60, watch=(out, 4 * 1024 * 1024, 10))
            png = out / "icon.png"
            if proc.returncode != 0 or not png.is_file() or png.stat().st_size > MAX_PNG_BYTES:
                raise DesktopError("could not convert the SVG icon: " + clean(proc.stderr.strip() or "no output", 200))
            return png.read_bytes()
    except (JailError, OSError) as e:
        raise DesktopError(f"could not convert the SVG icon: {clean(str(e), 200)}") from e


def private_icon(name):
    """appjail's own rewritten copy of the app's icon, beside the app: the desktop never reads this directory. `add` and
    `update` write it from the new tree; the menu entry's icon and the GUI's are made from it."""
    return store.app_dir(name) / "icon.png"


def _cleaned_icon(root, fields, convert=None):
    """(png bytes, (w, h)) of the app's icon rewritten by pngclean, or None; DesktopError when an SVG cannot be converted."""
    data = find_icon(root, fields)
    if data is None:
        return None
    if data[:8] != PNG_MAGIC:
        if not _is_svg(data):
            return None
        data = svg_to_png(data, convert)
    if len(data) > MAX_PNG_BYTES:
        return None
    return pngclean.sanitize(data, *ICON_SIZE_RANGE)  # a new, canonical file: no image loader sees the app's bytes


def save_private_icon(name, root, convert=None):
    """Write the private copy from the app's tree (or delete a stale one when the app has no usable icon). Returns the
    size string or None; DesktopError when an SVG could not be converted (the stale copy is deleted first)."""
    path = private_icon(name)
    path.unlink(missing_ok=True)
    cleaned = _cleaned_icon(root, read_app_desktop(root), convert)
    if cleaned is None:
        return None
    data, size = cleaned
    store.atomic_write(path, data)
    return f"{size[0]}x{size[1]}"


def _private_icon_cleaned(name):
    """The private copy, checked again, or None when there is none (or it is not one appjail would have written)."""
    try:
        with open(private_icon(name), "rb") as f:
            data = f.read(MAX_PNG_BYTES + 1)
    except OSError:
        return None
    return pngclean.sanitize(data, *ICON_SIZE_RANGE) if len(data) <= MAX_PNG_BYTES else None


def install_icon(name, root, fields, convert=None):
    """Install the app's icon under hicolor as a validated PNG, from the private copy (made first when an app installed
    before it existed has none). Returns the size string, or None (with a reason raised as DesktopError only when an
    SVG could not be converted)."""
    cleaned = _private_icon_cleaned(name)
    if cleaned is None:
        cleaned = _cleaned_icon(root, fields, convert)
        if cleaned is not None:
            store.atomic_write(private_icon(name), cleaned[0])
    if cleaned is None:
        remove_icons(name)
        return None
    data, size = cleaned
    remove_icons(name)
    target = data_home() / f"icons/hicolor/{size[0]}x{size[1]}/apps/appjail-{name}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    store.atomic_write(target, data)
    return f"{size[0]}x{size[1]}"


def icon_status(name, root):
    """What `desktop --show` says about the icon: the installed size, or why there is none."""
    if files := icon_files(name):
        return f"{files[-1].parent.parent.name} PNG"
    data = find_icon(root, read_app_desktop(root))
    if data and data[:8] != PNG_MAGIC and _is_svg(data) and not os.access(RSVG, os.X_OK):
        return "none (SVG icon, rsvg-convert missing: package librsvg2-bin, or librsvg2-tools on Fedora; then `appjail desktop` again)"
    return "none"


def remove_icons(name):
    for path in icon_files(name):
        path.unlink(missing_ok=True)


# -- install / remove ----------------------------------------------------------------

def refresh_cache():
    """Tell the desktop about changed entries (desktop-file-utils) and icons (gtk-update-icon-cache; `-t` because the
    user's hicolor has no index.theme); a missing tool is skipped."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if tool := shutil.which(ICON_CACHE_TOOL):
            theme = data_home() / "icons/hicolor"
            if theme.is_dir():
                subprocess.run([tool, "-q", "-t", "-f", str(theme)], capture_output=True, check=False, timeout=60)
        if tool := shutil.which(DESKTOP_DB_TOOL):
            subprocess.run([tool, str(applications_dir())], capture_output=True, check=False, timeout=60)


def install(name, root, mimes=(), rw=False, argv=None, convert=None, schemes=()):
    """Write the entry and the icon for an app. Returns (entry path, icon size or None, icon note or None). DesktopError
    when the entry cannot be written: `add` and `update` call this after the app is in place, which it stays."""
    try:
        fields = read_app_desktop(root)
        _refuse_foreign(name)  # before the icon: beside an entry that is not ours, it may not be ours either
        note = None
        try:
            size = install_icon(name, root, fields, convert)
        except (DesktopError, OSError) as e:
            size, note = None, f"no icon: {e}" if isinstance(e, OSError) else str(e)
            remove_icons(name)
        path = write_entry(name, build_entry(name, fields, mimes, rw, argv, icon=size is not None, schemes=schemes))
    except OSError as e:
        raise DesktopError(f"cannot write the menu entry: {clean(str(e), 200)}") from e
    refresh_cache()
    return path, size, note


def remove(name):
    """Delete the app's entry and icons (only our own files). True if there was an entry."""
    path = entry_path(name)
    ours = marker_of(path) == name
    if os.path.lexists(path) and not ours:
        return False  # somebody else's entry: the icon it names is not ours to delete
    if ours:
        path.unlink(missing_ok=True)
    remove_icons(name)
    if ours:
        refresh_cache()
    return ours


# -- the entry of appjail-gui itself ---------------------------------------------------

GUI_MARKER = "X-Appjail-GUI"
GUI_ENTRY = "appjail.desktop"  # app entries are appjail-<name>.desktop, so no app name can collide with it
GUI_ICON = "appjail"


def gui_entry_path():
    return applications_dir() / GUI_ENTRY


def gui_icon_path():
    return data_home() / "icons/hicolor/scalable/apps" / f"{GUI_ICON}.svg"


def gui_launcher_argv():
    found = shutil.which("appjail-gui")
    return [os.path.realpath(found)] if found else [os.path.abspath(sys.executable), "-m", "appjail.gui"]


def build_gui_entry(argv=None, icon=True):
    lines = ["[Desktop Entry]", "Type=Application", f"{GUI_MARKER}=true", "Name=appjail",
             "Comment=Sandboxed AppImage manager", "Categories=System;Security;Utility;",
             "Exec=" + _escape(" ".join(_quote_arg(w) for w in argv or gui_launcher_argv())), "Terminal=false"]
    if icon:
        lines.append(f"Icon={GUI_ICON}")
    return "\n".join(lines) + "\n"


def gui_entry_is_ours(path):
    """True when the file at path carries the GUI marker; a file of anyone else is never replaced or deleted."""
    try:
        info = os.lstat(path)  # a symlink is somebody else's file, whatever it points at
        if info.st_size > MAX_DESKTOP_BYTES or not stat.S_ISREG(info.st_mode):
            return False
        return any(line.strip() == f"{GUI_MARKER}=true" for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return False


def install_gui(icon_svg, argv=None):
    """Write the menu entry of appjail-gui and its icon (the SVG shipped with the package, copied as it is: it is not
    untrusted input). Returns the entry path."""
    path = gui_entry_path()
    if os.path.lexists(path) and not gui_entry_is_ours(path):
        raise DesktopError(f"{path} exists and was not created by appjail-gui; not touching it")
    if len(icon_svg) > MAX_SVG_BYTES or not _is_svg(icon_svg):
        raise DesktopError("the packaged icon is missing or damaged; not creating the entry")
    icon = gui_icon_path()
    if not os.path.lexists(path) and os.path.lexists(icon) and (icon.is_symlink() or not icon.is_file()
                                                                or icon.read_bytes() != icon_svg):
        raise DesktopError(f"{icon} exists without appjail's menu entry, so it may not be appjail's; delete or move it "
                           "and try again")
    icon.parent.mkdir(parents=True, exist_ok=True)
    store.atomic_write(icon, icon_svg)
    path.parent.mkdir(parents=True, exist_ok=True)
    store.atomic_write(path, build_gui_entry(argv))
    refresh_cache()
    return path


def remove_gui():
    """Delete the entry of appjail-gui (only our own file) and its icon. True if there was an entry."""
    path = gui_entry_path()
    ours = gui_entry_is_ours(path)
    if ours:
        path.unlink(missing_ok=True)
        gui_icon_path().unlink(missing_ok=True)
        refresh_cache()
    return ours


def app_is_gone(name):
    """True when the app a marker names has no manifest or no directory any more."""
    return not (store.manifest_path(name).exists() and store.app_dir(name).is_dir())


def dangling():
    """Marked entries whose app is gone (its manifest, or its directory): [(app name, path)]."""
    out = []
    for path in sorted(applications_dir().glob("appjail-*.desktop")) if applications_dir().is_dir() else []:
        app = marker_of(path)
        if app and path.name == f"appjail-{app}.desktop" and app_is_gone(app):
            out.append((app, path))
    return out


def mimeapps_mentions(name):
    """True when the user's mimeapps.list still names the app's entry (appjail never edits that file)."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mimeapps.list"
    try:
        return f"appjail-{name}.desktop" in config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
