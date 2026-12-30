# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Synthetic clients (tests/wlsynth.py) on real compositors, straight and through both implementations of the filtering
proxy (wlproxy.py and the C++ prototype), side by side:

    make -C native/wlfilter && python3 tests/compositors/synth.py --native native/wlfilter/wlfilter --out FILE.json [--only NAME]...

On each compositor of probe.COMPOSITORS, started headless as the survey starts it, the same sessions run on the socket an
app would get (the restricted one where there is one) and through each proxy in front of it, unjailed (the jail is
measured by proxy.py):

* windows: several clients at once each map an xdg_toplevel and draw frames into wl_shm buffers of a memfd pool (fds),
  waiting for each frame callback; the frames done must be the same through a proxy as straight;
* ids: wl_region objects made and destroyed by the hundred, so the compositor frees ids with delete_id and the client
  reuses them; where gtk_shell1 has the request, a gtk_surface1 is released and its id reused for a wl_surface, whose frame
  request has the opcode of gtk_surface1.present: it must not be dropped (the frame callback comes);
* errors: a request to an object that does not exist gets the compositor's own wl_display.error, the same through a
  proxy; a title in a message of the largest size libwayland takes (4 KiB) passes;
* many clients: connections opened at once, each with a round trip; malformed clients (bad header, object 0, a bind to a
  hidden global) are ended by the proxy and the compositor and the other clients carry on;
* time: connect and registry, sync round trip, frame interval, and the CPU the proxy used.

*-compositors guests only. Each result says whether the compositor survived.
"""

import argparse
import contextlib
import json
import os
import statistics
import struct
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]

import probe

from appjail import wayland, wlproxy
from tests import wlsynth as ws

FRAMES = 40
CLIENTS = 4
REGIONS = 400
MANY = 24
NEXT = 3  # a raw client's next id after its registry (2): libwayland servers take new ids only in order
GTK_RELEASE_VERSION = 4  # gtk_surface1.release is there since version 4 of gtk_shell1; one of version 3 (Muffin, Wayfire) refuses it
LIBWAYLAND_MAX = 4096  # the largest message libwayland's connection buffer takes by default (the wire allows 65532)


def windows(path, proto):
    """CLIENTS clients at once, each drawing FRAMES frames: {"frames": [...], "interval_ms": median, "errors": [...]}."""
    frames, intervals, errors = [], [], []

    def one(i):
        w = None
        try:
            c = ws.WlClient(path, proto)
            w = ws.Window(c, 64 + i, 48, title=f"appjail synthetic {i}")
            t = time.perf_counter()
            for _ in range(FRAMES):
                w.frame(timeout=3)
                intervals.append(time.perf_counter() - t)
                t = time.perf_counter()
            w.close()
            c.close()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{type(e).__name__}: {e}"[:160])
        finally:
            frames.append(w.frames if w else 0)  # also of a client that failed: the count is what is compared

    threads = [threading.Thread(target=one, args=(i,)) for i in range(CLIENTS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    return {"frames": sorted(frames),
            "interval_ms": round(statistics.median(intervals) * 1000, 2) if intervals else None, "errors": errors}


def ids(path, proto):
    """Regions made and destroyed, ids reused; the gtk_surface1 id reused for a wl_surface whose frame must come."""
    out = {}
    c = ws.WlClient(path, proto)
    try:
        comp = c.bind("wl_compositor", 4)
        highest = 0
        for _ in range(REGIONS // 50):
            regions = [c.request(comp, "create_region", "wl_region") for _ in range(50)]
            for r in regions:
                c.request(r, "add", 0, 0, 10, 10)
                c.destroy(r)
            highest = max(highest, *regions)
            c.roundtrip()
        out["regions"] = REGIONS
        out["highest_id"] = highest  # ids reused: far below REGIONS
        if "gtk_shell1" in c.globals and c.globals["gtk_shell1"][1] < GTK_RELEASE_VERSION:
            out["gtk_id_reused"] = f"unsupported: gtk_shell1 version {c.globals['gtk_shell1'][1]} has no gtk_surface1.release"
        elif "gtk_shell1" in c.globals:
            name, version = c.globals["gtk_shell1"]
            shell = c.request(c.registry, "bind", name, ("gtk_shell1", min(version, 5)))
            surface = c.request(comp, "create_surface", "wl_surface")
            gtk = c.new_id("gtk_surface1")
            c.peer.send(wlproxy.message(shell, wlproxy.GTK_SHELL_GET_GTK_SURFACE, ws.u32(gtk, surface)))
            c.peer.send(wlproxy.message(gtk, 5))  # gtk_surface1.release (a destructor: the compositor frees the id)
            c.roundtrip()
            out["gtk_id_freed"] = gtk in c.free
            # a mapped window whose wl_surface takes the freed id: its frame request has opcode 3, as gtk_surface1.present
            w = ws.Window(c, reuse=gtk)
            out["gtk_id_reused"] = w.surface == gtk
            try:
                for _ in range(3):
                    w.frame(timeout=5)
                out["frame_on_reused_id"] = True
            except (TimeoutError, ws.ProtocolError, EOFError) as e:
                out["frame_on_reused_id"] = f"{type(e).__name__}: {e}"[:120]
            w.close()
        c.roundtrip()
        out["ok"] = True
    except Exception as e:  # noqa: BLE001
        out["ok"] = f"{type(e).__name__}: {e}"[:160]
    finally:
        c.close()
    return out


def errors(path, proto):
    """The compositor's error for a request to an object that does not exist; a title in a 4 KiB message."""
    out = {}
    c = ws.WlClient(path, proto)
    try:
        c.peer.send(wlproxy.message(4000, 0))
        c.roundtrip(timeout=5)
        out["unknown_object"] = "no error"
    except ws.ProtocolError as e:
        obj, code, _text = e.args[0]
        out["unknown_object"] = [obj, code]
    except (EOFError, TimeoutError) as e:
        out["unknown_object"] = f"{type(e).__name__}"
    finally:
        c.close()
    c = ws.WlClient(path, proto)
    try:
        w = ws.Window(c, title="t" * (LIBWAYLAND_MAX - 8 - 4 - 1))  # set_title of exactly LIBWAYLAND_MAX bytes
        w.frame(timeout=5)
        out["largest_title"] = True
        w.close()
    except Exception as e:  # noqa: BLE001
        out["largest_title"] = f"{type(e).__name__}: {e}"[:120]
    finally:
        c.close()
    return out


