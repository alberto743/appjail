# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""AppImage inspection, jailed extraction and validation of the extracted tree."""

import hashlib
import os
import shutil
import stat
from pathlib import Path

from . import fetcher, jail, store, tools
from .textsafe import clean

ELF_MAGIC = b"\x7fELF"
MAX_EXTRACTED_BYTES = 4 * 1024 ** 3
MAX_EXTRACTED_ENTRIES = 500_000
MAX_SYMLINK_HOPS = 40
UNSQUASHFS = "/usr/bin/unsquashfs"


class NotAnAppImage(Exception):
    pass


class UnsupportedImage(Exception):
    """A valid image appjail does not handle (DwarFS, unknown filesystem)."""


class UnsafeTree(Exception):
    """The extracted tree violates a rule (escaping links, special files, no entry point)."""


class ExtractError(Exception):
    pass


# What a caller of extract() or locate_fs() has to handle (jail failures are JailError and are separate).
EXTRACT_ERRORS = (UnsupportedImage, ExtractError, UnsafeTree)


def tree_digest(root):
    """sha256 over every path, type, permission bits, file content and link target of a tree.

    Nothing is followed: a symlink contributes its target text only. Detects any later change
    to the extracted tree, including added, removed or re-linked entries.
    """
    h = hashlib.sha256()
    root = str(root)
    stack = [""]
    while stack:
        rel = stack.pop()
        with os.scandir(os.path.join(root, rel)) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            path = os.path.join(rel, e.name)
            st = e.stat(follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                h.update(f"L {path}\0{os.readlink(e.path)}\0".encode("utf-8", "surrogateescape"))
            elif stat.S_ISDIR(st.st_mode):
                h.update(f"D {path}\0{stat.S_IMODE(st.st_mode):o}\0".encode("utf-8", "surrogateescape"))
                stack.append(path)
            else:
                h.update(f"F {path}\0{stat.S_IMODE(st.st_mode):o}\0{st.st_size}\0".encode("utf-8", "surrogateescape"))
                if stat.S_ISREG(st.st_mode):
                    fd = os.open(e.path, os.O_RDONLY | os.O_NOFOLLOW)
                    with os.fdopen(fd, "rb") as f:
                        for chunk in iter(lambda: f.read(1 << 20), b""):
                            h.update(chunk)
    return h.hexdigest()


def stat_key(st):
    """The metadata a check by metadata compares: inode, size, modification and change times (ns), mode, link count."""
    return [st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_mode, st.st_nlink]


def tree_metadata_digest(root):
    """(sha256 over the stat_key of every entry of a tree, the root included, with its relative path; the newest ctime
    in ns).

    Reads no content and follows no link: a few milliseconds where tree_digest takes seconds. A change to an entry's
    content or metadata sets its ctime, which an unprivileged process cannot set back (docs/decisions/isolation/
    tree-check.md), except a write through a shared mapping made before the snapshot: mmap(2) updates the times only
    some time before the next msync, so such a change waits for the next full check (a documented limit; only a process
    of the user outside any jail can map the tree writable). One flat digest: any difference sends the caller to the
    full check, which needs no detail.
    """
    h = hashlib.sha256()
    root = str(root)
    newest = 0

    def add(path, st):
        nonlocal newest
        newest = max(newest, st.st_ctime_ns)
        h.update(f"{path}\0".encode("utf-8", "surrogateescape") + "".join(f"{v}\0" for v in stat_key(st)).encode())

    add("", os.lstat(root))
    stack = [""]
    while stack:
        rel = stack.pop()
        with os.scandir(os.path.join(root, rel)) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            path = os.path.join(rel, e.name)
            st = e.stat(follow_symlinks=False)
            add(path, st)
            if stat.S_ISDIR(st.st_mode):
                stack.append(path)
    return h.hexdigest(), newest


def appimage_type(path):
    """Return 2 for a type-2 AppImage; raise NotAnAppImage otherwise (type 1 is unsupported)."""
    with open(path, "rb") as f:
        head = f.read(11)
    if len(head) < 11 or head[:4] != ELF_MAGIC:
        raise NotAnAppImage("not an ELF executable")
    if head[8:10] != b"AI":
        raise NotAnAppImage("no AppImage marker (not an AppImage)")
    if head[10] == 2:
        return 2
    raise NotAnAppImage(f"AppImage type {head[10]} is not supported (only type 2)")


def locate_fs(path):
    """(kind, offset) of the embedded filesystem: "squashfs" or "dwarfs", right after the ELF runtime."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        offset = fetcher.elf_offset(f.read(fetcher.HEAD))
        if offset is None:
            raise UnsupportedImage("only 64-bit little-endian ELF runtimes are supported")
        if not fetcher.HEAD <= offset < size:
            raise UnsupportedImage("cannot locate the embedded filesystem")
        f.seek(offset)
        magic = f.read(8)
    if magic[:4] == b"hsqs":
        return "squashfs", offset
    if magic[:6] == b"DWARFS":
        return "dwarfs", offset
    raise UnsupportedImage("unknown embedded filesystem")


def check_tree(root):
    """Validate an extracted tree and make it safe to handle. Never follows symlinks.

    Only regular files, directories and symlinks are allowed. Set-id and sticky bits are
    cleared, files are made readable by their owner (the tree is hashed and mounted) and directories owner-accessible so the
    tree can always be removed.
    Sizes are apparent sizes, so sparse files cannot hide a huge tree. The root itself must be a real directory: the
    image's own runtime can name the output, and a symlink there would send every chmod below to its target.
    Returns (entries, bytes).
    """
    root = Path(root)
    count = total = 0
    root_mode = os.lstat(root).st_mode
    if not stat.S_ISDIR(root_mode):
        raise UnsafeTree("the extracted tree root is not a directory")
    os.chmod(root, (root_mode & 0o777) | 0o700)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            p = os.path.join(dirpath, name)
            st = os.lstat(p)
            count += 1
            if stat.S_ISDIR(st.st_mode):
                os.chmod(p, (st.st_mode & 0o777) | 0o700)  # before os.walk descends into it
                continue
            if stat.S_ISLNK(st.st_mode):
                continue
            if not stat.S_ISREG(st.st_mode):
                raise UnsafeTree(f"special file in image: {clean(os.path.relpath(p, root), 200)}")
            total += st.st_size
            if st.st_mode & 0o7000 or not st.st_mode & 0o400:  # no set-id bits; always readable by the owner (hashing, the jail)
                os.chmod(p, (st.st_mode & 0o777) | 0o400)
    if total > MAX_EXTRACTED_BYTES or count > MAX_EXTRACTED_ENTRIES:
        raise UnsafeTree("extracted tree is too large")
    return count, total


def resolve_entry(root, rel="AppRun", executable=True):
    """Resolve rel inside root as the jail would see it, refusing anything that leaves root.

    Relative symlinks are followed; absolute targets and '..' above the root are rejected.
    Returns the path of a regular file, which must be executable unless executable is False (icons, metadata).
    """
    root = os.path.realpath(root)
    parts = [p for p in rel.split("/") if p]
    resolved = []
    hops = 0
    while parts:
        part = parts.pop(0)
        if part == ".":
            continue
        if part == "..":
            if not resolved:
                raise UnsafeTree("entry point path escapes the image")
            resolved.pop()
            continue
        candidate = os.path.join(root, *resolved, part)
        try:
            st = os.lstat(candidate)
        except OSError:
            raise UnsafeTree(f"{rel} not found in the image") from None
        if stat.S_ISLNK(st.st_mode):
            hops += 1
            target = os.readlink(candidate)
            if hops > MAX_SYMLINK_HOPS:
                raise UnsafeTree("too many symlinks resolving the entry point")
            if target.startswith("/"):
                raise UnsafeTree(f"{rel} resolves through an absolute symlink ({clean(target, 100)})")
            parts = [p for p in target.split("/") if p] + parts
        else:
            resolved.append(part)
    final = os.path.join(root, *resolved)
    st = os.lstat(final)
    if not stat.S_ISREG(st.st_mode) or (executable and not st.st_mode & 0o111):
        raise UnsafeTree(f"{rel} is not {'an executable ' if executable else 'a regular '}file")
    return final


def _extract_to(dest, build):
    """Extract into a private work directory next to `dest` (which must not exist), validate, then move into place.

    build(work) returns the jail arguments and the path of the extracted tree inside work. On failure nothing stays."""
    dest = Path(dest)
    if dest.exists():
        raise ExtractError(f"{dest} already exists")
    work = dest.with_name(dest.name + ".tmp")
    store.remove_tree(work)
    work.mkdir(mode=0o700)
    try:
        args, tree = build(work)
        proc = _run_extraction(args, work)
        if proc.returncode != 0:
            raise ExtractError("extraction failed: " + clean(proc.stderr.strip() or f"exit {proc.returncode}", 400))
        if not os.path.lexists(tree):
            raise ExtractError("extraction produced no files")
        stats = check_tree(tree)
        resolve_entry(tree, "AppRun")
        os.replace(tree, dest)
        return stats
    finally:
        store.remove_tree(work)


def extract_dwarfs(appimage, dest, offset):
    """DwarFS image: extract with the pinned, hash-checked dwarfs-universal tool, inside the jail."""
    try:
        tool = tools.require("dwarfs")
    except tools.ToolError as e:
        raise ExtractError(str(e)) from e

    def build(work):
        (work / "root").mkdir()
        cmd = ["/dwarfs-tool", "--tool=dwarfsextract", "-i", "/app.AppImage", "-O", str(offset),
               "-o", "/out/root", "--skip-devices", "--skip-specials"]
        return jail.extract_args(appimage, work, cmd, tools=((tool, "/dwarfs-tool"),)), work / "root"

    return _extract_to(dest, build)


def _run_extraction(args, work):
    """Run an extraction jail, watching its output. Killing it for size and finding the finished tree too large
    are the same verdict, so both raise UnsafeTree whichever the watcher's poll happens to catch."""
    try:
        return jail.run(args, timeout=900, watch=(work, MAX_EXTRACTED_BYTES, MAX_EXTRACTED_ENTRIES))
    except jail.OutputTooLarge:
        raise UnsafeTree("extracted tree is too large") from None


def have_unsquashfs():
    return os.access(UNSQUASHFS, os.X_OK)


def extract(appimage, dest, runtime_fallback=False):
    """Extract appimage into dest (must not exist) inside a no-network jail, then validate it.

    Prefers unsquashfs on the filesystem offset, so the AppImage runtime never runs. With
    runtime_fallback the image's own --appimage-extract is run, still inside the jail.
    Returns (entries, bytes). On any failure dest is not left behind.
    """
    appimage = Path(appimage)
    kind, offset = locate_fs(appimage)
    if kind == "dwarfs":
        return extract_dwarfs(appimage, dest, offset)
    if not have_unsquashfs() and not runtime_fallback:
        raise ExtractError("unsquashfs is not installed (package squashfs-tools)")

    def build(work):
        if have_unsquashfs():
            cmd = [UNSQUASHFS, "-no-progress", "-no-xattrs", "-p", "2", "-o", str(offset),
                   "-d", "/out/root", "/app.AppImage"]
            return jail.extract_args(appimage, work, cmd), work / "root"
        # The runtime must be executable inside the jail: use a private copy.
        copy = work / "app.AppImage"
        shutil.copyfile(appimage, copy)
        copy.chmod(0o700)
        return jail.extract_args(appimage, work, ["/out/app.AppImage", "--appimage-extract"]), work / "squashfs-root"

    return _extract_to(dest, build)
