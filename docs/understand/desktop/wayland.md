# Wayland

*Part of [Desktop access](index.md). Next: [X11 and the private Xwayland](xwayland.md).*

## What it is

**Wayland** is the display protocol of current Linux desktops. A program that shows windows is a *client*; the
*compositor* (Mutter in GNOME, KWin in KDE, sway, Hyprland, and others) owns the screen, combines the clients' windows
and routes input to them. Clients connect to the compositor through a unix socket, usually
`$XDG_RUNTIME_DIR/wayland-0`.

Everything a client can do is offered as an **interface**. When a client connects, the compositor lists its interfaces
in a *registry* of *globals* (`wl_compositor` to create surfaces, `xdg_wm_base` to make them windows, `wl_seat` for
input, and so on); the client binds the ones it wants. The core protocol is isolating by design: a client sees only its
own surfaces and receives input only while it has the focus. It is offered the clipboard only while it has the focus
too, but may then read it without a paste.
Desktop tools that need more (screenshot tools, on-screen keyboards, clipboard managers, panels and docks) use
**privileged protocols** that a compositor may or may not offer to every client.

The protocol `wp_security_context_v1` lets a sandbox engine ask the compositor for a separate, *restricted* socket for
one app, tagged with the engine's name and the app's id; the compositor decides what to hide on it.

## Why it matters

What a jailed app can do through its window depends entirely on which interfaces its socket lists. On a compositor that
offers privileged protocols to every client, an app with nothing but a window can:

| Kind | Examples | Gives a client |
|---|---|---|
| capture | `zwlr_screencopy_manager_v1`, `ext_image_copy_capture_manager_v1` | the contents of the whole screen |
| input | `zwp_virtual_keyboard_manager_v1`, `zwlr_virtual_pointer_manager_v1`, input methods | typing and clicking into other apps |
| clipboard | `ext_data_control_manager_v1`, `zwlr_data_control_manager_v1` | reading and replacing the clipboard without having the focus |
| windows | foreign toplevel management, activation feedback, layer shell, output management, session lock, KWin's appmenu and the XApp shell | seeing and controlling other windows, seeing which apps start, the screen layout, the lock screen; making the shell call a D-Bus service or open an icon file the app names |
| desktop | KWin's screen power, brightness, virtual desktops, screen edges, lock keys | changing the desktop itself |

Compositors differ widely. Measured on Debian 13, Ubuntu 26.04 and Fedora 45 (headless, with real clients trying each
capability): sway, labwc and Hyprland 0.55 hide all of these on the restricted socket; KWin 6.3 and 6.6 hide only the
manager of the protocol, so data-control stays listed and a client read another client's clipboard through it (KWin 6.8
hides data-control, fake input and a few more, but still lists the layer shell, the Plasma shell, output management, the
appmenu manager and the desktop controls); GNOME and Cinnamon 6.4 have no restricted socket, but their own socket lists
none of these, because they keep capture and remote input on D-Bus; Cinnamon 6.8, Wayfire, Cage and Weston offer some of
them on the only socket they have.

## How appjail uses it

