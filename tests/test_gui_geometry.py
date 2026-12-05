# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The window's starting size and what it remembers (gui/geometry.py). Nothing here needs a display."""

import json

import pytest

from appjail.gui import geometry


def test_a_large_screen_gets_the_design_size():
    assert geometry.start_size(1.0, 1920, 1080)[:2] == geometry.DESIGN
    assert geometry.start_size(2.0, 3840, 2160)[:2] == (2400, 1680)


def test_a_laptop_screen_keeps_the_width_and_gives_up_height():
    assert geometry.start_size(1.0, 1366, 768)[:2] == (1200, 688)


@pytest.mark.parametrize("screen", [(1024, 768), (800, 600), (1366, 768)])
def test_the_window_and_its_minimum_fit_the_screen(screen):
    w, h, min_w, min_h = geometry.start_size(1.0, *screen)
    assert min_w <= w <= screen[0] - geometry.MARGIN[0] and min_h <= h <= screen[1] - geometry.MARGIN[1]


def test_monitors_side_by_side_count_as_one():
    """X reports two 1366x768 monitors as one 2732x768 screen: the window must fit one of them."""
    assert geometry.monitor(3840, 1080) == (1920, 1080)
    assert geometry.monitor(2732, 768) == (1365, 768)
    assert geometry.start_size(1.0, 2732, 768)[0] <= 1366 - geometry.MARGIN[0]
    assert geometry.monitor(2560, 1440) == (2560, 1440)  # one wide monitor is not split


STACKED = """Monitors: 2
 0: +*DP-1 2560/597x1440/336+0+0  DP-1
 1: +HDMI-1 1920/531x1080/299+320+1440  HDMI-1
"""


def test_the_monitors_are_read_from_xrandr():
    assert geometry.parse_monitors(STACKED) == [(0, 0, 2560, 1440, True), (320, 1440, 1920, 1080, False)]
    assert geometry.parse_monitors("Monitors: 1\n 0: +screen 1920/508x1080/286+0+0  screen\n") == [(0, 0, 1920, 1080, False)]
    assert geometry.parse_monitors("") == geometry.parse_monitors("garbage\n 0: nothing\n") == []


def test_the_window_fits_the_monitor_under_the_pointer():
    """Two monitors stacked (X reports one 2560x2520 screen): the window opens on one of them and must fit it."""
    monitors = geometry.parse_monitors(STACKED)
    assert geometry.pick_monitor(monitors, (500, 2000), 2560, 2520) == (1920, 1080)
    assert geometry.pick_monitor(monitors, (500, 100), 2560, 2520) == (2560, 1440)
    assert geometry.pick_monitor(monitors, (-1, -1), 2560, 2520) == (2560, 1440)  # no pointer: the primary
    assert geometry.pick_monitor([], (0, 0), 3840, 1080) == (1920, 1080)  # no xrandr: the guess
    # the edges: a monitor's first row is its own, its last row plus one is the next one's
    assert geometry.pick_monitor(monitors, (320, 1440), 2560, 2520) == (1920, 1080)
    assert geometry.pick_monitor(monitors, (500, 1439), 2560, 2520) == (2560, 1440)
    assert geometry.monitor(2160, 1080) == (2160, 1080)  # exactly twice as wide as tall: still one monitor
    w, h = geometry.start_size(2.0, 2560, 2520, on=(1920, 1080))[:2]
    assert (w, h) == (1920 - geometry.MARGIN[0], 1080 - geometry.MARGIN[1])


@pytest.mark.parametrize(("dpi", "line", "want"), [
    (1.0, 17, 1.0), (1.04, 17, 1.04),  # DejaVu Sans at 96 dpi: Tk's own scale
    (1.0, 20, 1.0), (1.0, 16, 1.0),  # a font with a taller or shorter line does not change it
    (1.0, 33, 2.0), (1.0, 32, 2.0),  # 200 % on the desktop, 96 dpi to X: the text is twice as tall
    (1.0, 25, 1.5), (2.0, 17, 2.0), (0.8, 12, 1.0)])
def test_the_scale_follows_the_text_when_it_is_larger(dpi, line, want):
    assert geometry.window_scale(dpi, line) == want


def test_a_saved_size_is_used_within_the_screen():
    assert geometry.start_size(1.0, 1920, 1080, saved=(1500, 900))[:2] == (1500, 900)
    assert geometry.start_size(1.0, 1024, 768, saved=(1500, 900))[:2] == (984, 688)
    assert geometry.start_size(1.0, 1920, 1080, saved=(100, 100))[:2] == geometry.MINIMUM


def test_the_list_starts_as_wide_as_its_names_within_limits():
    assert geometry.list_width(1.0, 200, 1000) == 200
    assert geometry.list_width(1.0, 900, 1000) == geometry.LIST[1]  # the cap
    assert geometry.list_width(1.0, 900, 500) == 200  # a share of a small page
    assert geometry.list_width(1.0, 50, 1000) == geometry.LIST[0]
    assert geometry.list_width(1.0, 200, 1000, saved=500) == 500  # dragged wider than the cap: kept
    assert geometry.list_width(1.0, 200, 700, saved=500) == 700 - geometry.CARD_MIN  # the detail pane keeps its room


def test_the_divider_leaves_both_sides_their_room():
    assert geometry.clamp_list(1.0, 0, 1000) == geometry.LIST[0]
    assert geometry.clamp_list(1.0, 1000, 1000) == 1000 - geometry.CARD_MIN
    assert geometry.clamp_list(1.0, 300, 1000) == 300


def test_the_state_round_trips(tmp_path):
    path = tmp_path / "gui.json"
    geometry.save_state(path, {"size": [1300, 860], "list_width": 280, "desktop_dark": True})
    assert geometry.load_state(path) == {"size": (1300, 860), "list_width": 280, "desktop_dark": True}


@pytest.mark.parametrize("value", [1, 0, "true", None, [True]])
def test_a_dark_setting_that_is_not_a_boolean_is_dropped(tmp_path, value):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"list_width": 280, "desktop_dark": value}))
    assert geometry.load_state(path) == {"list_width": 280}


@pytest.mark.parametrize("text", [
    "", "not json", "[]", '"x"', json.dumps({"size": [1300, 860], "extra": 1}), "\xff",
])
def test_a_state_that_appjail_did_not_write_is_ignored(tmp_path, text):
    path = tmp_path / "gui.json"
    path.write_bytes(text.encode("latin-1"))
    assert geometry.load_state(path) == {}


@pytest.mark.parametrize("value", [[1300], [1300, "860"], [-5, 860], [10 ** 9, 860], [True, 860], [1300.5, 860], "1300x860"])
def test_a_size_that_is_not_one_is_dropped(tmp_path, value):
    path = tmp_path / "gui.json"
    path.write_text(json.dumps({"size": value, "list_width": 280}))
    assert geometry.load_state(path) == {"list_width": 280}


def test_a_missing_state_is_empty_and_a_failed_save_is_quiet(tmp_path):
    assert geometry.load_state(tmp_path / "none.json") == {}
    (tmp_path / "file").write_text("")
    geometry.save_state(tmp_path / "file" / "gui.json", {"list_width": 280})  # its directory cannot exist
