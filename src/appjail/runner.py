# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Run an installed app: verify the pin, make sure the tree matches it, start the jail."""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from . import (
    appimage,
    audiojail,
    audiomode,
    dbusproxy,
    grants,
    history,
    jail,
    landlock,
    limits,
    manifest,
    portal,
    relay,
    runtimejail,
    seccomp,
    store,
    termfilter,
    treecheck,
    wayland,
)
from .errors import RunError
from .jail import PASTA_SECCOMP_FD

# More descriptors the pasta wrapper opens for bwrap (single digits: dash redirects accept no more; see jail.net_wrap).
PASTA_STATUS_FD, PASTA_BLOCK_FD = 8, 7


def _passwd(uid, gid):
    return (f"root:x:0:0:root:/root:/usr/sbin/nologin\napp:x:{uid}:{gid}:app:{runtimejail.APP_HOME}:/bin/sh\n",
            f"root:x:0:\napp:x:{gid}:\n")


def _warner(say, warn):
    """How to warn: the console's `warn`, or through `say` with the same prefix when the caller has no console."""
    return warn or (lambda text: say(f"! warning: {text}"))


def prepare(name, extract=appimage.extract, say=print, warn=None, hold=None):
    """Return (manifest, root, home, etc_dir) ready for launch. Holds the app's lock meanwhile, so an update cannot swap
    the tree under an extraction (and two launches do not extract at once); it is released before the app starts.
    hold: an ExitStack that receives store.running(name), taken before the app's lock is released, so remove and reset
    refuse until the stack closes.

    When the metadata of the AppImage and the tree are those of the last full check, and that check is recent, nothing
    is hashed (treecheck). Otherwise full_check refuses to run when the stored AppImage no longer matches the pinned
    sha256, and re-extracts when the tree is missing, modified or was made from a different file.
    """
    with store.app_lock(manifest.check_name(name)):
        prepared = _prepare(name, extract, say, warn)
        if hold is not None:
            hold.enter_context(store.running(name))
        return prepared


def load_installed(name):
    """The manifest of an installed app whose AppImage is in place; RunError otherwise."""
    mpath = store.manifest_path(manifest.check_name(name))
    if not mpath.exists():
        raise RunError(f"unknown app '{name}'")
    m = manifest.load(mpath)
    image = store.appimage_path(name)
    if not image.is_file():
        raise RunError(f"{image} is missing")
    return m


def refuse_if_changed(name, m):
    """For a request that waited with the manifest it was checked against: a grant revoked meanwhile, or another app
    installed under the name, must not get what was meant for the app as it was."""
    try:
        now = manifest.load(store.manifest_path(name))
    except (OSError, manifest.ManifestError):
        now = None
    if now != m:
        raise RunError(f"{name} was changed while the link waited for it to start; open the link again")


def full_check(name, m, extract, say, warn=None, before_extract=None):
    """Hash the stored AppImage against its pin and the tree against its recorded digest; extract the tree again from
    the verified image when it is missing or modified, then record the state for the check by metadata. Call it under
    the app's lock. Returns True when the tree was extracted again. before_extract runs first when it is (it may raise).
    """
    image = store.appimage_path(name)
    snap = treecheck.snapshot(name)  # before the hashes: a change made while they run is not recorded as verified
    hashed = treecheck.image_key(name) if snap is None else snap["image"]  # what the hash below is of
    digest = store.sha256_file(image)
    if digest != m.sha256:
        treecheck.write(name, m.sha256, None)  # a failed check leaves no record that lets a start skip the hash
        raise RunError(f"{name}: the stored AppImage does not match the pinned sha256 "
                       f"(pinned {m.sha256[:16]}…, found {digest[:16]}…); refusing to run")
    root, marker = store.root_path(name), store.root_marker(name)
    tree_mark = store.tree_marker(name)
    valid = root.is_dir() and marker.is_file() and marker.read_text().strip() == digest
    if valid:
        try:
            valid = tree_mark.read_text().strip() == appimage.tree_digest(root)
        except OSError:
            valid = False
        if not valid:
            _warner(say, warn)(f"the extracted tree of {name} is missing its record or was modified; extracting it again from the verified image")
    if not valid:
        treecheck.write(name, digest, None)  # before anything below can fail: the next start then checks in full
        if before_extract is not None:
            before_extract()
        say(f"Extracting {name} (no valid extracted tree)…")
        store.remove_tree(root)
        try:
            extract(image, root, False)
        except appimage.EXTRACT_ERRORS as e:
            raise RunError(f"cannot extract {name}: {e}") from e
        store.atomic_write(marker, digest + "\n")
        after = treecheck.snapshot(name)  # the new tree's metadata, before its digest
        # the AppImage's metadata must still be what it was before the hash, or a change since is recorded as verified
        snap = after if hashed is not None and after is not None and after["image"] == hashed else None
        store.atomic_write(tree_mark, appimage.tree_digest(root) + "\n")
    treecheck.write(name, digest, snap)
    return not valid