- **The restricted socket.** Where the compositor offers `wp_security_context_v1`, `run` creates a restricted socket for
  the app (tagged `appjail` and the app's name); otherwise it uses the compositor's own. appjail speaks the few Wayland
  messages this needs itself, in Python.
- **The filtering proxy.** The app does not get that socket directly. `run` starts `wlproxy.py` in a jail of its own (no
  network, no home, the seccomp filter, and Landlock where the kernel has it), in front of it, and gives the app the
  proxy's socket as `$XDG_RUNTIME_DIR/wayland-0`; nothing else of the runtime directory is visible except what other
  grants bind. The proxy reads only the few messages it needs:
    - it **hides** each privileged or unclassified global as the compositor announces it, at start or later;
    - it **caps the version** of the sensitive interfaces (text input, the clipboards, activation, `gtk_shell1`, pointer
      constraints, shortcuts inhibit) at the one whose protocol was reviewed;
    - it **ends the connection** of a client that binds a name it was not shown, with a protocol error and a warning;
    - it **drops** the three `gtk_shell1` requests that take the keyboard focus;
    - it **fails closed**: anything malformed, or the id of a live object that it follows given again (the compositor
      checks the ids of the others), ends that connection, never the app's others;
    - it **stays small**: what it holds for a slow peer, the objects it tracks and the descriptors it keeps open are
      bounded for each connection. The proxy serves one app alone, so an app that floods it slows down its own windows,
      not other apps; it still uses CPU time.

    The app starts on every compositor; it simply does not see what it may not have. `run --verbose` lists what was
    hidden. The decision: [Wayland goes through a filtering proxy](../../decisions/desktop/wayland-proxy.md).
- **Two tables.** `wayland.py` holds the privileged interfaces by kind and, for every allowed interface, the reason
  (`RATIONALE`): it acts only on the app's own windows or buffers, on input while it has the focus, behind a token
  another client handed over, or it only describes the hardware. Anything in neither table is *unknown* and treated as
  privileged. An interface is judged by what it gives the app ([the three
  questions](../../decisions/desktop/wayland-allowlist.md)). A few are allowed as *accepted limits*, with the cost
  written down: idle notification and inhibition, the color profile and EDID of the outputs (a hardware fingerprint),
  and `gtk_shell1`'s window hints (see Limits).
- **`full_wayland`** shows the privileged and unknown globals too, for a tool that really needs one (a screenshot tool,
  a panel). The proxy stays: the versions stay capped and the focus requests dropped. `run --unfiltered-wayland` gives
  one run the socket as it is, for debugging; it is never saved.
- **Apps without a window** (`display = none`) get no socket, no proxy and no display variables; they also run without
  a Wayland session, over `ssh` for instance.

What the proxy hides, from the registries measured on Debian 13, Ubuntu 26.04 and Fedora 45 (the socket the app's
proxy connects to):

| Compositor (measured versions) | Hidden from an app without `full_wayland` |
|---|---|
| sway 1.10, 1.11, 1.12 · labwc 0.8, 0.9, 0.20 · Hyprland 0.55 | nothing (the restricted socket already hides it) |
| GNOME 48.7, 50.1, 51.1 · Cinnamon 6.4 | `wp_drm_lease_device_v1` where listed; `gtk_shell1` loses its focus requests |
| KWin 6.3, 6.6, 6.8 | the layer shell, the Plasma shell, output management, the appmenu manager, the desktop controls, and before 6.8 data-control |
| Cinnamon 6.8 · Hyprland 0.53 · Wayfire · Cage · Weston | what each lists of the privileged kinds ([the generated table](../../reference/policy.md#wayland-interfaces)) |

Ordinary copy and paste works everywhere: it uses the core clipboard, which needs keyboard focus.

## Connections

- On GNOME and Cinnamon the privileged operations are on D-Bus instead, so the [D-Bus name policy](dbus.md) is part of
  the display defense.
- X11-only apps run on a private Xwayland that is itself a client of the proxy's socket, so the filter covers them too:
  [X11 and the private Xwayland](xwayland.md).
- The proxy is built like the D-Bus one: a helper in a jail of its own that lives as long as the app ([D-Bus and the
  filtering proxy](dbus.md)).
- How a compositor is measured: [Assessing a compositor](../../develop/assessing-compositors.md). The design and its
  cost: [the design](../../develop/wayland-proxy-design.md),
  [performance](../../develop/performance-evidence.md#a-wayland-proxy-in-python).
- Decisions: [Wayland goes through a filtering proxy](../../decisions/desktop/wayland-proxy.md),
  [Unknown Wayland interfaces are hidden](../../decisions/desktop/wayland-allowlist.md),
  [The Wayland socket is judged by what it lists](../../decisions/desktop/wayland-registry.md) (the earlier rule).

## Limits

- An app does without what a hidden global gives: a KDE app has no global menu, and a Plasma widget or a panel does not
  work without `full_wayland`. A client that binds a name it was not shown is not merely refused: its connection ends.
- On KWin the app still gets the restricted socket behind the proxy: KWin 6.8 treats a client of it as sandboxed ([KWin
  `97b5274a`][kwin-sandboxed]) and hides fake input, window management, screen casting, activation feedback, the
  lock-screen overlay and data-control from it ([KWin `ac646923`][kwin-data-control]). With `full_wayland` an app sees
  what KWin leaves on that socket.
- Interfaces other than the sensitive ones are judged by name, not version.
- An app drawing as fast as it can, without vsync, loses nothing measurable on an idle machine and about a sixth of
  its frame rate when every CPU is busy; an app drawing at the display's rate is not slowed. GTK 3 apps can no longer
  raise their own window with `present`.
- An app can learn when you are idle where the compositor offers idle notification (`ext_idle_notifier_v1`), and keep
  the screen from blanking or locking while its window is visible. KDE's older idle global is hidden, because its
  `simulate_user_activity` resets the idle timer without a window.
- An app can read the hardware description of the outputs (make, model, EDID, serial numbers, color profile), a
  fingerprint.
- On GNOME, `gtk_shell1` gives GNOME Shell a D-Bus name and object paths of the app's choosing, which the shell builds
  proxies to on the host session bus ([accepted limit](../../decisions/desktop/wayland-allowlist.md)).
- The measurements are of headless compositors, not of complete desktop sessions. A compositor update that adds an
  interface hides it from apps until it is classified; `run --verbose` names it, and a report is welcome.
- Muffin, and so Cinnamon, crashes when some ordinary clients use the clipboard; any app with a window can end a
  Cinnamon Wayland session, and appjail cannot prevent it.

## References

- Wayland project, [Wayland architecture](https://wayland.freedesktop.org/architecture.html) and
  [the Wayland protocol](https://wayland.freedesktop.org/docs/book/Protocol.html).
- [wayland-protocols](https://gitlab.freedesktop.org/wayland/wayland-protocols), and the
  [Wayland Explorer](https://wayland.app/protocols/): for example
  [security-context-v1](https://wayland.app/protocols/security-context-v1),
  [wlr-screencopy](https://wayland.app/protocols/wlr-screencopy-unstable-v1),
  [ext-data-control](https://wayland.app/protocols/ext-data-control-v1),
  [virtual-keyboard](https://wayland.app/protocols/virtual-keyboard-unstable-v1),
  [foreign-toplevel management](https://wayland.app/protocols/wlr-foreign-toplevel-management-unstable-v1),
  [layer-shell](https://wayland.app/protocols/wlr-layer-shell-unstable-v1).
- KWin, the 6.8 filter of restricted sockets: [which clients are sandboxed][kwin-sandboxed] and [data-control
  restricted][kwin-data-control].
- appjail's own measurements: [compositor
  assessment](https://github.com/alberto743/appjail/blob/main/docs/compositor-assessment/ASSESSMENT.md).

[kwin-sandboxed]: https://invent.kde.org/plasma/kwin/-/commit/97b5274a4f45dc5801da15231a9dfd7c682298c2
[kwin-data-control]: https://invent.kde.org/plasma/kwin/-/commit/ac646923159f04748e342a634639bc6eb2ebe72b
