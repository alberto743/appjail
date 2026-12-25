# Files and environment

## Where appjail keeps its files

Besides these two trees, appjail writes only the menu entries and icons you ask for (and refreshes the desktop's icon
and menu caches), and short-lived files: sockets and identity files in the runtime directory while an app runs, and
temporary files in `/tmp` (the seccomp filter of a download or attestation jail behind `pasta`, an icon being
converted).

| Path | Holds |
|---|---|
| `~/.config/appjail/apps/NAME.toml` | the manifests |
| `~/.config/appjail/.git` | the manifest history |
| `~/.local/share/appjail/apps/NAME/app.AppImage` | the pinned AppImage |
| `~/.local/share/appjail/apps/NAME/root/` | the extracted tree, with `root.sha256`, `root.tree.sha256` and `root.check.json` (the metadata at the last full check) beside it |
| `~/.local/share/appjail/apps/NAME/home/` | the app's private home, `/home/app` in the jail |
| `~/.local/share/appjail/apps/NAME/etc/` | the generated `passwd` and `group` of the jail |
| `~/.local/share/appjail/apps/NAME/icon.png` | the app's icon rewritten by appjail, made at `add` and `update`; the menu entry's icon and the window's are made from it |
| `~/.local/share/appjail/apps/NAME/pending.json` | a candidate in quarantine (and `pending.AppImage` for URL apps) |
| `~/.local/share/appjail/tools/` | the pinned helper tools |
| `~/.local/share/appjail/index/sources.json` | the registered catalog sources; an entry that is malformed is skipped (`index status` says so, `index remove` drops it) |
| `~/.local/share/appjail/index/NAME/` | per source: the current and the previous catalog (for `index rollback`), each named after its sha256, and `state.json`, which names them (hash, revision, update time and, for appjail-db, the commit): a change is committed when `state.json` is written, so an interrupted one leaves the source as it was; an earlier appjail's `current.json` and `previous.json` are not read, and the next `index update` fetches the catalog again ([no compatibility before 1.0](../decisions/project/compatibility.md)) |
| `~/.local/share/appjail/staging/` | temporary directories, removed when the step ends; one marked `.appjail-keep` is kept: it holds an original that a failed rollback could put neither back nor in `rescue/`, and the error names it |
| `~/.local/share/appjail/rescue/` | made only when an update fails and its rollback cannot put an app's previous image or tree back: it is moved here, named after the app and the time, and the error says so; appjail never deletes it ([how a swap is undone](../understand/updates/history.md)) |
| `~/.local/share/appjail/gui.json` | `appjail-gui`'s window size and list width, and the desktop's last dark or light answer, written when the window closes; safe to delete ([why here](../decisions/project/gui-look.md)) |
| `~/.local/share/appjail/locks/` | per app, `NAME.lock` (one change at a time) and `NAME.run` (held while the app runs); `.index.lock`, held while the index changes; empty, kept after `remove` ([why](../decisions/isolation/app-lock.md)) |
| `~/.local/share/appjail/run/` | per running app with `schemes`, `NAME.link`: the FIFO that `open` writes links to, made by a launch and removed when it ends; `NAME.starting`, there while that launch has not yet started its jail ([why](../decisions/desktop/url-handlers.md)) |
| `${XDG_DATA_HOME:-~/.local/share}/applications/appjail-NAME.desktop` | an app's menu entry |
| `${XDG_DATA_HOME:-~/.local/share}/icons/hicolor/*/apps/appjail-NAME.png` | its icon |
| `$XDG_RUNTIME_DIR/appjail-*`, `$XDG_RUNTIME_DIR/.flatpak/INSTANCE` | sockets and portal identity files of running apps, removed when they end |

## Environment variables appjail reads

| Variable | Effect |
|---|---|
| `APPJAIL_DATA_DIR` | replaces `~/.local/share/appjail` |
| `APPJAIL_CONFIG_DIR` | replaces `~/.config/appjail` |
| `APPJAIL_ALLOW_HOST_NETWORK` | `1`: without `pasta`, download, attestation and catalog jails share the host network (with a warning) instead of being refused; an app's jail is never affected |
| `GITHUB_TOKEN` | raises the GitHub API rate limit; sent only to `api.github.com` |
| `NO_COLOR` | no color in the output (also when `TERM=dumb` or not on a terminal) |
| `XDG_RUNTIME_DIR`, `WAYLAND_DISPLAY` | where the Wayland socket and the audio sockets are |
| `DBUS_SESSION_BUS_ADDRESS` | the session bus (only `unix:path=` addresses; otherwise `$XDG_RUNTIME_DIR/bus`) |
| `XDG_DATA_HOME`, `XDG_CONFIG_HOME` | where menu entries and icons go, and where `mimeapps.list` is read |
| `LANG` | passed to the app; `TZ` too when set |
| `TERM` | passed to an app with `raw_terminal` (or `run --raw`) when it is a plain terminal name |
| `AT_SPI_BUS_ADDRESS` | where the accessibility bus is, for an app with `accessibility` (otherwise asked of the session bus) |

No other variable of yours reaches an app: the jail's environment is cleared and rebuilt from a fixed list.

## The environment inside the app jail

| Variable | Value |
|---|---|
| `HOME`, `USER`, `LOGNAME`, `SHELL` | `/home/app`, `app`, `app`, `/bin/sh` |
| `PATH` | `/app/usr/bin:/usr/local/bin:/usr/bin:/bin` |
| `LANG`, `TZ` | yours (`C.UTF-8` when `LANG` is unset; `TZ` only when set) |
| `TMPDIR`, `XDG_RUNTIME_DIR` | `/tmp`, the jail's runtime directory |
| `APPDIR`, `APPIMAGE_EXTRACT_AND_RUN` | `/app`, `1` |
| `WAYLAND_DISPLAY`, `XDG_SESSION_TYPE` and toolkit hints (`GDK_BACKEND`, `QT_QPA_PLATFORM`, `MOZ_ENABLE_WAYLAND`, `ELECTRON_OZONE_PLATFORM_HINT`, `SDL_VIDEODRIVER`) | for a Wayland app; X11 values and `DISPLAY` for an Xwayland app; none with `display = none` |
| `DBUS_SESSION_BUS_ADDRESS`, `PULSE_SERVER`, `GTK_USE_PORTAL`, `AT_SPI_BUS_ADDRESS` | only with the grants that need them |
| `TERM`, `TERMINFO_DIRS` | with `raw_terminal` or `run --raw`: your `TERM`, and the host's terminfo directories; the `[env]` table may set them instead |
| the names in the manifest's `[env]` table | as set with `add --env` or `perms --set-env`; never one of the names above, except `TERM` and `TERMINFO_DIRS` |