def _refuse_repair_while_running(name):
    """A tree extracted again is first removed: never under a launch of the app that still runs from it."""
    try:
        store.refuse_if_running(name)
    except store.StoreBusy:
        raise RunError(f"{name}: its extracted tree must be extracted again, but {name} is running from it; close it, "
                       "then start it again") from None


def _prepare(name, extract, say, warn):
    m = load_installed(name)
    if not treecheck.unchanged(name, m.sha256):
        full_check(name, m, extract, say, warn, before_extract=lambda: _refuse_repair_while_running(name))
    home, etc = store.home_path(name), store.etc_path(name)
    for d in (home, etc):
        store.make_private(d)
    passwd, group = _passwd(os.getuid(), os.getgid())
    store.atomic_write(etc / "passwd", passwd, 0o644)
    store.atomic_write(etc / "group", group, 0o644)
    return m, store.root_path(name), home, etc


STATUS_TIMEOUT = 10.0


class Pipes:
    """The two pipes of a portal launch (bwrap status out, start gate in); each end is closed exactly once."""

    def __init__(self, fifo_dir=None):
        """With fifo_dir the ends are named FIFOs for a bwrap behind pasta (which closes inherited descriptors):
        only the parent's ends exist here, opened read-write so the opens inside the namespace never block."""
        self.fds = {}
        self.paths = {}
        if fifo_dir is None:
            self.fds["status_r"], self.fds["status_w"] = os.pipe()
            self.fds["block_r"], self.fds["block_w"] = os.pipe()
            return
        for name, key in (("status", "status_r"), ("block", "block_w")):
            self.paths[name] = os.path.join(fifo_dir, name)
            os.mkfifo(self.paths[name], 0o600)
            self.fds[key] = os.open(self.paths[name], os.O_RDWR)

    def __getitem__(self, name):
        return self.fds[name]

    def close(self, name):
        fd = self.fds.pop(name, None)
        if fd is not None:
            os.close(fd)

    def close_all(self):
        for name in list(self.fds):
            self.close(name)


def _wait_group(proc):
    """Wait for the app's process group; forward SIGINT, SIGTERM and SIGHUP to the whole group and leave nothing behind.

    Needed because killing pasta alone (or appjail) does not stop the jail it started: bwrap's --die-with-parent does
    not follow pasta's namespace helper, so an app with `network` would keep running, unsupervised, after its launcher.
    """
    def forward(signum, _frame):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signum)
    try:
        old = {sig: signal.signal(sig, forward) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    except ValueError:  # not the main thread: no handlers, the group is still cleaned up below
        old = {}
    try:
        os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)  # reaped below: until then its number is not used again
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    return proc.wait()


def _run_app(argv, filter_fd=None, pipes=None, instance=None, grant_fds=(), terminal=None, on_started=None,
             on_ended=None):
    """Start the jail, publish its init pid for the portal, then let the app run; return its exit status.

    filter_fd: the seccomp memfd bwrap inherits; None behind pasta, which closes inherited descriptors (the filter
    then reaches bwrap through a file, see jail.net_wrap). grant_fds: the granted paths bwrap binds; empty behind pasta.
    terminal: a termfilter.Terminal that cleans the app's output when it goes to a terminal (None: the app keeps the streams).
    on_started: called once the jail's process runs (with a portal, once the jail reported it), before the app is let go.
    on_ended: called once the app ended, before what is left of its output is written.
    """
    env = {"PATH": "/usr/bin:/bin"}
    keep = (*grant_fds, *(() if filter_fd is None else (filter_fd,)))
    io = terminal.popen_kwargs() if terminal else {}
    try:
        return _start_and_wait(argv, env, keep, pipes, instance, io, terminal, on_started or (lambda: None))
    finally:
        try:
            if on_ended:
                on_ended()
        finally:
            if terminal:
                terminal.finish()


