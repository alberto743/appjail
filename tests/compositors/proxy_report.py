# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The tables of docs/compositor-assessment/ASSESSMENT.md for the filtering Wayland proxy, from the results files of
proxy.py and synth.py:

    python3 tests/compositors/proxy_report.py [DIRECTORY]

Prints, per system, one row per compositor; run it in a guest (or the tooling container) and paste the output.
"""

import json
import sys
from pathlib import Path

SYSTEMS = ("debian-13", "ubuntu-26.04", "fedora-45")
ORDER = ["weston", "sway", "labwc", "wayfire", "cage", "hyprland", "kwin", "mutter", "gnome-shell", "muffin", "cinnamon",
         "plasmashell"]


def load(directory, kind, system):
    path = Path(directory) / f"{kind}-{system}.json"
    return json.loads(path.read_text())["compositors"] if path.exists() else {}


def mark(value):
    return {True: "yes", False: "**no**", None: "–"}[value]


def row(key, check, synth):
    c, s = check.get(key, {}), synth.get(key, {})
    if c.get("status") != "ok":
        return f"| {key} | {c.get('status', 'no result')} | | | | | | |"
    py = c["python"]
    hidden, capped = len(py["registry"]["hidden"]), len(py["registry"]["capped"])
    attacks = [k for k, v in (py.get("attacks") or {}).items() if isinstance(v, dict) and v.get("ok")]
    bind = py["guessed_bind"]
    refused = "–" if bind["tried"] is None else mark(bind["closed"] and bind["protocol_error"])
    focus = "–"
    if "focus_direct" in c and c["focus_direct"].get("status") == "ok":
        focus = f"{'taken' if c['focus_direct']['steals_focus'] else 'kept'} → {'taken' if py['focus']['steals_focus'] else 'kept'}"
    differs = "–"
    if s.get("status") == "ok" and "python" in s and "direct" in s:
        same = all(not s[i].get("differs_from_direct") for i in ("python", "cpp") if i in s)
        frames = s["direct"]["windows"]["frames"]
        differs = mark(same) + ("" if frames and frames[0] else " (no frames even straight)")
    elif s.get("status", "").startswith("error"):
        differs = "compositor broken even straight"
    latency = "–"
    if s.get("direct"):
        t = lambda i: s[i]["timing"]["sync_us"] if i in s and "timing" in s[i] else "–"
        latency = f"{t('direct')} / {t('python')} / {t('cpp')}"
    return (f"| {key} | {hidden} | {capped} | {mark(c['passed']['python'])} / {mark(c['passed'].get('cpp'))} | {refused} | "
            f"{focus} | {', '.join(attacks) or 'none'} | {differs} | {latency} |")


def main(argv):
    directory = argv[1] if len(argv) > 1 else str(Path(__file__).resolve().parents[2] / "docs" / "compositor-assessment")
    for system in SYSTEMS:
        check, synth = load(directory, "proxy", system), load(directory, "proxy-synth", system)
        print(f"\n**{system}**\n")
        print("| Compositor | Hidden | Capped | Passes (Python / C++) | Guessed bind | Focus: straight → proxied | "
              "Attacks that worked | Synthetic clients as straight | Sync round trip µs: straight / Python / C++ |")
        print("|---|---:|---:|---|---|---|---|---|---|")
        for key in ORDER:
            print(row(key, check, synth))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
