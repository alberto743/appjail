# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The window's scale, its starting size and the little it remembers between runs. No Tk here: the window passes in
what it knows (Tk's dpi, the text's line height, the screen's size, the pointer) and gets numbers back, so the size is
fixed before the window is first shown. The monitors are read from `xrandr --listmonitors` when it is installed."""

import json
import re
import shutil
import subprocess

from .. import store

# logical pixels (96 dpi), multiplied by the window's scale
DESIGN = (1200, 840)  # landscape; every page fits it without scrolling, and at 1366x768 less the margins
MINIMUM = (760, 540)  # fits an 800x600 screen less the margins
MARGIN = (40, 80)  # left to the desktop's panels and the window's title bar
LIST = (160, 360)  # the apps list: narrowest, widest at start (the user may drag it wider)
CARD_MIN = 360  # the detail pane beside the list never gets narrower
LIST_SHARE = 0.4  # at start the list takes at most this share of the page
STATE_KEYS = {"size", "list_width", "desktop_dark"}
STATE_MAX = 10000  # a saved number beyond this is not a size
LINE = 17  # the height of a line of text the layout was drawn for (DejaVu Sans 10 pt at 96 dpi), in pixels
MONITOR = re.compile(r"^\s*\d+:\s+\+?(\*?)\S*\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)")


def window_scale(dpi_scale, linespace):
    """The window's scale: Tk's own (from the screen's dpi) or the text's, whichever is larger. A desktop at 200 %
    may report 96 dpi to X clients and still have fontconfig draw text at 192: the line height tells, and the layout
    follows it. Rounded to a half, so a font with a taller line than DejaVu Sans does not change it."""
    return max(dpi_scale, round(2 * linespace / LINE) / 2, 1.0)


def parse_monitors(text):
    """[(x, y, width, height, primary)] from `xrandr --listmonitors`."""
    found = []
    for line in text.splitlines():
        m = MONITOR.match(line)
        if m:
            star, w, h, x, y = m.groups()
            found.append((int(x), int(y), int(w), int(h), star == "*"))
    return found


def read_monitors():
    """The monitors X knows of, or [] when `xrandr` is missing or says nothing usable."""
    tool = shutil.which("xrandr")
    if not tool:
        return []
    try:
        out = subprocess.run([tool, "--listmonitors"], capture_output=True, text=True, timeout=2, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_monitors(out)


def pick_monitor(monitors, pointer, screen_w, screen_h):
    """(width, height) of the monitor the window will probably open on: the one under the pointer, else the primary,
    else the first. Without monitors, a guess from the screen."""
    if not monitors:
        return monitor(screen_w, screen_h)
    px_, py = pointer
    for x, y, w, h, _ in monitors:
        if x <= px_ < x + w and y <= py < y + h:
            return w, h
    x, y, w, h, _ = next((m for m in monitors if m[4]), monitors[0])
    return w, h


def monitor(screen_w, screen_h):
    """The space one monitor probably has. X reports one screen spanning every monitor: side by side, it is more than
    twice as wide as tall, and one monitor is taken to be 16:9 at the screen's height. Monitors stacked vertically are
    not told apart."""
    if screen_w > 2 * screen_h:
        screen_w = screen_h * 16 // 9
    return screen_w, screen_h


def start_size(scale, screen_w, screen_h, saved=None, on=None):
    """(width, height, min_width, min_height) in screen pixels: the saved size or the design size, within the monitor
    `on` (width, height), or a guess from the screen."""
    w, h = on or monitor(screen_w, screen_h)
    cap_w, cap_h = w - MARGIN[0], h - MARGIN[1]
    want = saved if saved is not None else DESIGN
    min_w, min_h = (min(px(n, scale), cap) for n, cap in zip(MINIMUM, (cap_w, cap_h)))
    width = max(min(px(want[0], scale), cap_w), min_w)
    height = max(min(px(want[1], scale), cap_h), min_h)
    return width, height, min_w, min_h


def list_width(scale, asked, page_w, saved=None):
    """The apps list's starting width in screen pixels. A saved width (logical) is kept as long as the detail pane keeps
    its room; otherwise the list is as wide as its names ask, within a cap and a share of the page."""
    if saved is not None:
        return clamp_list(scale, px(saved, scale), page_w)
    lo = px(LIST[0], scale)
    hi = max(min(px(LIST[1], scale), int(page_w * LIST_SHARE)), lo)
    return max(min(asked, hi), lo)


def clamp_list(scale, width, total):
    """A divider position that leaves both the list and the detail pane their narrowest width (the list wins when
    the page is too narrow for both)."""
    lo, card = px(LIST[0], scale), px(CARD_MIN, scale)
    return max(min(width, total - card), lo)


def px(n, scale):
    """Logical pixels on this screen, rounded as the theme rounds them."""
    return max(round(n * scale), 1)


def load_state(path):
    """The saved state, or {} when there is none or it is not what appjail writes. Sizes are logical pixels."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(data, dict) or not set(data) <= STATE_KEYS:
        return {}
    state = {}
    size = data.get("size")
    if isinstance(size, list) and len(size) == 2 and all(_number(n) for n in size):
        state["size"] = tuple(size)
    if _number(data.get("list_width")):
        state["list_width"] = data["list_width"]
    if type(data.get("desktop_dark")) is bool:
        state["desktop_dark"] = data["desktop_dark"]
    return state


def save_state(path, state):
    """Write the state (best effort: a window that cannot save its size still closes)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        store.atomic_write(path, json.dumps(state, sort_keys=True) + "\n")
    except OSError:
        pass


def _number(n):
    return type(n) is int and 100 <= n <= STATE_MAX