def many(path, hidden_name):
    """MANY clients at once with a round trip each, and malformed ones among them; then a new client still works."""
    ok, bad = [], []
    peers = [ws.Peer(path, timeout=10) for _ in range(MANY)]
    try:
        for i, p in enumerate(peers):
            p.send(ws.get_registry(2))
            if i % 6 == 5:
                kind = (i // 6) % 3
                if kind == 0:
                    p.send(struct.pack("=II", 3, 4 << 16))
                elif kind == 1:
                    p.send(wlproxy.message(0, 0, bytes(4)))
                elif hidden_name is not None:
                    name, interface = hidden_name
                    p.send(ws.bind(2, name, interface, 1, 40))
                else:
                    p.send(wlproxy.message(0, 0, bytes(4)))
        for i, p in enumerate(peers):
            if i % 6 == 5:
                _, ended = p.closed(10)
                bad.append(ended)
            else:
                ok.append(p.roundtrip(callback=NEXT) is not None)
        with ws.Peer(path) as after:
            after.send(ws.get_registry(2))
            still = after.roundtrip(callback=NEXT) is not None
    finally:
        for p in peers:
            p.close()
    return {"clients_ok": sum(ok), "clients": len(ok), "malformed_ended": sum(bad), "malformed": len(bad), "after": still}


def timing(path):
    connects, syncs = [], []
    for _ in range(50):
        t = time.perf_counter()
        with ws.Peer(path) as p:
            p.send(ws.get_registry(2))
            p.roundtrip(callback=NEXT)
        connects.append(time.perf_counter() - t)
    with ws.Peer(path) as p:
        for _ in range(1000):
            t = time.perf_counter()
            p.roundtrip(callback=2)  # no registry here: 2 is the next id, freed by delete_id after each
            syncs.append(time.perf_counter() - t)
    return {"connect_ms": round(statistics.median(connects) * 1000, 3), "sync_us": round(statistics.median(syncs) * 1e6, 1),
            "sync_p99_us": round(sorted(syncs)[int(len(syncs) * 0.99)] * 1e6, 1)}


def sessions(path, proto, hidden_name, proxy=None):
    cpu0 = proxy.cpu() if proxy else 0.0
    out = {"timing": timing(path), "windows": windows(path, proto), "ids": ids(path, proto), "errors": errors(path, proto),
           "many": many(path, hidden_name)}
    if proxy:
        out["proxy_cpu_s"] = round(proxy.cpu() - cpu0, 3)
        out["proxy_rss_peak_kib"] = proxy.status("VmHWM")
        out["proxy_alive"] = proxy.alive()
        out["proxy_warnings"] = [line for line in proxy.lines if line.startswith("warning")][:10]
    return out


def same(direct, proxied):
    """What must match between the straight run and a proxied one (frames, ids, errors, many clients)."""
    keys = []
    w, v = direct["windows"], proxied["windows"]
    if (w["frames"], len(w["errors"])) != (v["frames"], len(v["errors"])):  # all the frames may be there and a client's end still fail
        keys.append("windows")
    for k in ("ok", "gtk_id_reused", "frame_on_reused_id"):
        if direct["ids"].get(k) != proxied["ids"].get(k):
            keys.append(f"ids.{k}")
    if direct["errors"] != proxied["errors"]:
        keys.append("errors")
    m = proxied["many"]
    if m["clients_ok"] != m["clients"] or m["malformed_ended"] != m["malformed"] or not m["after"]:
        keys.append("many")
    return keys


def evaluate(key, programs, proto):
    packages, argv_for, extra = probe.COMPOSITORS[key]
    result = {"version": probe.package_version(*packages)}
    if not probe.installed(argv_for(None)):
        result["status"] = "not installed"
        return result
    with probe.Session() as session, open(session.rt / "compositor.log", "w") as logfile, contextlib.ExitStack() as stack:
        before = probe.sockets(session.rt)
        proc = subprocess.Popen(argv_for(session), env=session.env(extra), stdout=logfile, stderr=logfile, start_new_session=True)
        stack.callback(probe.stop, proc)
        try:
            display = probe.wait_for_display(proc, session.rt, before)
            if display is None:
                result["status"] = "did not start"
                return result
            time.sleep(probe.SETTLE.get(key, 0.0))
            env = {"XDG_RUNTIME_DIR": str(session.rt), "WAYLAND_DISPLAY": display}
            upstream = None
            if wayland.MANAGER in probe.registry(session.rt, display):
                upstream = stack.enter_context(wayland.RestrictedSocket(env, app_id="synth"))
            result["behind"] = "restricted" if upstream else "own"
            upstream = upstream or str(session.rt / display)
            with ws.Peer(upstream) as p:  # a hidden global to guess, by its real name
                p.send(ws.get_registry(2))
                offered = ws.registry_view(p.roundtrip(callback=NEXT), 2)
            hidden = sorted((n, i) for n, (i, v) in offered.items() if not wlproxy.Policy(wayland.policy()).shown(i, v))
            result["status"] = "ok"
            result["direct"] = sessions(upstream, proto, None)
            for impl, argv in programs.items():
                with ws.ProxyProcess(argv, upstream, session.rt) as p:
                    r = result[impl] = sessions(p.path, proto, hidden[0] if hidden else None, p)
                r["differs_from_direct"] = same(result["direct"], r)
                if proc.poll() is not None:
                    break
            result["survived"] = proc.poll() is None
        except Exception as e:  # noqa: BLE001  (one compositor must not stop the others)
            result["status"] = f"error: {type(e).__name__}: {e}"
            result["traceback"] = traceback.format_exc()[-1500:]
            result["survived"] = proc.poll() is None
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", action="append", choices=sorted(probe.COMPOSITORS))
    parser.add_argument("--native", help="the built C++ prototype (make -C native/wlfilter)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.native and not os.access(args.native, os.X_OK):
        parser.error(f"{args.native} is not an executable: build it with make -C native/wlfilter")
    programs = {"python": ws.command("python"), **({"cpp": [str(Path(args.native).resolve())]} if args.native else {})}
    proto = ws.Protocol()
    data = {"distro": probe.distro(), "frames": FRAMES, "clients": CLIENTS, "compositors": {}}
    for key in args.only or probe.COMPOSITORS:
        print(f"== {key}", flush=True)
        r = evaluate(key, programs, proto)
        data["compositors"][key] = r
        summary = {impl: (r[impl]["differs_from_direct"], r[impl]["timing"]["sync_us"], r[impl].get("proxy_cpu_s"))
                   for impl in programs if impl in r}
        print(f"   {r['status']}; {r.get('version')}; direct sync {r.get('direct', {}).get('timing', {}).get('sync_us')} us; "
              f"frames {r.get('direct', {}).get('windows', {}).get('frames')}; (differs, sync us, cpu s): {summary}; "
              f"survived {r.get('survived')}", flush=True)
        Path(args.out).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
