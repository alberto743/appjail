# Menu entries and opening files

*Part of [Desktop access](index.md). Previous: [network](network.md).*

## What it is

Desktops build their application menu from **desktop entries**, `.desktop` files in `~/.local/share/applications` and
the system directories. An entry names the app, its icon, its categories, the command to run (`Exec`), additional
actions, and the file types (`MimeType`) it can open, which makes it appear under "Open with" in file managers. Icons
come from **icon themes**, image files the desktop shell and file manager load themselves.

An AppImage usually carries its own desktop entry and icon.

## Why it matters

A desktop entry is executed by the desktop, outside any jail: its `Exec`, `TryExec` and actions are commands, and its
file types decide what it is offered to open. Copying the AppImage's own entry into your menu would let the app choose
what runs when you click it. Its icon is decoded by the desktop's image loaders, also outside any jail, and crafted
images are a known way to attack such loaders. An app registered as the default for a type would receive files you never
meant to give it.

## How appjail uses it

- **Generated, never copied.** `appjail desktop NAME` (or `add --desktop`) writes the entry itself. From the AppImage's
  file it takes only display text (name, comment, generic name, categories, keywords), cleaned and capped, and adds
  " (appjail)" to the name so an app cannot pose as a host app. The command is always appjail's own: `appjail run NAME`,
  or `appjail open` with file types or schemes (below). Only files
  carrying appjail's marker are ever replaced or deleted. An entry carries what you allowed one app (files opened
  read-write, the links it handles), so `add` deletes the entry an earlier app of the same name left behind (one removed
  outside appjail), and `open` deletes it when no app of that name is installed.
- **File types are opt-in.** Nothing is registered unless you pick types the app declares, and only types that pass a
  filter can be picked: at most 32, and none of the usual types of executables, scripts and installers (a list of names,
  so a type it does not have passes). URL schemes are a separate opt-in, below.
  appjail never makes an app the default for anything; with types, the entry runs `appjail open NAME -- FILE...`.
- **Links are a second opt-in.** An app may be given a list of schemes (`schemes`, `--scheme` and `perms --add-scheme`);
  the entry registers those that the app's own entry also declares, and runs `appjail open NAME -- %U`. When the app is
  running and only links are opened (a file with them starts a second jail), `open` writes the checked link to a FIFO
  that a small relay inside the jail reads, and the relay starts `AppRun LINK` there, so a single-instance app finds its
  running instance; otherwise the link is checked again against the manifest the new launch reads, so a scheme revoked
  meanwhile is refused. When two links arrive together and no instance runs, the first launch takes the relay and the
  other sends its link there instead of starting a second instance. That link waits until the first launch has started
  its jail (30 seconds at most); if the first launch fails before that, the other starts the app with its link itself. A
  link is refused if the app's manifest changed during the wait (a scheme revoked, another app under the name): open it
  again. The jail counts as started a moment before the app runs in it, so a link handed over is lost when the app then
  fails to start, and also while the jail ends ([why](../../decisions/desktop/url-handlers.md)). Files cannot be handed
  to a running app.
  Decision: [Links reach a running app through a relay](../../decisions/desktop/url-handlers.md).
- **Opening binds one file.** `appjail open` grants each file alone for that run, read-only unless the entry was created
  with `--rw`, with the same path checks as any grant. Choosing the file in the file manager is the consent, as in the
  portal's file chooser. A `file://` URL is decoded to the bytes of the name, so a name that is not UTF-8 opens that
  file and not another; a link keeps its bytes the same way on its way through the relay.
- **Only its own files.** An entry without appjail's marker is never replaced or deleted, and neither are the icons
  that go with its name. An entry or icon that cannot be written is reported; the app stays installed or updated.
- **Icons are rewritten.** A PNG icon is rebuilt by appjail's own code without decoding a pixel: its structure checked,
  its data inflated to exactly the size its header states, and only the essential chunks written. An SVG icon is first
  rendered to PNG by `rsvg-convert` in a jail without network, then rebuilt the same way. This happens at `add` and
  `update`, with or without a menu entry, and the result is kept beside the app; the entry's icon is a copy of it. The
  window (`appjail-gui`)
  shows the rebuilt icon by decoding it in Python and handing Tk a new PNG of its own, so Tk never reads
  the app's bytes: [A drawn theme for the window](../../decisions/project/gui-look.md).

## Connections

- Opening a file uses the same grant code as `run --file`: [the filesystem view](../isolation/filesystem.md).
- Text from the AppImage goes through the same cleaner as everything else:
  [untrusted text](../acquisition/untrusted-text.md).
- Decisions: [Menu entries are written by appjail](../../decisions/desktop/menu-entries.md),
  [Icons rewritten, not decoded](../../decisions/desktop/icons.md).

## Limits

- No default applications or per-type actions. A file opened while the app runs starts a second jail (links are relayed,
  files are not).
- The relay is a Python script run by the host's `/usr/bin/python3` inside the jail; without it, an app with `schemes`
  is refused.
- A running instance keeps the schemes it started with. A link of a scheme granted since then is refused by its relay
  (with a line in the app's error output) until the app is restarted, even though `open` accepted it.
- A link goes to the running instance with the permissions that one started with: one you removed since then ends when
  the app is closed, not when a link arrives.
- A loader bug triggered by the pixel values of a well-formed image is not removed by the rewrite.
- An app with `display = none` gets no entry, since it would start invisibly.

## References

- freedesktop.org, [Desktop Entry Specification](https://specifications.freedesktop.org/desktop-entry/latest/),
  [Icon Theme Specification](https://specifications.freedesktop.org/icon-theme/latest/),
  [Shared MIME-info Database](https://specifications.freedesktop.org/shared-mime-info/latest/).
- W3C, [Portable Network Graphics (PNG) Specification](https://www.w3.org/TR/png-3/).
