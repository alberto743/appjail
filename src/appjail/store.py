# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Where appjail keeps its files: the data and the configuration trees. Outside them it writes only the menu entries
and icons the user asks for, and short-lived files in the runtime directory and the temporary directory."""

import contextlib
import fcntl
import hashlib
import os
import secrets
import shutil
import stat
import time
from pathlib import Path


def _dir(env, fallback):
    base = os.environ.get(env)
    return Path(base) if base else Path.home() / fallback


def data_dir():
    return _dir("APPJAIL_DATA_DIR", ".local/share/appjail")


def config_dir():
    return _dir("APPJAIL_CONFIG_DIR", ".config/appjail")


def app_dir(name):
    return data_dir() / "apps" / name


def tools_dir():
    """Pinned helper binaries (see appjail.tools)."""
    return data_dir() / "tools"


def appimage_path(name):
    return app_dir(name) / "app.AppImage"


def manifest_path(name):
    return config_dir() / "apps" / f"{name}.toml"


LOCK_TIMEOUT = 60.0  # seconds a command waits for another one working on the same app


class StoreBusy(OSError):
    """Another appjail command is working on the same app."""


def lock_path(name):
    return data_dir() / "locks" / f"{name}.lock"


def run_lock_path(name):
    return data_dir() / "locks" / f"{name}.run"


def _open_lock(path):
    make_private(path.parent)
    return os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)


@contextlib.contextmanager
def file_lock(path, what):
    """Exclusive flock on `path` (the kernel releases it if the process dies, so there is no stale lock). Waits up to
    LOCK_TIMEOUT, then raises StoreBusy naming `what` the other command is working on."""
    fd = _open_lock(path)
    try:
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise StoreBusy(f"another appjail command is working on {what}; try again when it has finished") from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)


def app_lock(name):
    """Exclusive lock on one app while its files are changed or its tree is extracted and prepared. Never held while an
    app runs or while a download is in progress, but an extraction can take minutes."""
    return file_lock(lock_path(name), f"'{name}'")


def index_lock():
    """Exclusive lock on the index (its registered sources and every source's catalogs) while it is changed. Its file
    starts with a dot, which no app name does, so it never shares a name with an app's lock."""
    return file_lock(data_dir() / "locks" / ".index.lock", "the index")


@contextlib.contextmanager
def running(name):
    """Shared lock that every launch of the app holds while the app runs, so that remove and reset can refuse. Take it
    under app_lock: refuse_if_running checks under app_lock too, so no launch can start between its check and the change."""
    fd = _open_lock(run_lock_path(name))
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def refuse_if_running(name):
    """Raise StoreBusy while a launch of the app holds `running`. Call it under app_lock."""
    fd = _open_lock(run_lock_path(name))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise StoreBusy(f"'{name}' is running; close it, then try again") from None
    finally:
        os.close(fd)


def staging_root():
    return data_dir() / "staging"


def rescue_dir():
    """Where a rollback that could not restore an app's original image or tree leaves it (never cleaned up by appjail)."""
    return data_dir() / "rescue"


def atomic_write(path, data, mode=0o666):
    """Replace `path` with `data` (str or bytes) through a temp file in the same directory.
    The file is created with `mode` (before the umask), so it is never readable wider than asked."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data.encode("utf-8") if isinstance(data, str) else data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def make_private(path):
    """Create `path` and any missing parent with mode 0700 (`mkdir(parents=True, mode=...)` applies the mode to the
    last directory only)."""
    missing = []
    for d in (path, *path.parents):
        if d.exists():
            break
        missing.append(d)
    for d in reversed(missing):
        try:
            d.mkdir(mode=0o700)
        except FileExistsError:  # another launch made it between the check and here
            if not d.is_dir():
                raise


def new_staging_dir(prefix=""):
    """A new private directory under the staging root (the caller removes it; `staging` does that for it)."""
    stage = staging_root() / (prefix + secrets.token_hex(8))
    make_private(stage)
    return stage


@contextlib.contextmanager
def staging(prefix=""):
    """A new staging directory, removed with all it holds when the block ends, unless keep_stage marked it."""
    stage = new_staging_dir(prefix)
    try:
        yield stage
    finally:
        if not (stage / KEEP_STAGE).exists():
            remove_tree(stage)


KEEP_STAGE = ".appjail-keep"


def keep_stage(stage):
    """Mark `stage` to outlive its block: it holds what could be saved nowhere else (a rollback's original). False when
    even the mark cannot be written."""
    try:
        (stage / KEEP_STAGE).touch()
        return True
    except OSError:
        return False


def _open_up(path):
    """Make one directory listable and writable by its owner; True when that worked. Never follows a symlink."""
    try:
        if stat.S_ISDIR(os.lstat(path).st_mode):
            os.chmod(path, 0o700)
            return True
    except OSError:
        pass
    return False


def remove_tree(path, strict=False):
    """Delete a tree that may contain read-only or unreadable directories (an app can make them in its home).
    Never follows symlinks. With strict, raise OSError when anything is left; otherwise leftovers are ignored
    (cleanup of scratch space). A symlink given as the tree is removed itself; what it points to is never touched."""
    path = str(path)
    if os.path.islink(path):
        try:
            os.unlink(path)
        except OSError:  # cleanup of scratch space must not replace the error that led to it
            if strict:
                raise
        return
    opened = set()
    while True:
        unreadable = []
        for dirpath, _, _ in os.walk(path, onerror=unreadable.append, followlinks=False):
            _open_up(dirpath)
        # a directory that could not be listed is opened up and the walk repeated, one level deeper each time;
        # stop when a pass opens nothing new (so a directory that stays unreadable cannot loop forever)
        new = [e.filename for e in unreadable if e.filename and e.filename not in opened]
        opened.update(new)
        progress = False
        for p in new:
            progress = _open_up(p) or progress
        if not progress:
            break
    shutil.rmtree(path, ignore_errors=True)
    if strict and os.path.lexists(path):
        raise OSError(f"could not remove all of {path}; fix its permissions or delete it by hand")


def root_path(name):
    """Extracted AppImage tree (contains AppRun)."""
    return app_dir(name) / "root"


def root_marker(name):
    """Holds the sha256 of the AppImage the tree was extracted from."""
    return app_dir(name) / "root.sha256"


def tree_marker(name):
    """Holds the digest of the extracted tree itself, taken right after extraction."""
    return app_dir(name) / "root.tree.sha256"


def check_record(name):
    """The metadata of the AppImage and of the tree at their last full check (appjail.treecheck)."""
    return app_dir(name) / "root.check.json"


def home_path(name):
    """The app's private home (persistent, bound at /home/app)."""
    return app_dir(name) / "home"


def etc_path(name):
    """Generated /etc/passwd and /etc/group for the app."""
    return app_dir(name) / "etc"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
