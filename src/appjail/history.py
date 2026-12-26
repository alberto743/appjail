# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Manifest history: every change appjail makes to ~/.config/appjail is committed to a local git repository.

The manifests hold the pins (hash, tier, owner, permissions) and sit in a directory any process of
the user can write, so the history is the tamper evidence: `run` warns when a manifest differs from
the last commit, and `appjail history` shows who changed what and when.

git runs inside a jail with no network and only the config directory visible, with the user's and
the system's git configuration ignored, so a hostile `.git/config` (filters, fsmonitor, hooks)
cannot execute anything outside it. Everything here is best effort: no git, no jail, or a repository
that belongs to the user's own dotfiles never stops a command.
"""

from pathlib import Path

from . import jail, store
from .errors import JailError

enabled = True
GIT = "/usr/bin/git"
AUTHOR = ("appjail", "appjail@localhost")
SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "commit.gpgsign=false",
        "-c", "core.pager=cat", "-c", "protocol.allow=never", "-c", "safe.directory=*"]


def _git(args, workdir):
    return jail.run(jail.local_git_args(workdir, [GIT, *SAFE, *args]), timeout=30)


def _inside_another_repo(base):
    return any((p / ".git").exists() for p in Path(base).resolve().parents)


def _ready(create):
    base = store.config_dir()
    if not enabled or not Path(GIT).exists() or not base.is_dir():
        return False
    if (base / ".git").is_dir():
        return True
    if not create or _inside_another_repo(base):
        return False
    return _git(["init", "-q", "-b", "main"], base).returncode == 0


IGNORE_TEXT = "*.tmp\n.*.tmp\n"  # atomic_write's temporary files must not be committed


def record(message, name):
    """Commit the manifest of the app `name`, which appjail has just changed or removed. Returns True if a commit was made.

    Only that manifest: an edit of another one, made outside appjail, must stay a difference that `run` warns about. The
    first commit takes every manifest there is, as the state the later ones are compared with."""
    try:
        if not _ready(create=True):
            return False
        base = store.config_dir()
        ignore = base / ".gitignore"
        if not ignore.is_file() or ignore.read_bytes() != IGNORE_TEXT.encode():
            store.atomic_write(ignore, IGNORE_TEXT)
        only = []
        if _git(["rev-parse", "-q", "--verify", "HEAD"], base).returncode != 0:
            _git(["add", "-A"], base)
        else:  # one by one: a manifest removed before it was ever committed matches nothing, which is an error to git
            for path in (".gitignore", f"apps/{name}.toml"):
                _git(["add", "-A", "--", path], base)
                if _git(["diff", "--cached", "--quiet", "--", path], base).returncode != 0:
                    only.append(path)
            if not only:
                return False
        # named again: what another command (or one cut short) has staged stays out of this commit
        return _git(["-c", f"user.name={AUTHOR[0]}", "-c", f"user.email={AUTHOR[1]}", "commit", "-q", "-m", message,
                     "--", *only], base).returncode == 0
    except (JailError, OSError):
        return False


def modified(name):
    """True if the app's manifest differs from the last commit; None when there is no history to compare."""
    try:
        if not _ready(create=False):
            return None
        base = store.config_dir()
        if _git(["rev-parse", "-q", "--verify", "HEAD"], base).returncode != 0:
            return None
        rel = f"apps/{name}.toml"
        out = _git(["status", "--porcelain", "--", rel], base)
        return out.returncode == 0 and bool(out.stdout.strip())
    except (JailError, OSError):
        return None


def log(name=None, limit=20):
    """Lines of `date  message` for the whole config directory or one manifest; empty without history."""
    try:
        if not _ready(create=False):
            return []
        args = ["log", f"-{int(limit)}", "--format=%ad  %s", "--date=iso-strict"]
        if name:
            args += ["--", f"apps/{name}.toml"]
        out = _git(args, store.config_dir())
        return out.stdout.splitlines() if out.returncode == 0 else []
    except (JailError, OSError):
        return []
