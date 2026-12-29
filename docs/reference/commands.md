# Commands

Every command and option of `appjail`, as `appjail COMMAND --help` lists them. Everything after `--` on the command line
belongs to the app (`appjail run lagrange -- --help`). Commands that change or delete something ask first, and the
answer defaults to No; the exceptions are listed in [Output](output.md) under "Confirmations".

## Installing and removing

### `add`

```
appjail add owner/repo [options]
appjail add --file PATH [options]
appjail add --url URL [options]
```

| Option | Effect |
|---|---|
| `source` | a GitHub `owner/repo` (not with `--file` or `--url`) |
| `--file PATH` | install this local AppImage instead of a GitHub release |
| `--url URL` | install the AppImage at this https URL instead of a GitHub release |
| `--sha256 HEX` | with `--file` or `--url`: the hash the publisher gives; a mismatch aborts, a match makes it tier 4 |
| `--max-size MIB` | with `--url`: refuse to download more than this (default 1024, at most 2048) |
| `--allow-private-redirects` | with `--url`: also follow redirects to private network addresses (the LAN, loopback), refused by default |
| `--name NAME` | the app's local name (default: from the repository or the file) |
| `--prerelease` | allow pre-releases (the app then follows the `prerelease` channel) |
| `--tag TAG` | install this release instead of the latest; the app is then pinned |
| `--allow PERMISSION` | grant `network`, `network_host`, `audio`, `mic`, `gpu`, `camera`, `portals`, `userns`, `linger`, `full_wayland`, `raw_terminal`, `devel` or `accessibility`; repeatable |
| `--dir PATH[:ro\|:rw]` | let the app see this directory, read-only unless `:rw`; repeatable |
| `--dbus NAME` | let the app talk to this session-bus name through the filtering proxy; repeatable |
| `--dbus-own NAME` | let the app own this session-bus name; repeatable |
| `--portal NAME` | also allow this privileged portal interface (needs `--allow portals`); repeatable |
| `--scheme SCHEME` | offer the app as a handler of this URL scheme (stored in lower case, never `file`); repeatable. The menu entry made by `--desktop` or `desktop` registers it if the app's own entry declares it |
| `--env NAME=VALUE` | set an environment variable of the app, in the manifest's `[env]` (plain text: no secrets); repeatable. The same names are refused as for `perms --set-env` |
| `--audio-mode pipewire\|pulse` | with `--allow audio`: the private graph (default) or the host's Pulse socket |
| `--display none\|wayland\|xwayland\|xwayland-rootful` | the display mode (default `wayland`) |
| `--display-size WxH` | with `--display xwayland-rootful`: the size of its window (default 1280x800) |
| `--memory-max SIZE` | limit the app's memory, in systemd's syntax (`2G`, `512M`, `50%`) |
| `--cpu-quota PERCENT` | limit the app's CPU (`200%` is two CPUs) |
| `--tasks-max N` | limit the app's processes and threads (`512`, `20%`) |
| `--desktop` | also create a menu entry |
| `--mime TYPE` | with `--desktop`: offer the app for this file type; repeatable |
| `--mime-all` | with `--desktop`: offer every file type the app declares, minus refused ones |
| `--rw` | with `--desktop`: files opened from the menu are writable |

An option that does not apply to the chosen source is refused, never ignored.

### `remove`

`appjail remove APP [--yes]`: delete the app, its private home and its menu entry, and try to delete its portal
grants and decisions: when the portal services do not answer, the removal goes on and says which step failed (also for
an app that no longer has `portals`, which may have had it before); `appjail portals APP --revoke-all` retries both
later.
Directories the app made unreadable are opened up first; if anything cannot be deleted the command fails, names the path
and keeps the manifest, so it can be repeated. Refused while the app runs: close it first.

### `reset`

`appjail reset APP [--yes]`: delete the app's private home (its settings and data), keeping the app, its manifest, its
permissions and its menu entry. The next run starts with an empty home.
If anything in the home cannot be deleted the command fails instead of reporting success. Refused while the app runs:
close it first. Document-portal grants are kept (`appjail portals APP` lists and revokes them).