def _start_and_wait(argv, env, keep, pipes, instance, io, terminal, on_started):
    gate = () if instance is None else tuple(pipes.fds[n] for n in ("status_w", "block_r") if n in pipes.fds)
    proc = subprocess.Popen(argv, env=env, pass_fds=(*keep, *gate), start_new_session=True, **io)
    try:
        if terminal:
            terminal.start(proc)
        if instance is None:
            on_started()
            return _wait_group(proc)
        pipes.close("status_w")
        pipes.close("block_r")
        line = b""
        if jail.readable(pipes["status_r"], STATUS_TIMEOUT):
            with os.fdopen(os.dup(pipes["status_r"]), "rb") as status:
                line = status.readline()
        try:
            pid = json.loads(line)["child-pid"]
        except (ValueError, KeyError, TypeError):
            raise RunError("the jail did not report its process id") from None
        instance.child_started(pid)
        on_started()
        pipes.close("block_w")  # the app starts now
        return _wait_group(proc)
    finally:
        if proc.returncode is None:  # not reaped yet, so the number of its group is still its own
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def _granted_links(links, schemes):
    """The links, each of a scheme the launch's own manifest grants: one revoked since `open` read it is refused."""
    for link in links:
        try:
            grants.check_link(link, schemes)
        except manifest.ManifestError as e:
            raise RunError(f"refused link: {e}") from e
    return list(links)


def _open_grants(stack, perms, extra_dirs, extra_files, extra_args, say):
    """Open the app's grants with those of this run (`--dir`, `--file`): (permissions, Grants, the app's arguments)."""
    if extra_dirs:
        perms = replace(perms, dirs=grants.merge_dirs(perms.dirs, extra_dirs))
        say("Temporary access for this run: " + ", ".join(extra_dirs))
    opened = stack.enter_context(runtimejail.Grants(perms.dirs, extra_files, Path.home()))
    if opened.file_dests:
        say("Temporary file access for this run: " + ", ".join(opened.file_dests))
        extra_args = [*extra_args, *opened.file_dests]
    return perms, opened, extra_args


def _seccomp_filter(stack, perms, env, in_pasta):
    """The seccomp filter as (lifeline, memfd, file): a file behind pasta, which closes inherited descriptors."""
    if not in_pasta:
        filter_fd = seccomp.open_fd(perms.userns, perms.devel)
        stack.callback(os.close, filter_fd)
        return None, filter_fd, None
    life = stack.enter_context(jail.Lifeline(env.get("XDG_RUNTIME_DIR")))
    fd, filter_file = tempfile.mkstemp(prefix="appjail-seccomp-", dir=env.get("XDG_RUNTIME_DIR") or None)
    stack.callback(os.unlink, filter_file)
    with os.fdopen(fd, "wb") as f:
        f.write(seccomp.program(perms.userns, perms.devel))
    return life, None, filter_file


def _portal_and_bus(stack, name, perms, env, proxy):
    """The portal instance and document directory, and the filtered bus socket, each only when the app needs it."""
    instance = docs = bus = None
    if perms.portals:
        rt = env.get("XDG_RUNTIME_DIR", "")
        if not rt:
            raise RunError("portals need XDG_RUNTIME_DIR")
        app = portal.app_id(name)
        docs = portal.doc_dir(rt, app, env)
        instance = stack.enter_context(portal.Instance(rt, app, perms.network))
    if dbusproxy.needed(perms):
        bus = stack.enter_context(proxy(perms, env, identity=instance.info) if instance else proxy(perms, env))
    return instance, docs, bus


def _accessibility_bus(stack, perms, env, a11y_proxy):
    """The accessibility bus behind its own proxy for an app with `accessibility`, else None."""
    return stack.enter_context(a11y_proxy(env)) if perms.accessibility else None


