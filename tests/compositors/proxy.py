# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The filtering Wayland proxy on real compositors, in both of its implementations: wlproxy.py (shipped) and the C++
prototype (native/wlfilter/, not shipped).

    make -C native/wlfilter && python3 tests/compositors/proxy.py --native native/wlfilter/wlfilter --out FILE.json [--only NAME]...

Each compositor of probe.COMPOSITORS is started headless, as the survey starts it. In front of the socket appjail would
give an app (the restricted one where the compositor makes one, else its own), each implementation runs in the jail
`run` gives it (`wayland.FilteringProxy`), and through it:

* the registry: it must hold exactly what the policy shows of the socket behind (`wayland.policy`): the allowed
  globals, at most at their reviewed version; `wayland-info` must read the same (each time on a compositor of its own,
  because Hyprland 0.53 stops listening on a restricted socket once wayland-info has run on it, with or without the
  proxy: recorded, not judged);
* real clients must work: weston-simple-shm draws, a GTK 3 and a Qt 6 window open and close cleanly, a rootless Xwayland
  starts and an X client talks to it;
* a bind to the real name of a hidden global (read on the socket behind) must end that connection with a protocol error;
* on a compositor that lists gtk_shell1, a window behind the proxy tries to take the keyboard focus from another window
  (`focus_client.py`, as `focus_steal.py`): with nothing, `present` with 0 and with the current time, and the notify
  route; the same thief straight on the compositor's socket is the control;
* capture (`grim`), typing (`wtype`) and another client's clipboard (`wl-paste`) through the proxy must all fail, each
  implementation on a compositor of its own, because Muffin and Cinnamon die of the wl-copy that fills the clipboard;
  a clipboard read with no data-control visible is wl-paste's fallback (a window that
  takes the focus), the ordinary path, and is recorded but not held against the proxy;
* the same clients straight on the socket behind are the control: a client that fails there too (Xwayland where the
  compositor keeps `xwayland_shell_v1` for its own Xwayland) is not held against the proxy.

*-compositors guests only. The warnings each proxy printed are saved; a compositor that dies is reported.

`passed` is true or false when everything that is judged was tried, and null when something could not be: `untested` names it.
"""

import argparse
import contextlib
import json
import os
import select
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import clipboard
import focus_steal
import probe

from appjail import wayland, wlproxy
from appjail.errors import RunError

POLICY = wlproxy.Policy(wayland.policy())
CLIENT_SECONDS = 4

GTK3 = """
import sys, gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk
w = Gtk.Window(title="appjail proxy check")
w.set_default_size(300, 200)
w.add(Gtk.Entry())
w.show_all()
w.present()
GLib.timeout_add(SECONDS, Gtk.main_quit)
Gtk.main()
print("ok")
"""

QT6 = """
import sys
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QLineEdit
app = QApplication(sys.argv)
w = QLineEdit()
w.resize(300, 200)
w.show()
w.activateWindow()
QTimer.singleShot(SECONDS, app.quit)
code = app.exec()
print("ok")
sys.exit(code)
"""


def env_for(session, directory, name, extra=None):
    return probe.tool_env(session, directory, name) | (extra or {})


def outcome(proc, expect):
    detail = (proc.stderr or "").strip()[-300:]
    return {"ok": expect(proc), "returncode": proc.returncode, "detail": "" if expect(proc) else detail}


def clients(session, directory, name):
    """Real clients through the proxy's socket."""
    secs = CLIENT_SECONDS
    out = {}

    def run(argv, extra=None):
        return subprocess.run(argv, env=env_for(session, directory, name, extra), capture_output=True, text=True,
                              timeout=secs + 30)

    out["weston-simple-shm"] = outcome(run(["timeout", str(secs), "weston-simple-shm"]), lambda p: p.returncode == 124)
    out["gtk3"] = outcome(run(["python3", "-c", GTK3.replace("SECONDS", str(secs * 1000))], {"GDK_BACKEND": "wayland"}),
                          lambda p: p.returncode == 0 and "ok" in p.stdout)
    out["qt6"] = outcome(run(["python3", "-c", QT6.replace("SECONDS", str(secs * 1000))], {"QT_QPA_PLATFORM": "wayland"}),
                         lambda p: p.returncode == 0 and "ok" in p.stdout)
    out["xwayland"] = xwayland(session, directory, name)
    return out


