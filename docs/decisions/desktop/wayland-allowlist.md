# Unknown Wayland interfaces are hidden

*Decision on [desktop access](index.md). Until December 2026 an app whose socket listed one was refused; the
[filtering proxy](wayland-proxy.md) now hides it instead.*

**Context.** A list of privileged interfaces alone lets through a dangerous interface nobody has classified yet: on a
compositor that was not measured (niri, river, COSMIC), or in a new version of one that was. A list that refuses too
much is no better: GNOME, the desktop most users run, lists a few globals that are not harmless to the letter, and an
app that needs `full_wayland` on every common desktop is not in a jail at all.

**Decision.** appjail keeps two tables (`wayland.py`): the privileged interfaces, by kind, and `RATIONALE`, the
interfaces allowed with the reason for each. An interface in neither is *unknown* and hidden like a privileged one by
the [filtering proxy](wayland-proxy.md), unless the app has `full_wayland`. The test suite fails when a saved registry
from the measurements holds an unclassified name, and when an allowed name has no reason.

A global is classified by what it gives the app, never by whether refusing it would refuse a common desktop. Three
questions, in this order:

1. **Can it act on, or observe, other apps, the screen, input in general or the user's activity, beyond the app's own
   focus?** Then it is privileged and hidden from an app without `full_wayland`.
2. **Does it hand over a host resource that a permission gates, or reach a service the app could not otherwise reach?**
   Then it is allowed only as an *accepted limit*: the cost is bounded, it is written down here and on
   [the Wayland page](../../understand/desktop/wayland.md), and the entry says what ends the exception.
