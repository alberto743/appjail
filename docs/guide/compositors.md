# Wayland compositors

An app with a window runs on every compositor. appjail puts a filtering proxy between the app and the compositor, which
hides the interfaces the app may not have: screen capture, typing into other windows, reading the clipboard without
focus, controlling other windows or the desktop, and interfaces appjail does not know. Why:
[Wayland](../understand/desktop/wayland.md).

| Desktop or compositor (measured versions) | What the proxy hides from an app |
|---|---|
| sway 1.10, 1.11, 1.12 · labwc 0.8, 0.9, 0.20 · Hyprland 0.55 | nothing: the compositor's restricted socket already hides it |
| GNOME 48.7, 50.1, 51.1 · Cinnamon 6.4 | the GPU device GNOME would send without the `gpu` permission; and the requests that let a window take the keyboard focus |
| KDE Plasma (KWin 6.3, 6.6, 6.8) | the layer shell, the Plasma shell, output management, the global menu and the desktop controls (6.3 and 6.6 also clipboard reading without focus) |
| Cinnamon 6.8 | the layer shell and the XApp shell |
| Hyprland 0.53 · Wayfire · Cage · Weston 14, 15 | capture, input and window control |

Copy and paste with the keyboard focus works everywhere.

## When an app misses a feature

An app that uses a hidden interface loses that feature, not its window: a KDE app has no global menu, a panel or a
screenshot tool does not work. To see what was hidden for one run:

```sh
appjail run NAME --verbose
```

If you accept that an app sees them:

```sh
appjail perms NAME --allow full_wayland
```

The app then sees every interface the compositor gives it, with a warning at each start where that includes privileged
or unknown ones. The proxy stays, so the focus requests are still dropped. On KDE Plasma the app still gets the
restricted socket, so on KWin 6.8 (the newest version measured) it has no fake input, screen casting, window management
or clipboard reading without focus even with `full_wayland`; on 6.3 and 6.6 it can read the clipboard without focus.

If `--verbose` says an interface is hidden that appjail **does not know**, your compositor offers something that has not
been classified yet (a compositor that was not measured, or a new version). Please
[report](https://github.com/alberto743/appjail/issues) the interface name and your compositor's version so it can be
classified.

To find out whether the proxy itself is the cause of a problem, run once without it (this is never saved):

```sh
appjail run NAME --unfiltered-wayland
```

## Compositors not measured

niri, river, COSMIC, Mir and others are filtered by the same tables, as their interfaces are announced. How a compositor
is measured: [assessing a compositor](../develop/assessing-compositors.md).
