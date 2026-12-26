# A drawn theme for the window

*Decision on [the project](index.md).*

**Context.** The window used ttk's default theme: gray, square, with every action in one grid of buttons. It looked
older than the desktop around it, and the standard-library rule of [the window](gui.md) still applies: no toolkit or
theme package from PyPI, no image files beyond appjail's own (its logo, and the images it draws).

**Options.** Keep a stock ttk theme and only change the layout; add a theme package (rejected with the toolkits); draw
the theme's images in Python at start-up.

**Decision.** `gui/theme.py` builds a light and a dark palette on ttk's `clam` theme, with rounded buttons, fields,
cards, chips, check boxes, radio buttons and a switch. The images are drawn by `gui/icons.py` with antialiased shapes
and written as small PNGs, drawn ahead of time at the usual scales (below). The window has a sidebar with one page
per area (Apps, Add, Search, Tools), a detail pane for the selected app with its grants as chips and its actions in
groups, and an output pane that opens when a command runs and colors errors, warnings and notes. It still builds the
same command lines and runs the same CLI.

- **Dark or light** follows the desktop: at start the window reads `color-scheme` from the Settings portal
  (`org.freedesktop.portal.Settings.ReadOne`, with `dbus-send`, a one-second limit) on a thread. The answer is kept in
  `gui.json` when the window closes, and the next start uses it at once and follows a different answer when it comes
  (a desktop switched since then costs one change of theme after the window is shown). Only a first start, with no
  answer kept, waits a quarter of a second for it, and starts light without one. Before, every start waited, and
  where the portal does not answer (the test guests, a desktop without one) every start paid the full quarter of a
  second: with the answer kept, the window shows in 0.48 s instead of 0.78 s in the Debian guest with 30 apps. The
  switch in the sidebar changes the theme for the session and is not saved: what is kept is the desktop's answer, and
  a late answer no longer changes the theme once the switch was used.
- **Nothing slow on the drawing thread.** Commands already ran on a worker thread; searching the catalogs (each search
  reads them) and reading an app's portal grants from the session bus now do too, so a large catalog or a slow bus never
  freezes the window. One search works at a time, and the newest asked for meanwhile runs next: a worker for each
  request would multiply the memory and processor time of large catalogs.
- **Its own dialogs.** Tk's stock message box, text prompt and file chooser ignore the theme on X11 (gray, square,
  light in dark mode), so the window has its own: a notice, a one-line prompt and a chooser (`gui/files.py`) with
  places, folders first, a pattern such as AppImages, and hidden files on request. Names are shown cleaned of control
  characters; the path returned is the real one.
- **App icons** are the copies `add` and `update` keep beside each app, already rewritten by `pngclean`
  ([icons](../desktop/icons.md)), so an app without a menu entry has its icon too (before, only `desktop` made one). The
  window decodes that file in Python, scales it and encodes a new PNG; Tk only ever decodes images appjail wrote. The
  decoding runs on a thread, since a large icon takes a moment in Python, and starts once the window is shown: the
  decoder holds the interpreter while it runs, so every Tk call of the window waits for it, and started earlier it
  held the window back (with 30 apps and 20 icons in the Debian guest, shown after 1.5 s instead of 0.76 s; 2.4 s
  instead of 1.1 s at 200 %). An app without an icon gets a stand-in, a rounded square in a color chosen by its name;
  the apps with the same color share one image.
- **An update seen is marked in the list.** An app with a pending release (`pending.json`, written by `update`) has an
  amber dot with a darker rim on the top-left corner of its list icon, the same in both themes so it shows on any
  icon, and the page's subtitle counts these apps in words, so the color is not the only sign. The window reads what
  the last `update` recorded and never asks GitHub itself: the 60 requests an hour are shared, and a check at every
  start would spend them unasked.