3. **Otherwise** it acts on the app's own surfaces, buffers or settings, on input while the app has the focus, behind a
   token that another client or the compositor handed over, or it only describes the hardware. It is allowed, with the
   reason and where its protocol was read in [the generated table](../../reference/policy.md#wayland-interfaces).

The rule works in both directions: it keeps harmless globals visible to the apps that use them, and it stops a global
from being allowed because a compositor lists it.

## The accepted limits

| Interface | What it gives | Why it is allowed | What would end the exception |
|---|---|---|---|
| `ext_idle_notifier_v1` | Whether the user is idle | A privacy signal; no request acts on anything. Refusing it refuses sway and Hyprland | A permission of its own for idle notification |
| `zwp_idle_inhibit_manager_v1` | Keeps the screen on or unlocked while the app's window is visible | Video players and presentations need it | A permission of its own for idle notification and inhibition |
| `wp_color_manager_v1` | The colour profile (ICC) of each output | A hardware fingerprint, like the make and model of `wl_output`, which every app gets | A permission of its own for the hardware description of the outputs |
| `kde_output_device_v2`, `kde_output_device_registry_v2` | The outputs with their EDID and serial numbers | The same: a hardware fingerprint, no control | The same |
| `gtk_shell1` | The window hints GTK sends (application id, startup notification, modal), and two things beyond the app's own window. **Any client can take the keyboard focus** from another app, with no token: `gtk_surface1.present(0)` (Mutter treats timestamp 0 as "now" and skips its focus-stealing check), or `gtk_shell1.notify_launch` followed by `gtk_surface1.request_focus` with the same id (the app makes the startup sequence itself). Measured on Mutter, Muffin and Cinnamon on Debian 13, Ubuntu 26.04 and Fedora 45 (`tests/compositors/focus_steal.py`): a window-only client had the focus, the other window had lost it; a client that sent nothing, or `present` with an old timestamp, did not take it. After the steal the app received the keys the user typed in what they took to be the other window. **The [proxy](wayland-proxy.md) drops these three requests** (every `present`, whatever its timestamp), so this part of the limit is closed. Second, `set_dbus_properties` (and, from version 7, `set_a11y_properties`) gives GNOME Shell a bus name and object paths that it builds `org.gtk.Actions` and `org.gtk.Application` proxies to, on the host session bus (`shell-app.c`) | Every GNOME and Cinnamon 6.4 lists it and GTK clients bind it, so hiding it would take GTK's window hints from them all. The proxies are calls the shell makes to a name it was given, read mostly and only to services that implement those interfaces | A compositor that checks the name against the client's own connection, or a reason to drop `set_dbus_properties` too |

**`org_kde_kwin_idle` is hidden** (December 2026; it was an accepted limit while KWin was refused anyway). It is KDE's
own idle protocol, which `ext-idle-notify-v1` took over: wayland.app lists it as deprecated, and KWin 6.8.2 offers both
(measured on Fedora 45, on its own socket and on the restricted one). Its `simulate_user_activity` resets the idle timer
with no window on screen, which an idle inhibitor (allowed) needs a visible window to do: the first question ("the
user's activity, beyond the app's own focus") puts it under "desktop". An app that only wants to *know* about idleness
loses nothing where it uses the standard protocol: KDE's own client library, KIdleTime, does ([its Wayland
poller](https://github.com/KDE/kidletime/blob/master/src/plugins/wayland/poller.cpp) wraps `ext_idle_notifier_v1`). What
it breaks is a client that binds only the KDE global; that was not searched for beyond KIdleTime. `run --verbose` names
what was hidden, and `full_wayland` gives it back. Idle notification as a permission of its own was
the other way out and is not built: it would add a grant, a check box and a warning for a privacy signal, while the one
request that acts is hidden by this. It stays the way out if `ext_idle_notifier_v1` ever proves too much to allow.

Two kinds of allowed interfaces needed a closer look and fall under the third question: those that act only
while the app has the focus, `zwp_keyboard_shortcuts_inhibit_manager_v1` (an app may keep the desktop's shortcuts from
reaching the compositor while it has the focus; whether a compositor keeps a way to take the shortcuts back was not
measured) and `zwp_pointer_constraints_v1`; and the capture-*source* managers, which name a screen or a window as a
source without capturing (the copy manager, privileged, is what captures).

Interfaces seen on Fedora 45 are privileged under "windows": `kde_lockscreen_overlay_v1` (a surface shown over the lock
screen) and `org_kde_plasma_activation_feedback` (it tells any client which app is being started, which is what refusing
the toplevel lists keeps from an app). Two more are privileged under "windows" since the reassessment of 2026-11-15,
because each makes the shell reach something the app names, and only KDE or Cinnamon 6.8 lists them (the proxy hides
both):

- `org_kde_kwin_appmenu_manager` lets the app name a D-Bus service and path that the shell then calls as a menu;
- `xapp_shell_v1` (Cinnamon 6.8) was allowed on the belief that Muffin only stores its hints. Its definition (Muffin
  6.8.1) says the icon may be "an absolute path to an icon file that the compositor and its desktop shell should use":
  the shell would open a file the app picks, and the app can write one in its own home.

**Options rejected.** A separate, weaker permission for unknown interfaces (`full_wayland` already means "more than
appjail vouches for"); measuring every compositor first (some are not packaged for the supported systems, and the tables
protect without measuring them). Refusing `wp_drm_lease_device_v1` was proposed in the reassessment of 2026-11-15 and
withdrawn, because it put every GNOME user on `full_wayland`; since the proxy it is hidden instead, and classified as
privileged (kind "devices": a GPU render node without the `gpu` permission).

**Consequences.** A compositor update that adds a harmless interface hides it from apps until it is classified; an app
that needs it loses that feature, `run --verbose` names it, and users are asked to report it. The sensitive interfaces
are judged by version too: each is shown up to the version whose protocol was reviewed (`wayland.REVIEWED`, in [the
generated table](../../reference/policy.md#wayland-interfaces)); the others by name, a new version being assumed to keep
its scope. The proxy filters a global the compositor adds later as it is announced. The protocol of every allowed
interface was read, and the generated table says where.

**Revisit when** a commonly used compositor's new interface is reported, an app is shown to need `org_kde_kwin_idle`, or
idle notification gets a permission of its own.
