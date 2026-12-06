# The Wayland socket is judged by what it lists

*Decision on [desktop access](index.md). Replaced in December 2026 by [Wayland goes through a filtering
proxy](wayland-proxy.md): the registry is still what decides, but the proxy hides what the app may not have instead of
refusing the app. Kept as the record of how the rule was reached.*

**Context.** Wayland clients reach everything through interfaces (globals) that the compositor lists on its socket. Some
are privileged: screen capture, virtual keyboards and pointers, reading the clipboard without focus, controlling other
windows or the desktop. The `wp_security_context_v1` protocol lets a sandbox ask the compositor for a restricted socket.
A first rule refused apps wherever that protocol was missing; it rested on a wrong claim that GNOME implements it.
Measurements of twelve compositors (Mutter, GNOME Shell, Muffin, Cinnamon, KWin, Plasma's shell, sway, labwc, Hyprland,
Wayfire, Cage, Weston) on Debian 13, Ubuntu 26.04 and Fedora 45 showed instead:

- GNOME (Mutter, GNOME Shell) and Cinnamon (Muffin) have no such protocol, and their own socket lists nothing
  privileged: they keep capture and remote input on D-Bus;
- the protocol is not sufficient: KWin 6.3 and 6.6 hide only its manager on the restricted socket, so data-control stays
  listed and a client read another client's clipboard through it (6.8 hides data-control, but still lists the layer
  shell and more); Hyprland 0.53's lists virtual input, and a client typed through it;
- sway, labwc and Hyprland 0.55 hide every privileged interface on the restricted socket.

**Options.** Decide by compositor name; decide by the presence of the protocol; decide by what the app's socket
actually lists.

**Decision.** Before starting anything, `run` reads the registry of the socket the app will get (the restricted one
where the compositor offers it, else the compositor's own) and refuses a windowed app when it lists a privileged
interface, naming it and what it allows. The manifest permission `full_wayland` accepts the risk: the app then runs
with a warning. It is a permission, not a run option, so menu entries and file opening work for an app you decided
about, and so a warning that scrolls past is never taken for consent.

**Consequences.** Apps run on GNOME, sway, labwc and Hyprland 0.55 (and on Cinnamon 6.4; Cinnamon 6.8 offers the layer
shell and is refused) without the permission. **KWin is refused**, like any compositor whose app socket lists a
privileged interface: accepting what it lists there would grant what `full_wayland` grants without asking, and would go
stale with KWin. Plasma users need `full_wayland` per app: asked in December 2026, KDE answered that KWin keeps the
layer shell, the Plasma shell, output management, the appmenu manager and the desktop controls on restricted sockets by
design. With `full_wayland` the app still gets the restricted socket, which KWin 6.8 treats as sandboxed. Should KWin
stop offering `wp_security_context_v1`, the app would get KWin's own socket and `full_wayland` would then give fake
input, screen casting and clipboard reading ([watched](../deferred.md#open-work)). Ordinary copy and paste is not
affected anywhere: it uses the core clipboard, which needs keyboard focus (measured on every compositor, in both
directions). The measurements are of headless compositors, not of full desktop sessions.

**Revisited** when the filtering Wayland proxy was built ([the decision](wayland-proxy.md)). What still holds: the app
gets the restricted socket wherever the compositor makes one, and `full_wayland` remains a permission, not a run option.
Should KWin stop offering `wp_security_context_v1`, the proxy would still hide fake input, screen casting and
data-control from an app without `full_wayland`, but an app with it would see them
([watched](../deferred.md#open-work)).
