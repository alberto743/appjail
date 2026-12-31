# Security policy

appjail exists to run untrusted software with less access, so reports about its isolation and verification are welcome.
It is maintained by one person, unaudited, and handled on a best-effort basis (see
[what appjail does not do](https://alberto743.github.io/appjail/understand/problem/#what-appjail-does-not-do)).

## Supported versions

Only the latest release (PyPI and GitHub) receives security fixes, published as a new patch release. There are no
backports. Supported systems are Debian 13, Ubuntu 26.04 and Fedora 45, or later, with Python 3.12 or later.

## Reporting a vulnerability

Please report privately through GitHub: the repository's **Security** tab, **Report a vulnerability**. Do not open a
public issue or pull request for a vulnerability.

Useful details: the appjail version (`appjail --version`), kernel, bubblewrap version, compositor, the app's manifest
(the file `apps/APP.toml` in `~/.config/appjail`, or in `APPJAIL_CONFIG_DIR` if you set it; remove what is private from
it, such as folder names and `[env]` values), and steps to reproduce. A reproduction that runs in a virtual machine is
preferred.

Reports are handled in private and fixed before they are disclosed; reporters are credited in the release notes unless
they prefer not to be.

## In scope

- An app getting more than its manifest grants: files, D-Bus names, portals, the accessibility bus, sockets, network,
  devices, a Wayland interface or version the filtering proxy should hide, a request it should drop; or running without
  a resource limit it was given.
- A way to crash, hang or get past the Wayland proxy from an app (it parses the app's bytes).
- A way around the hash, attestation, quarantine, tier-downgrade or owner-change checks of `add` and `update`.
- Unsafe handling of untrusted data: catalogs, manifests, release metadata, AppImage contents (path traversal, symlinks,
  terminal escape sequences), an app's terminal output without `raw_terminal`, links handed to an app.
- Weaknesses in the release workflows or the pinned helper binaries (`gh`, DwarFS).

## Out of scope

- What the documentation states as limits (the Limits section of each page, and [the
  problem](https://alberto743.github.io/appjail/understand/problem/#what-appjail-does-not-do)): for example an app
  granted `full_wayland` seeing privileged or unknown Wayland interfaces, an app run with `--unfiltered-wayland`, the
  Wayland interfaces allowed after a decision (such as idle notification, or the D-Bus names `gtk_shell1` hands to
  GNOME Shell; see [Unknown Wayland interfaces are
  hidden](https://alberto743.github.io/appjail/decisions/desktop/wayland-allowlist/)), or reaching the LAN with
  `network`. An interface in appjail's allowed list that lets an app act on other apps is in scope. A granted D-Bus name
  outside appjail's confined services reaching the other objects of a process that took it over after the app started is
  a documented limit; reaching another process's objects, a confined service's other objects, or a refused name's owner
  that owned it at launch is in scope.
- The host's `/usr`, `/bin`, `/sbin` and `/lib*` being readable, and their programs runnable, inside the jail: a
  documented limit
  ([the filesystem
  view](https://alberto743.github.io/appjail/understand/isolation/filesystem/#the-hosts-system-directories)). Reaching a
  file of the host outside them is in scope.
- What a granted permission allows, and what a tier means: tiers 3 to 5 prove "unchanged", not "safe".
- Flaws in the installed apps, or in bubblewrap, the kernel, pasta, `gh` or DwarFS themselves. Report those upstream; if
  appjail's use of them makes the flaw reachable, report that here.
- The contents of any index source, the built-in one or one you added. Listing an app is not an endorsement, and
  appjail trusts no entry. A catalog that makes appjail run code, write outside its own directories, print unescaped
  text, or skip a check is in scope. A catalog that merely lists unwanted software is not.

## Research

Test on your own machine and accounts only. Reproducing an issue never needs root.

The threat model, the trust model and every mechanism are described in the documentation:
[Understanding appjail](https://alberto743.github.io/appjail/understand/problem/), with the exact policy lists in the
[reference](https://alberto743.github.io/appjail/reference/policy/).
