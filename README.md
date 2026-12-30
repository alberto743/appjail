<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/alberto743/appjail/main/assets/logo-dark.svg">
    <img src="https://raw.githubusercontent.com/alberto743/appjail/main/assets/logo-light.svg" alt="appjail logo" width="128" height="128">
  </picture>
</p>

# appjail

[![PyPI](https://img.shields.io/pypi/v/appjail.svg)](https://pypi.org/project/appjail/)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Falberto743%2Fappjail%2Fmain%2Fpyproject.toml)](https://github.com/alberto743/appjail/blob/main/pyproject.toml)
[![CI](https://github.com/alberto743/appjail/actions/workflows/ci.yml/badge.svg)](https://github.com/alberto743/appjail/actions/workflows/ci.yml)
[![License: MPL-2.0](https://img.shields.io/badge/license-MPL--2.0-blue.svg)](https://github.com/alberto743/appjail/blob/main/LICENSES/MPL-2.0.txt)
[![REUSE](https://github.com/alberto743/appjail/actions/workflows/reuse.yml/badge.svg)](https://github.com/alberto743/appjail/actions/workflows/reuse.yml)
[![Docs](https://github.com/alberto743/appjail/actions/workflows/docs.yml/badge.svg)](https://github.com/alberto743/appjail/actions/workflows/docs.yml)

A small command-line manager for [AppImages](https://appimage.org/) that runs every app inside a
[bubblewrap](https://github.com/containers/bubblewrap) sandbox. It works in user mode (no sudo), supports GUI apps
on Wayland (and X11-only apps through a private Xwayland), and treats the software you install as untrusted.

<p align="center">
  <img src="https://raw.githubusercontent.com/alberto743/appjail/main/docs/assets/screenshots/apps-light.png" alt="The appjail window: installed apps with their icons, the selected app's grants and its actions" width="49%">
  <img src="https://raw.githubusercontent.com/alberto743/appjail/main/docs/assets/screenshots/apps-dark.png" alt="The same window in the dark palette" width="49%">
  <img src="https://raw.githubusercontent.com/alberto743/appjail/main/docs/assets/screenshots/add-light.png" alt="Adding an app: the source, the permissions and the access it gets" width="49%">
  <img src="https://raw.githubusercontent.com/alberto743/appjail/main/docs/assets/screenshots/permissions-dark.png" alt="Editing an app's permissions" width="49%">
</p>
<p align="center"><sub>The optional window, <code>appjail-gui</code>: every action runs the same command as the terminal, with its review and its questions. The apps shown are examples.</sub></p>

*appjail is young software: read the [limits](#limits) before relying on it.*

**Documentation: <https://alberto743.github.io/appjail/>**

## Why

The usual way to use an AppImage is to download it and run it with your full privileges, and most tools that manage
AppImages do the same. appjail is built around the opposite assumptions:

- **Nothing from the network is executed.** An app is a small TOML manifest: source, pinned hash, permissions. appjail
  runs no install scripts and does not update itself.
- **You name the source.** A GitHub `owner/repo`, an AppImage URL or a file; nothing the software says can change it.
- **Downloads and extraction are jailed**, each step with only the access it needs.
- **Nothing is granted by default.** An app starts with a private home and a window; sound, microphone, GPU, camera,
  network, folders, D-Bus names and portals are permissions you grant and can read back.
- **Updates are reviewed.** A new release waits in quarantine (7 days by default), is shown as a difference, and is
  blocked if its evidence gets weaker or the repository changes owner.

Why each of these, and how it works: [Understanding appjail](https://alberto743.github.io/appjail/understand/problem/).

## Requirements

Linux on x86-64 (Debian 13, Ubuntu 26.04 or Fedora 45, or later), Python 3.12 or later, bubblewrap 0.10 or later, a
Wayland desktop for apps with a window. On Debian or Ubuntu:

```sh
sudo apt install bubblewrap squashfs-tools passt xdg-dbus-proxy xwayland openbox git pipx \
    librsvg2-bin libgtk-3-bin desktop-file-utils dbus-bin libnotify-bin
```

On Fedora:

```sh
sudo dnf install bubblewrap squashfs-tools passt xdg-dbus-proxy xorg-x11-server-Xwayland openbox git pipx \
    librsvg2-tools gtk-update-icon-cache desktop-file-utils dbus-tools libnotify
```

Not all of them are always needed: `passt`, for example, gives downloads and apps with `network` a network of their own,
and `pipx` is for the installation below. What each package is for:
[Getting started](https://alberto743.github.io/appjail/guide/getting-started/).

## Install

```sh
pipx install appjail
pipx ensurepath             # once: puts ~/.local/bin on your PATH (open a new terminal afterwards)
```

appjail has no Python dependencies and never updates itself: upgrade with `pipx upgrade appjail` after reading what
changed ([release notes](https://github.com/alberto743/appjail/releases)).

## Quick start

```sh
appjail add skyjake/lagrange     # review the repository, pick the asset, download, pin, extract
appjail run lagrange             # run it in its jail
appjail perms lagrange --allow network   # grant more than a window
appjail list                     # installed apps and their evidence tiers
appjail update                   # check every app for a newer release
appjail remove lagrange          # delete the app and its private home
```

`appjail-gui` opens a window with the same commands (needs `python3-tk`, `python3-tkinter` on Fedora).

| Read | For |
|---|---|
| [Guide](https://alberto743.github.io/appjail/guide/getting-started/) | installing apps, permissions, files, D-Bus and portals, updates, search, troubleshooting |
| [Reference](https://alberto743.github.io/appjail/reference/commands/) | every command, option, permission and file |
| [Understanding appjail](https://alberto743.github.io/appjail/understand/problem/) | the threat model, the principles and every mechanism, with references |
| [Decisions](https://alberto743.github.io/appjail/decisions/) | why each choice was made, and related projects |
| [Development](https://alberto743.github.io/appjail/develop/architecture/) | the code, the tests and how to contribute |

## Limits

- **Not audited.** bubblewrap and the Linux kernel do the isolation; appjail configures them conservatively but has had
  no external review.
- **Wayland goes through a filter appjail wrote.** A proxy in its own jail hides the privileged interfaces the
  compositor offers (screen capture, input, other windows). An app that needs one loses that feature unless you accept
  them for that app (`full_wayland`). The three `gtk_shell1` requests that take the keyboard focus are dropped even
  then, and an app drawing without vsync is slowed. `run --unfiltered-wayland` goes without the proxy.
- **Evidence proves "unchanged", not "safe".** A publisher who ships malware from the start passes every check;
  containment is what limits it.
- **An app sees your system's programs and libraries.** The host's `/usr` and `/lib*` are bound read-only: an app can
  list the installed software and library versions and run any program there, inside its jail. There is no runtime to
  hide them.
- **A grant widens what a compromised app can do.** An app with `network` reaches your LAN; a granted D-Bus name of an
  unknown service reaches everything its owner serves.
- **Links reach an app only through a relay you opt into.** There is no reply from it, so a link the app ignores is not
  reported, and a file cannot be handed to an app that is already running.
- Releases are resolved on GitHub only; x86-64 only.

The complete list is on each mechanism's page; see
[The problem](https://alberto743.github.io/appjail/understand/problem/). To report a vulnerability, see
[SECURITY.md](https://github.com/alberto743/appjail/blob/main/SECURITY.md).

## License

[MPL-2.0](https://github.com/alberto743/appjail/blob/main/LICENSES/MPL-2.0.txt). The repository follows the
[REUSE](https://reuse.software/) specification.