- **A fixed starting size, shown once.** The window starts at 1200x840 (at 96 dpi, scaled with the screen), a
  landscape shape, within the screen less 40 pixels across and 80 down for the desktop's panels and the title bar. The
  size is set before the window is first shown, so it is mapped once and never resized while it settles. The 0.7.1 and
  0.7.2 windows measured their pages instead, by showing each one and letting the window grow to it: rows that wrap
  (the Add form's fields, the buttons) ask for more height the narrower they are, so the measure was taken twice, at
  two widths. Every step resized a window already on screen, and under a window manager it was placed, moved and
  resized up to eight times in its first second, sometimes from one monitor to the other (measured with mutter and two
  virtual monitors). Measuring a hidden window does not work: Tk lays out nothing in a window that was never shown. X
  reports every monitor as one screen (two monitors stacked, 2560x1440 above 1920x1080, are one 2560x2520 screen), so
  the window reads the monitors from `xrandr --listmonitors` and fits the one under the pointer (else the primary).
  Without `xrandr`, a screen more than twice as wide as tall is taken as monitors side by side, each 16:9 at its
  height; monitors stacked one above the other are then not told apart.
- **The scale follows the text.** Sizes are pixels at 96 dpi, multiplied by a scale. Tk's own scale comes from the
  dpi X reports, but GNOME at 200 % tells X clients 96 dpi while fontconfig draws their text at 192: the text was
  twice as tall in a layout that was not, and the Apps and Add pages needed 1041 and 1204 pixels in a window of 840.
  So the scale is the larger of Tk's and the text's line height over 17 pixels (DejaVu Sans 10 pt at 96 dpi, which
  the layout was drawn for), rounded to a half: a font with a taller line (Noto Sans: 20) leaves it at 1, text at
  192 dpi makes it 2 and the window 2400x1680. Comparing a font asked for in points with one asked for in pixels does
  not tell: Tk turns pixels into points, and both double.
- **The theme is drawn in a fraction of a second.** The images are painted pixel by pixel in Python, which took about
  1.1 s of a 1.3 s start at 100 %, four times that at 200 %. A rounded frame is the same all along its straight edges,
  so only a frame just large enough for its corners is painted, and its middle row and column are repeated to the
  size asked for: the same pixels, and the window shows in about 0.45 s (0.6 s at 200 %) with a few apps. Measured
  from the command to the window on screen with 30 apps, a quarter of a second of it was the wait for the desktop's
  dark-mode answer when the portal does not give one (now only at a first start, see above).
- **And drawn once, not at every start.** The images depend only on appjail's code, the palette and the scale, so
  `tests/drawn_images.py` draws all of them ahead of time, at the scales of common screens (1, 1.25, 1.5, 1.75, 2, 2.5
  and 3) and in both palettes, into `gui/drawn.zip`; `gui/drawn.py` reads an image from there and draws only one it
  does not find (another scale). The list is not kept by hand: the script builds the real window at each scale and
  records every image it asks for. The archive carries a digest of `gui/icons.py` and is ignored when the drawing code
  changed since it was written, so a stale copy is never shown; `tests/test_gui_drawn.py` fails until it is written
  again. Measured in the Debian guest with 30 apps, the window shows 0.11 to 0.16 s sooner at 100 % and 0.4 to 0.47 s
  sooner at 200 % (about 0.7 s at both), and switching light and dark at 200 % takes 0.09 s instead of 0.29 s. The
  archive is 743 images, 576 KB (about 330 KB as git and the wheel compress it); each change to the look adds a new
  copy to the history. Rejected: a cache written in the user's data directory at the first start (a first start as
  slow as before, and a file to invalidate), and only the scales 1 and 2 (2.5 and 3 are 200 KB of it, but a 4K laptop
  panel at 250 % would draw again at every start). An app's own icon is never stored: it changes with the app.
- **Every page fits from a 1366x768 screen up.** There the window starts at 1200x688; the pages' heights, measured in
  the Debian guest (DejaVu Sans, Tk 8.6) with the Catalogs card open and the tallest app's detail pane:

  | page | needs at 1200 px wide | room at 1366x768 | room at 1920x1080 |
  | --- | --- | --- | --- |
  | Apps | 557 | 646 | 798 |
  | Add, one column | 723 | 646 | 798 |
  | Add, two columns | 633 | 646 | 798 |
  | Search | 590 | 646 | 798 |
  | Tools | 259 | 646 | 798 |

  So the Add form takes two columns from 1100 pixels of window (Source and Access on the left, Permissions on the
  right; the other split, Access alone on the right, made the left column 806 pixels tall), and back to one below 1060.
  The choice is made before the window is shown, from its starting width. The list editors of the Access card put
  their buttons beside the list and show their hint inside the empty entry, to fit half a page.
- **Small screens, down to 800x600.** Where the screen is shorter, the Add form and the app's detail pane scroll (the
  Add… button stays in view); where it is narrower, rows of buttons and fields wrap instead of being cut off, and below
  900 pixels the action groups lose their names. The Catalogs card on the Search page is closed until opened, and the
  permissions editor shows one list at a time, as the Add page does (about 700x550, where it was 1014x765). A 1920x1080
  screen at 200 % scaling is 960x540 and fits. A phone-sized screen would need a different, single-column layout; it is
  not attempted.
- **The apps list has a divider.** The list starts as wide as its longest name (at most 360 pixels and 40 % of the
  page) and the divider beside it can be dragged; the name column follows. It never hides the list (160 pixels) nor
  squeezes the detail pane below 360.
- **The window remembers its size and the divider** in `~/.local/share/appjail/gui.json`, written when the window is
  closed (not when it is killed) and read at the next start, within the screen. A maximized window keeps the size it
  had before. The file is not in `~/.config/appjail`, whose history records every change to the apps' manifests; a
  window's size is not one. A file appjail did not write (another shape, a number out of range) is ignored.

**Rejected.** A theme from PyPI, for the standard-library rule. Tk's own decoder for app icons: it would read bytes an
app chose, in the host process, with no limit but the file's. Sizing the window from its pages at start (0.7.1, 0.7.2):
the window flashed and jumped while it measured them. Restoring the window's position: the window manager places a new
window on the monitor in use, and a saved position can be on a monitor that is gone.

**Consequences.** The look is the same on every desktop rather than the desktop's own theme. Tk draws a 9-slice image by
tiling its middle and, on X11, blends each tile through the X server, so the images are drawn larger than their corners
need (a small middle made each widget take about 10 ms to draw). Fonts are the first of Inter, Cantarell, Noto Sans,
Ubuntu and DejaVu Sans that is installed, at the size Tk already uses.

**Revisit when** Tk follows the desktop's theme and color scheme by itself, or the window needs an image appjail cannot
draw.