def _status_pipes(stack, instance, env, in_pasta):
    """The pipes that report the jail's init pid to the portal (FIFOs behind pasta); None without a portal instance."""
    if not instance:
        return None
    fifo_dir = tempfile.mkdtemp(prefix="appjail-pipes-", dir=env.get("XDG_RUNTIME_DIR") or None) if in_pasta else None
    if fifo_dir:
        stack.callback(shutil.rmtree, fifo_dir, ignore_errors=True)
    pipes = Pipes(fifo_dir)
    stack.callback(pipes.close_all)
    return pipes


def _private_audio(stack, name, perms, env, warn):
    """(graph, backend): the app's private audio graph, started when `audio_mode = pipewire` can be used, else None.

    The backend is `pulse` when the app gets the host's Pulse socket and None otherwise; a warning says why when it is not
    what was asked.
    """
    backend, note = audiomode.resolve(perms, env)
    graph = None
    if backend == audiomode.PIPEWIRE:
        try:
            graph = stack.enter_context(audiojail.PrivateAudio(name, perms.mic, audiomode.host_pulse(env), env["XDG_RUNTIME_DIR"],
                                                               os.getuid(), os.getgid()))
        except audiojail.AudioUnavailable as e:
            pulse, refused = audiomode.usable_pulse(env)
            backend, note = audiomode.fallback(perms, str(e), pulse is not None, refused)
    if note:
        warn(note)
    return graph, backend


UNFILTERED_WAYLAND = ("for this run the app gets the compositor's Wayland socket without appjail's filter "
                      "(--unfiltered-wayland): every global it lists is visible, and no request is dropped")


def _wayland_socket(stack, name, perms, env, restricted_socket, offered, warn, note, unfiltered, wl_proxy):
    """The socket the app gets: the filtering proxy's, in front of the restricted socket when the compositor made one,
    else the compositor's own. The proxy hides the privileged and unknown globals (`wayland.privileged`), unless
    `full_wayland` is granted; what it hides goes to the verbose log only (`note`). `unfiltered`: --unfiltered-wayland,
    the escape for debugging one run, which gives the app the socket as it is."""
    found = wayland.privileged(offered)
    upstream = restricted_socket or str(wayland.host_socket_path(env))
    if unfiltered:
        warn(UNFILTERED_WAYLAND)
        return restricted_socket
    if found and perms.full_wayland:
        warn(f"the Wayland socket lists {wayland.describe(found)}; full_wayland is granted, so {name} sees them")
    elif found and note:
        note(f"Wayland globals hidden from {name}: {', '.join(n for names in found.values() for n in names)}")
    return stack.enter_context(wl_proxy(upstream, env["XDG_RUNTIME_DIR"], full=perms.full_wayland, warn=warn, debug=note))