## Running

### `run`

`appjail run APP [--dir PATH[:ro|:rw]]... [--file PATH[:ro|:rw]]... [--raw] [--unfiltered-wayland] [--verbose]
[-- ARGS]`

| Option | Effect |
|---|---|
| `--dir PATH[:ro\|:rw]` | grant this directory for this run only; repeatable |
| `--file PATH[:ro\|:rw]` | bind only this file for this run, read-only unless `:rw`, and pass its path in the jail to the app; repeatable. For a file whose name ends in `:rw` or `:ro`, write the mode yourself (`x:rw:ro`) |
| `--raw` | for this run only, give the app your terminal as it is, as the `raw_terminal` permission does for every run: without it, an input that is a terminal is closed (one from a pipe or a file is kept) and output that goes to a terminal is cleaned of control sequences |
| `--unfiltered-wayland` | for this run only, give the app the compositor's Wayland socket without the [filtering proxy](../understand/desktop/wayland.md): every global the socket lists is visible and no request is dropped. For debugging; it is not a permission and is never saved |
| `--verbose` | also print what this run sets up: the Wayland globals hidden from the app, the versions capped and the requests dropped |

### `open`

`appjail open APP [--rw] -- FILE_OR_LINK...`: open files and links with an app. Each file (a path or a `file:` URL) is
bound alone into the jail, read-only unless `--rw`. A link must be of a scheme granted with `--scheme`, after the checks
of [Links reach a running app through a relay](../decisions/desktop/url-handlers.md); any other scheme is refused. A new
jail gets the links as arguments; when only links are named and the app is already running, they go to its relay
instead. This is what a menu entry with file types or schemes runs. Nothing named means a plain start.

## Inspecting and changing

### `list`

`appjail list [-l|--long] [--table] [--json]`: the installed apps with version, source, evidence tier, channel and any
update seen, each app as its name and one bullet per field. `-l` adds what each app is granted; `--table` prints one
aligned row per app instead; `--json` prints one JSON document, permissions included.

### `perms`

`appjail perms APP [options] [--yes]`: without options, show the app's permissions; with options, show them before and
after and ask before saving.

| Option | Effect |
|---|---|
| `--allow PERMISSION`, `--deny PERMISSION` | grant or take back a switch (the same names as `add --allow`) |
| `--audio-mode pipewire\|pulse` | how `audio` and `mic` are provided |
| `--display MODE`, `--display-size WxH` | the display mode and the rootful window size |
| `--memory-max SIZE`, `--cpu-quota PERCENT`, `--tasks-max N` | the limits of the app; the value `infinity` removes one |
| `--add-dir PATH[:ro\|:rw]`, `--rm-dir PATH` | a directory |
| `--add-dbus NAME`, `--rm-dbus NAME` | a session-bus name to talk to |
| `--add-dbus-own NAME`, `--rm-dbus-own NAME` | a session-bus name to own |
| `--add-portal NAME`, `--rm-portal NAME` | an opt-in portal interface |
| `--add-scheme SCHEME`, `--rm-scheme SCHEME` | a URL scheme the app is offered as a handler of |
| `--set-env NAME=VALUE`, `--unset-env NAME` | an environment variable of the app, from the manifest's `[env]` |
| `--rm-refused` | every grant and variable that an earlier appjail saved and this one refuses, in one step |
| `--yes` | do not ask |

### `portals`

`appjail portals APP [--revoke DOC_ID]... [--revoke-all] [--yes]`: list the files the app was given through the document
portal, or revoke one or all of them. It also works for an app that is no longer installed, to take back what a failed
cleanup of `remove` left: `--revoke-all` then also forgets the portal decisions remembered for that name.

### `history`

`appjail history [APP] [--limit N]`: the recorded changes to the manifests, of all apps or of one.

### `verify`

`appjail verify [APP]`: the full check, now, of one app or of every installed app: the stored AppImage must hash to its
pin, and the extracted tree must match its recorded digest. A start compares only their metadata, and hashes both when
it differs or every 30 days ([decision](../decisions/isolation/tree-check.md)); run `verify` after a disk error or a
restore from a backup. A modified tree is extracted again from the verified AppImage, unless the app is running; an
AppImage that no longer matches its pin is reported, and `verify` goes on with the other apps and exits with 1.

