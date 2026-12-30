# Permission reference

Every permission an app can have. The manifest key is in the `[permissions]` table of
`~/.config/appjail/apps/NAME.toml`; a key that is missing means denied. "Warns" means `add` and `perms` print a warning
when the permission is given. For how to use them, see the [guide](../guide/permissions.md).

## Switches

Granted with `--allow NAME` (at `add` or with `perms`) and taken back with `--deny NAME`.

| Key | Default | Gives the app | Needs | Warns |
|---|---|---|---|---|
| `network` | off | outbound internet through a private network namespace made by `pasta`; not your machine's loopback services or its own addresses; other hosts of the LAN are reachable | `passt`; refused without it | yes |
| `network_host` | off | your own network namespace: loopback services included. `--allow network_host` implies `network`; `--deny network` clears it | `network`; Landlock ABI 6 (Linux 6.12); refused without it | yes |
| `audio` | off | sound playback, as `audio_mode` says; `--deny audio` also takes `mic` | the private-graph tools for `pipewire` mode, else see `audio_mode` | in `pulse` mode |
| `mic` | off | the microphone; `--allow mic` implies `audio` | `audio` | yes |
| `gpu` | off | `/dev/dri` (card and render nodes), `/dev/nvidia*`, read-only `/sys/dev/char` and `/sys/devices`, the Vulkan and GLVND data | | no |
| `camera` | off | every V4L2 video-capture node present at start, and for each its own `/sys` entry | | yes |
| `portals` | off | the safe set of desktop portals through the filtering D-Bus proxy, and the document portal | `xdg-dbus-proxy`, xdg-desktop-portal | yes |
| `userns` | off | nested user namespaces and the mount API inside the jail ([namespaces](../understand/isolation/namespaces.md#nested-user-namespaces)) | | yes |
| `linger` | off | nothing; the jail lasts until every process in it has exited ([process lifetime](../understand/isolation/lifetime.md)) | `/usr/bin/python3`; refused without it | no |
| `full_wayland` | off | the privileged Wayland interfaces the compositor lists, and those appjail does not know, which the filtering proxy otherwise hides (the version caps and the dropped focus requests stay) | | yes |
| `devel` | off | debuggers and tracers: `ptrace` and the one `personality` value `ADDR_NO_RANDOMIZE` are allowed in the jail; `perf_event_open` stays refused ([seccomp](../understand/isolation/seccomp.md), [debugging](../decisions/isolation/debugging.md)) | | yes |
| `raw_terminal` | off | your terminal as it is: without it, appjail closes the app's input when that is a terminal, and cleans the output that goes to one of control sequences ([untrusted text](../understand/acquisition/untrusted-text.md#limits)). With it, the app sees your terminal and a validated `TERM` | | yes |
| `accessibility` | off | the accessibility bus (AT-SPI) behind a second `xdg-dbus-proxy` of its own, as `AT_SPI_BUS_ADDRESS`: the app's window becomes readable by screen readers, magnifiers and on-screen keyboards; the app can register itself, send its own events and key events (false ones too, to a screen reader that listens), see which assistive tools listen and for what, and count the other connections, and nothing else ([D-Bus](../understand/desktop/dbus.md#the-accessibility-bus)) | `xdg-dbus-proxy`, `dbus-send` and an accessibility bus (`at-spi2-core`); refused without them | yes |

## Values

| Key | Values | Default | Set with |
|---|---|---|---|
| `display` | `wayland`, `xwayland`, `xwayland-rootful`, `none` | `wayland` | `--display` |
| `display_size` | `WxH`, each side 320 to 8192 (for `xwayland-rootful`) | `1280x800` | `--display-size` |
| `memory_max` | `K`, `M`, `G`, `T` sizes or a percentage (`2G`, `50%`); not set = no limit | not set | `--memory-max` |
| `cpu_quota` | a percentage of one CPU, above 100% for several (`200%`); not set = no limit | not set | `--cpu-quota` |
| `tasks_max` | a number or a percentage (`512`, `20%`); not set = no limit | not set | `--tasks-max` |
| `audio_mode` | `pipewire` (a private audio graph per app), `pulse` (the host's Pulse socket, which always includes capture; refused when PulseAudio serves it, or when appjail cannot tell which program does) | `pipewire` | `--audio-mode` |

The limits need `systemd-run` and a systemd user session; an app with a limit that cannot be applied is refused
([resource limits](../understand/isolation/resource-limits.md)). `perms --memory-max infinity` (and the same for the
others) removes one.

## Lists

| Key | Entries | Add / remove | Install option |
|---|---|---|---|
| `dirs` | absolute or `~/` paths, `:ro` (default) or `:rw` | `--add-dir`, `--rm-dir` | `--dir` |
| `dbus_filter` | session-bus names the app may talk to; a trailing `.*` covers the names below | `--add-dbus`, `--rm-dbus` | `--dbus` |
| `dbus_own` | session-bus names the app may own | `--add-dbus-own`, `--rm-dbus-own` | `--dbus-own` |
| `portal_interfaces` | opt-in portal interfaces, with `portals` | `--add-portal`, `--rm-portal` | `--portal` |
| `schemes` | URL schemes the app is offered as a handler of, and the relay that delivers links to it while it runs (at most 16, lower case, never `file`; needs `/usr/bin/python3`) | `--add-scheme`, `--rm-scheme` | `--scheme` |

Directory entries are checked against the [paths that can never be granted](../guide/files.md#what-cannot-be-granted)
when they are given and again, on the folder really opened, at every start. A typed path (`--dir`, `--add-dir`,
`--file`, and `open`) is made absolute against the current folder; one with `..` in it is first resolved through its
links, since `link/..` is the folder around the link's target, not around the link.

## For one run

| Option of `run` | Effect |
|---|---|
| `--dir PATH[:ro\|:rw]` | a folder for this run only |
| `--file PATH[:ro\|:rw]` | one regular file for this run only; its path in the jail is added to the app's arguments |
| `--raw` | your terminal as it is for this run only, as `raw_terminal` gives it for every run |
| `--unfiltered-wayland` | the compositor's Wayland socket without the filtering proxy, to find out whether the proxy causes a problem; never saved |

## Always, whatever the manifest says

Every app jail has its own mount, PID, user, UTS, IPC and cgroup namespaces, no capabilities, a cleared environment, a
read-only system, a private home, empty `/tmp` and `/run`, the seccomp filter, and no way to the host's abstract
sockets: it has a network namespace of its own, or, with `network_host`, the Landlock scope which that permission needs
([Isolation](../understand/isolation/index.md)).

## Example

```toml
[permissions]
network = true
audio = true
gpu = false
portals = false
userns = false
mic = true
display = "xwayland"
dirs = ["~/Documents/notes", "~/Pictures:rw"]
dbus_filter = ["org.freedesktop.Notifications"]
```