def launch(name, extra_args=(), host_env=None, extract=appimage.extract, say=print, warn=None, runner=None,
           extra_dirs=(), extra_files=(), proxy=dbusproxy.Proxy, restricted=wayland.RestrictedSocket,
           registry=wayland.interfaces, raw=False, a11y_proxy=dbusproxy.A11yProxy, wl_proxy=wayland.FilteringProxy,
           unfiltered_wayland=False, verbose=False, links=()):
    """Start the app in its jail and return its exit status.

    raw: this run gives the app your terminal as it is, as the `raw_terminal` permission does for every run.
    unfiltered_wayland: this run gives the app the compositor's Wayland socket without the filtering proxy (debugging).
    verbose: also print what this run set up (the Wayland globals hidden from the app, the requests dropped).
    links: links for the app (`open`), checked again here against the schemes of the manifest this launch uses, which
    may have changed since the caller read it; they come before extra_args.
    """
    warn = _warner(say, warn)
    env = dict(os.environ if host_env is None else host_env)
    scoped = landlock.available()
    with contextlib.ExitStack() as stack:
        m, root, home, etc = prepare(name, extract, say, warn, hold=stack)
        if history.modified(name):
            warn(f"the manifest of {name} was changed outside appjail since its last recorded change "
                 f"(see `appjail history {name}` and the config directory's git log)")
        granted = _granted_links(links, m.permissions.schemes)
        # the relay first: when another launch of the app took it since `open` found none, the links go to that launch.
        # It is released as soon as the app ends, before the helpers stop: a link sent then starts the app again.
        served = stack.enter_context(contextlib.ExitStack())
        link_fifo = None
        for _ in range(3 if m.permissions.schemes else 0):
            link_fifo = served.enter_context(relay.serving(name, ready=False))
            if link_fifo is not None or not granted or extra_files or extra_args:
                break
            if relay.send(name, granted, recheck=lambda: refuse_if_changed(name, m)):
                say(f"Sent {len(granted)} link{'s' * (len(granted) > 1)} to the running {name}.")
                return 0
            # that launch went away before it was ready: take the relay again, so this one serves later links too
        extra_args = [*granted, *extra_args]
        perms, opened, extra_args = _open_grants(stack, m.permissions, extra_dirs, extra_files, extra_args, say)
        if raw:
            perms = replace(perms, raw_terminal=True)  # for this run: the app also gets TERM, as with the permission
        limits.check(perms, env, name=name)
        if perms.network_host and not scoped:
            raise RunError(landlock.NEEDED_FOR_NETWORK_HOST)
        wl_sock = stack.enter_context(restricted(env, app_id=name)) if perms.windowed else None
        if perms.windowed:
            wl_sock = _wayland_socket(stack, name, perms, env, wl_sock, registry(env, wl_sock), warn,
                                      say if verbose else None, unfiltered_wayland, wl_proxy)
        in_pasta = perms.pasta
        audio, audio_backend = _private_audio(stack, name, perms, env, warn)
        life, filter_fd, filter_file = _seccomp_filter(stack, perms, env, in_pasta)
        instance, docs, bus = _portal_and_bus(stack, name, perms, env, proxy)
        a11y_socket = _accessibility_bus(stack, perms, env, a11y_proxy)
        pipes = _status_pipes(stack, instance, env, in_pasta)
        if link_fifo is None and m.permissions.schemes:  # the launch that held the relay may have failed meanwhile
            link_fifo = served.enter_context(relay.serving(name, ready=False))
        args = runtimejail.runtime_args(
            root=root, home=home, etc_dir=etc, perms=perms, uid=os.getuid(), host_env=env,
            command=[f"{runtimejail.APP_DIR}/AppRun", *extra_args], dbus_socket=bus,
            wayland_socket=wl_sock, audio_sockets=audio and (audio.pipewire_socket, audio.pulse_socket),
            host_audio=audio_backend == audiomode.PULSE, seccomp_fd=PASTA_SECCOMP_FD if in_pasta else filter_fd, portal_docs=docs, status_fd=pipes and (PASTA_STATUS_FD if in_pasta else pipes["status_w"]),
            block_fd=pipes and (PASTA_BLOCK_FD if in_pasta else pipes["block_r"]), binds=opened.args(in_pasta), user_env=m.env,
            link_fifo=link_fifo, a11y_socket=a11y_socket)
        argv = [jail.find_bwrap(), *args]
        if in_pasta:
            argv = jail.net_wrap(opened.reopened(argv), required=True, lifeline=life.path,
                                 run_lock=str(store.run_lock_path(name)), fd_files={
                PASTA_SECCOMP_FD: filter_file,
                **({PASTA_STATUS_FD: (">", pipes.paths["status"]), PASTA_BLOCK_FD: ("<", pipes.paths["block"])} if pipes else {})})
        if scoped and not in_pasta:  # pasta's private namespace already isolates abstract sockets, and pasta does not
            argv = landlock.wrap(argv)  # start its command under the no_new_privs that Landlock needs
        if limits.active(perms):
            argv = limits.wrap(argv, perms, name, env)
        # once the jail runs, links sent from then on are this launch's to deliver
        started = (lambda: relay.mark_ready(name)) if link_fifo else None
        try:
            if runner:
                if started:
                    started()
                return runner(argv)
            terminal = termfilter.plan(perms.raw_terminal, sys.stdin, sys.stdout, sys.stderr)
            status = _run_app(argv, filter_fd, pipes, instance, () if in_pasta else opened.fds, terminal, started,
                              served.close)
        finally:
            served.close()
        if terminal and terminal.saw_escape:
            say(termfilter.HINT.replace("NAME", name))
        return status