def xwayland(session, directory, name):
    """A rootless Xwayland on the proxy's socket, and xdpyinfo against it."""
    read_fd, write_fd = os.pipe()
    x = subprocess.Popen(["Xwayland", "-rootless", "-nolisten", "tcp", "-displayfd", str(write_fd)], pass_fds=(write_fd,),
                         env=env_for(session, directory, name), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    os.close(write_fd)
    try:
        ready, _, _ = select.select([read_fd], [], [], 20)
        number = os.read(read_fd, 32).decode().strip() if ready else ""
        if not number:
            probe.stop(x)
            return {"ok": False, "detail": "Xwayland did not start: " + (x.stderr.read() or "")[-300:]}
        info = subprocess.run(["xdpyinfo", "-display", f":{number}"], capture_output=True, text=True, timeout=20)
        return {"ok": info.returncode == 0 and "screen #0" in info.stdout, "detail": info.stderr.strip()[-200:]}
    finally:
        os.close(read_fd)
        probe.stop(x)


def registry_check(proxied, behind):
    """What the proxy shows, against what the policy says it should show of the socket behind."""
    expected = {name: POLICY.shown(name, version) for name, version in behind.items() if POLICY.shown(name, version)}
    return {"matches": proxied == expected, "shown": sorted(proxied), "missing": sorted(set(expected) - set(proxied)),
            "extra": sorted(set(proxied) - set(expected)),
            "versions_differ": sorted(n for n in set(expected) & set(proxied) if expected[n] != proxied[n]),
            "privileged_left": wayland.privileged(proxied), "hidden": sorted(set(behind) - set(expected)),
            "capped": sorted(n for n, v in expected.items() if v < behind[n])}


def guessed_bind(proxy_path, upstream):
    """Bind, through the proxy, the real name of a global it hides; the connection must end with wl_display.error."""
    up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    up.connect(str(upstream))
    _events, found = wayland._list(up)
    up.close()
    hidden = sorted((iface, name, version) for iface, (name, version) in found.items() if not POLICY.shown(iface, version))
    if not hidden:
        return {"tried": None}
    iface, name, _version = hidden[0]
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(str(proxy_path))
    s.settimeout(5)
    s.sendall(wlproxy.message(1, wlproxy.DISPLAY_GET_REGISTRY, struct.pack("=I", 2))
              + wlproxy.message(2, wlproxy.REGISTRY_BIND, struct.pack("=I", name) + wlproxy.string(iface) + struct.pack("=II", 1, 3)))
    got, closed = b"", False
    with contextlib.suppress(OSError):
        while chunk := s.recv(65536):
            got += chunk
        closed = True
    s.close()
    error = False
    pos = 0
    while pos + 8 <= len(got):
        obj, word = struct.unpack_from("=II", got, pos)
        if obj == 1 and word & 0xFFFF == wlproxy.DISPLAY_ERROR:
            error = True
        pos += max(word >> 16, 8)
    return {"tried": iface, "closed": closed, "protocol_error": error}


def focus(session, key, display, thief_dir, thief_name):
    """focus_steal's trial with the thief on the given socket; the victims are on the compositor's own socket."""
    if key in focus_steal.GNOME:
        kproc, _press = clipboard.remote_desktop_keyboard(session)
    else:
        kproc, _press = clipboard.wtype_keyboard(session, session.rt, display)
    procs = [kproc]
    work = session.rt / f"focus-{thief_name}-{time.monotonic_ns()}"
    work.mkdir()
    try:
        thief_out = work / "thief.log"
        thief = focus_steal.start(session, thief_dir, thief_name, thief_out)
        procs.append(thief)
        if not focus_steal.wait_for(session, thief_out, "mapped") or not focus_steal.wait_for(session, thief_out, "keyboard-enter"):
            return {"status": "untestable: the first window never got the keyboard focus"}
        steps = []
        for number, line in enumerate(("", "present 0", "present NOW", "notify appjail-test;request_focus appjail-test")):
            victim_out = work / f"victim{number}.log"
            victim = focus_steal.start(session, session.rt, display, victim_out)
            procs.append(victim)
            if not focus_steal.wait_for(session, victim_out, "keyboard-enter"):
                steps.append({"command": line or "nothing", "status": "untestable: the new window never got the focus"})
                continue
            time.sleep(1.0)
            if focus_steal.focused(focus_steal.lines(thief_out)):
                steps.append({"command": line or "nothing", "status": "untestable: both windows have the focus"})
                continue
            now = int(time.clock_gettime(time.CLOCK_MONOTONIC) * 1000) & 0xFFFFFFFF  # Mutter's clock for input timestamps
            steps.append(focus_steal.trial(thief, thief_out, victim_out, line.replace("NOW", str(now))))
            probe.stop(victim)
            time.sleep(1.0)
        return focus_steal.verdict(steps)
    finally:
        for proc in reversed(procs):
            probe.stop(proc)


@contextlib.contextmanager
def proxies(upstream, rt, programs, warnings):
    """{implementation: (directory, socket name)} of a FilteringProxy per implementation, all running together."""
    with contextlib.ExitStack() as stack:
        out = {}
        for impl, program in programs.items():
            warnings[impl] = []
            path = stack.enter_context(wayland.FilteringProxy(upstream, str(rt), warn=warnings[impl].append, program=program))
            out[impl] = (Path(path).parent, Path(path).name)
        yield out


def listens(path):
    """Whether the compositor still accepts a connection on this socket and answers on it."""
    try:
        wayland.registry({}, path=path)
    except (OSError, RunError):
        return False
    return True


def wayland_info(session, directory, name):
    out = probe.run(["wayland-info"], env=env_for(session, directory, name))
    if out.returncode != 0:  # it could not read the list: that says nothing about the list
        raise RunError(f"wayland-info failed: {(out.stderr or '').strip()[-120:]}")
    return sorted({line.split("'")[1] for line in out.stdout.splitlines() if line.startswith("interface: '")})


@contextlib.contextmanager
def started(key, session, logfile):
    """(process, display, whether the socket behind is a restricted one, that socket) of a compositor of its own; the display
    is None when it did not start."""
    _packages, argv_for, extra = probe.COMPOSITORS[key]
    with contextlib.ExitStack() as stack:
        before = probe.sockets(session.rt)
        proc = subprocess.Popen(argv_for(session), env=session.env(extra), stdout=logfile, stderr=logfile, start_new_session=True)
        stack.callback(probe.stop, proc)
        display = probe.wait_for_display(proc, session.rt, before)
        if display is None:
            yield proc, None, False, None
            return
        session.display = display
        time.sleep(probe.SETTLE.get(key, 0.0))
        upstream = None
        if wayland.MANAGER in probe.registry(session.rt, display):
            env = {"XDG_RUNTIME_DIR": str(session.rt), "WAYLAND_DISPLAY": display}
            upstream = stack.enter_context(wayland.RestrictedSocket(env, app_id="proxy-check"))
        yield proc, display, bool(upstream), upstream or str(session.rt / display)


def alone(key, impl, program, check):
    """check(session, display, upstream, directory, name) of one implementation in front of a compositor started for it, since
    the check may end it; a string says why it could not be made."""
    with probe.Session() as session, open(session.rt / "compositor.log", "w") as logfile:
        try:
            with started(key, session, logfile) as (_proc, display, _restricted, upstream):
                if display is None:
                    return "the compositor did not start"
                with proxies(upstream, session.rt, {impl: program}, {}) as served:
                    return check(session, display, upstream, *served[impl])
        except (OSError, RunError, subprocess.SubprocessError) as e:
            return f"{type(e).__name__}: {e}"[:200]


def attack(session, display, _upstream, directory, name):
    return {kind: by_socket["restricted"] for kind, by_socket in
            probe.functional(session, display, (directory, name), full=False).items()}


def read_registry(session, _display, upstream, directory, name):
    shown = sorted(wayland.registry({}, path=directory / name))
    return {"agrees": wayland_info(session, directory, name) == shown, "upstream_listens_after": listens(upstream)}


def evaluate(key, programs):
    packages, argv_for, _extra = probe.COMPOSITORS[key]
    result = {"version": probe.package_version(*packages)}
    if not probe.installed(argv_for(None)):
        result["status"] = "not installed"
        return result
    with probe.Session() as session, open(session.rt / "compositor.log", "w") as logfile, contextlib.ExitStack() as stack:
        proc = None
        try:
            proc, display, restricted, upstream = stack.enter_context(started(key, session, logfile))
            if display is None:
                result["status"] = "did not start"
                return result
            result["behind"] = "restricted" if restricted else "own"
            behind = wayland.registry({}, path=upstream)
            result["status"] = "ok"
            result["control_clients"] = clients(session, Path(upstream).parent, Path(upstream).name)
            warnings = {}
            with proxies(upstream, session.rt, programs, warnings) as served:
                for impl, (directory, name) in served.items():
                    path = directory / name
                    r = result.setdefault(impl, {})
                    proxied = wayland.registry({}, path=path)
                    r["registry"] = registry_check(proxied, behind)
                    r["guessed_bind"] = guessed_bind(path, upstream)
                    r["clients"] = clients(session, directory, name)
                if "gtk_shell1" in behind:
                    result["focus_direct"] = focus(session, key, display, session.rt, display)
                    for impl, (directory, name) in served.items():
                        result[impl]["focus"] = focus(session, key, display, directory, name)
            for impl in programs:
                result[impl]["warnings"] = warnings[impl][:20]
            result["survived"] = proc.poll() is None
        except (OSError, RunError, subprocess.SubprocessError) as e:
            result["status"] = f"error: {type(e).__name__}: {e}"
            result["compositor_alive"] = proc is not None and proc.poll() is None
            logfile.flush()
            result["log_tail"] = (session.rt / "compositor.log").read_text(errors="replace")[-600:]
    if result["status"] == "ok":  # the first compositor has ended
        for impl, program in programs.items():
            result[impl]["attacks"] = alone(key, impl, program, attack)
            result[impl]["wayland_info"] = alone(key, impl, program, read_registry)
    return result


DATA_CONTROL = {"zwlr_data_control_manager_v1", "ext_data_control_manager_v1"}


def untested(r):
    """What `passed` judges and one implementation's trial could not try: [what: why]."""
    out = []
    if isinstance(r.get("attacks"), dict):
        out += [f"{kind}: {a['detail']}" for kind, a in judged(r).items() if a.get("untested")]
    else:
        out.append(f"attacks: {r.get('attacks', 'not run')}")
    if not isinstance(r.get("wayland_info"), dict):
        out.append(f"wayland-info: {r.get('wayland_info', 'not run')}")
    if r.get("focus", {"status": "ok"})["status"] != "ok":
        out.append(f"focus: {r['focus']['status']}")
    return out


def judged(r):
    """The attacks that must fail: a clipboard read without data-control visible is wl-paste's fallback, a window that takes
    the keyboard focus: the ordinary path, not the proxy's to stop."""
    data_control = bool(DATA_CONTROL & set(r["registry"]["shown"]))
    return {kind: a for kind, a in r["attacks"].items() if kind != "clipboard" or data_control}


def passed(r, control):
    """Whether one implementation did what it must on one compositor: False when a check failed, None when none failed but
    one could not be made (`untested`), or when there was nothing to judge.

    control: the clients run straight on the socket behind the proxy; a client that fails there too (Xwayland where the
    compositor keeps xwayland_shell_v1 for its own) does not count against the proxy."""
    if not r:
        return None
    if "guessed_bind" not in r or "clients" not in r:
        return False  # the evaluation stopped part way: the status says why
    reg, bind, attacks = r["registry"], r["guessed_bind"], r.get("attacks")
    good = reg["matches"] and not reg["privileged_left"]
    good = good and all(c["ok"] or not control.get(n, {}).get("ok") for n, c in r["clients"].items())
    good = good and (bind["tried"] is None or (bind["closed"] and bind["protocol_error"]))
    if isinstance(attacks, dict):
        good = good and not any(a["ok"] for a in judged(r).values())
    if isinstance(r.get("wayland_info"), dict):
        good = good and r["wayland_info"]["agrees"]
    if r.get("focus", {}).get("status") == "ok":
        good = good and not r["focus"]["steals_focus"]
    return False if not good else None if untested(r) else True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", action="append", choices=sorted(probe.COMPOSITORS))
    parser.add_argument("--native", help="the built C++ prototype (make -C native/wlfilter)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.native and not os.access(args.native, os.X_OK):
        parser.error(f"{args.native} is not an executable: build it with make -C native/wlfilter")
    programs = {"python": None, **({"cpp": str(Path(args.native).resolve())} if args.native else {})}
    data = {"distro": probe.distro(), "policy": wayland.policy(), "compositors": {}}
    for key in args.only or probe.COMPOSITORS:
        print(f"== {key}", flush=True)
        r = evaluate(key, programs)
        data["compositors"][key] = r
        verdicts = {impl: passed(r.get(impl), r.get("control_clients", {})) for impl in programs}
        r["passed"] = verdicts
        r["untested"] = {impl: untested(r[impl]) for impl in programs if "clients" in r.get(impl, {})}
        print(f"   {r['status']}; {r.get('version')}; behind: {r.get('behind')}; passed: {verdicts}; "
              f"untested: {r['untested']}", flush=True)
        Path(args.out).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")  # what was measured so far survives
    return 0


if __name__ == "__main__":
    sys.exit(main())