## Updating

### `update`

`appjail update [APP] [options]`: check one app, or every installed app, for a new version. A new version is not
installed while the app runs: that app is reported as failed, and a candidate in quarantine stays pending.

| Option | Effect |
|---|---|
| `APP` | one app (default: every installed app) |
| `--prerelease` | consider pre-releases for this run |
| `--channel stable\|prerelease\|pinned` | GitHub apps: which releases the app follows from now on (needs `APP`) |
| `--quarantine DAYS` | days a new release must wait after it was first seen (default 7; 0 = none) |
| `--file PATH` | an app installed from a file: replace it with this AppImage (needs `APP`) |
| `--sha256 HEX` | URL and file apps: the publisher's hash for the new content, which keeps or earns tier 4 (needs `APP`) |
| `--verify` | URL apps: download the file again and compare it with the candidate; the candidate is still installed only at the end of its quarantine |
| `--pattern GLOB` | GitHub apps: the file-name pattern that selects the release asset from now on; saved once it selects a file of the latest release (needs `APP`) |
| `--allow-private-redirects` | URL apps: also follow redirects to private network addresses, for this run (needs `APP`) |

## Menu entry

### `desktop`

`appjail desktop [APP] [options]`: create or refresh an app's menu entry, or manage the entries. The entry also
registers the granted `schemes` that the app's own entry declares.

| Option | Effect |
|---|---|
| `--mime TYPE` | offer the app for this file type; repeatable |
| `--mime-all` | offer every file type the app declares, minus refused ones |
| `--rw` | files opened from the menu are writable (default: read-only) |
| `--show` | show the file types registered, offered by the app and refused, and the link schemes; writes nothing |
| `--remove` | delete the app's menu entry and icons |
| `--prune` | delete the entries of apps that no longer exist |
| `--yes` | do not ask (registers no file types unless `--mime` or `--mime-all`) |

## Catalogs and search

### `search`

`appjail search KEYWORD... [--limit N] [--all] [--json]`: suggestions from the local catalogs; never installs.
`--limit` sets the maximum (default 20), `--all` shows every match, `--json` prints one JSON document.

### `index`

| Command | Effect |
|---|---|
| `appjail index add NAME --url URL` or `--file FILE` | add a catalog source (an https URL, or a local file); `--allow-private-redirects` with `--url` |
| `appjail index remove NAME` | remove a source you added (`appjail-db` cannot be removed; a source an appjail before 0.3 let you register under that name can, and with it the catalogs kept under that name: the next update fetches the built-in again) |
| `appjail index update [NAME] [--commit COMMIT] [--allow-private-redirects]` | refresh one source or all; `--commit` (40 hex digits, `appjail-db` only) fetches that commit |
| `appjail index rollback [NAME]` | go back to the previous catalog of a source (default `appjail-db`); can itself be rolled back |
| `appjail index status [--json]` | the sources, their revisions, commits and update times |

## Helpers and version

| Command | Effect |
|---|---|
| `appjail tools status` | which pinned helpers are installed and intact |
| `appjail tools install dwarfs\|gh` | download a helper whose size and hash are pinned in appjail's source |
| `appjail version`, `appjail --version` | the installed version |

## The window

| Command | Effect |
|---|---|
| `appjail-gui` | open the window (needs `python3-tk`, `python3-tkinter` on Fedora, and a display) |
| `appjail-gui --desktop` | add appjail itself to the application menu |
| `appjail-gui --remove-desktop` | take that entry out again |

## Exit status

0 on success, 1 on an error, a refusal or a canceled confirmation (and for `update`, when any app was blocked, failed
or not checked; an update you declined is not an error, so it gives 0), 2 for a usage error, 130 after Ctrl-C. Once an
app has started, `run` and `open` return the app's own status. Links handed to an app that is already running give 0
once they are written to its relay, whatever the app does with them.
