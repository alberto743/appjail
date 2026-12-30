# Wayland goes through a filtering proxy

*Decision on [desktop access](index.md), built in December 2026.*

**Context.** appjail used to read the registry of the app's socket once, before the start, and then accept the whole
socket or refuse the app ([The Wayland socket is judged by what it lists](wayland-registry.md)). That cost three
things:

- **KDE Plasma refused every app with a window.** KWin keeps the layer shell, the Plasma shell, output management, the
  appmenu manager and the desktop controls on its restricted socket by design (KDE's answer, December 2026). On Plasma
  `full_wayland` was needed per app, and so it no longer told anything apart.
- **Two accepted limits on GNOME.** `wp_drm_lease_device_v1` sent a GPU render node to an app without `gpu`, and
  `gtk_shell1` let any app take the keyboard focus. Refusing either would have refused all of GNOME.
- **Blind spots.** A global the compositor added after the start was not seen, and interfaces were judged by name, not
  version.

**Options.** Keep refusing whole sockets; patch each compositor (KDE declined); put a filter between the app and the
compositor.

**Decision.** Every app with a window talks to the compositor through `wlproxy.py`, in a jail of its own (no network, no
home, the seccomp filter, and Landlock where the kernel has it), started by `wayland.FilteringProxy` as `xdg-dbus-proxy`
is started for D-Bus. The proxy sits in front of the restricted socket when the compositor makes one, else in front of
the compositor's own. It:

1. **hides** every global that is privileged or unknown (`wayland.privileged`), as it is announced, also later in the
   session, and drops `global_remove` for a name it never showed;
2. **caps the versions** of the sensitive interfaces (`wayland.REVIEWED`: `gtk_shell1`, `xdg_activation_v1`, the data
   device, the primary selections, text input, shortcuts inhibit, pointer constraints) at the version whose protocol was
   reviewed;
3. **refuses a bind** to a name it did not show, under another interface, or above the version it showed: the
   connection ends with a protocol error, and `run` prints a warning;
4. **drops** `gtk_surface1.present`, `gtk_surface1.request_focus` and `gtk_shell1.notify_launch`, the requests that let
   a client take the keyboard focus;
5. **fails closed**: a malformed message, the id of a live object that the proxy follows (the registries, `gtk_shell1`,
   `gtk_surface1`) given again (the compositor checks the ids of the others), or file descriptors cut off
   or piling up without a message, ends that client's connection, never the proxy or the app's other connections. The
   file descriptors that came with the refused bytes are closed, and a protocol error never carries those of an event
   still incomplete;
6. **stays small**, whatever the app sends: what waits for a slow peer is bounded per direction (4 MiB and 256 file
   descriptors, after which the sender is not read until the peer takes some), a connection tracks at most 4096 of the
   objects it decodes, and a name from the wire that a log line carries is cut to 64 printable characters. A proxy that
   runs out of file descriptors refuses new connections, says so once and goes on serving the others.

`full_wayland` keeps the proxy. With it the privileged and unknown globals are shown, but the caps and the dropped
requests stay. The compositor's socket as it is remains available for one run, for debugging only, with
`run --unfiltered-wayland`; it is not a permission and is never saved. What the proxy hides is not reported at every
start: `run --verbose` lists it, and [the Wayland page](../../understand/desktop/wayland.md) lists it per compositor.

The proxy is written in Python with the standard library, like the rest of appjail. A pass-through costs 2 to 3 % of
one core for a client drawing at the display's rate
([evidence](../../develop/performance-evidence.md#a-wayland-proxy-in-python)). A C++ prototype of the same filter, built
against the same tests, is kept unshipped in `native/wlfilter/`, in case a real app is shown to lose frames because of
the Python proxy.

**The language.** A filter of a few hundred lines that parses hostile bytes could have been written in several
languages:

| Language | For | Against |
|---|---|---|
| **Python, standard library** (chosen) | no build and no new supply chain: it ships in the same pure wheel. Memory-safe: a bug in the parser is an exception, which closes the connection | four times the CPU per gibibyte of C++, and more memory per connection |
| Rust | memory-safe at native speed | a toolchain, a supply chain and a binary per architecture, shipped as a platform wheel or as one more pinned tool |
| C, C++ | small and fast; `xdg-dbus-proxy`, the closest model, is C | a parser of hostile bytes in a memory-unsafe language: the jail contains a bug but does not prevent it |

If native code is needed one day, it will be C++, not Rust: what parses hostile bytes should be in a language the
maintainer masters.

**Prior art.** None of these could be used as it is:

- [`xdg-dbus-proxy`](https://github.com/flatpak/xdg-dbus-proxy) filters D-Bus, not Wayland. It is the model for the jail
  and the lifetime.
- [Sommelier](https://chromium.googlesource.com/chromiumos/platform2/+/HEAD/vm_tools/sommelier/README.md) (ChromeOS) is
  a nested compositor, not a filter.
- [wayland-proxy-virtwl](https://github.com/talex5/wayland-proxy-virtwl) relays only the interfaces it implements, for
  virtual machines: the closest in mechanism, for another purpose.

## What building it showed

- **Every `present` is dropped**, not only those with the timestamp 0. Mutter skips its focus-stealing check for 0, but
  a timestamp a client makes from the monotonic clock is not older than the user's last input either, and would pass
  it. GTK 3 raises its own window with `present`. That is lost, and `xdg_activation_v1`, which needs a token, is the way
  left.
- **The proxy connects to the compositor once per client.** The app, the private Xwayland and their children each open
  their own Wayland connection. So the compositor's socket is bound read-only into the proxy's jail, rather than one
  connection made before the jail starts.
- **The listening socket is made by `run`** and handed to the proxy as a file descriptor, so the proxy's jail sees no
  directory of the host.
- **`run --verbose`** is new: it is the verbose log of the hidden globals and of the dropped requests.
- **Ending a connection never blocks the proxy.** Synthetic peers (`tests/wlsynth.py`) found two flaws, in both
  implementations:
    - When one end closed, or a client was refused, the proxy wrote what was still queued for the other end, and the
      protocol error, with blocking writes. A client that did not read held up every other client of the app for
      about a second (the C++ prototype could even loop for good). Now the end that is gone closes at once. The other
      end gets what waits for it through the same event loop, as long as it reads within 2 seconds (`CLOSE_GRACE`), and
      is then closed.
    - When the compositor posted a protocol error and closed while the client kept writing, the client's next request
      could not be written (`EPIPE`). The pair then ended with the error still unread in the proxy's socket, so the
      client never learned why. Now a failed write counts as the end of that side: what it sent before going is read,
      filtered as ever, and passed on, the error included. When the proxy refuses a client itself, its error stays the
      last thing the client gets.
- **A review of the code** (CodeRabbit) found more of the same kind, fixed in both implementations with tests that run
  each:
    - A compositor whose queue of new connections was full made the proxy's connect wait, and every client with it. The
      connect no longer waits: that client is refused, with a warning.
    - The proxy wrote to the open end of an ended pair after its 2 seconds when the event came just before they ran
      out; it no longer does.
    - The proxy said it was ready before it watched its listener and its pipe, so a failure there looked like a proxy
      that stopped later. A C++ prototype whose log could no longer be read was ended by `SIGPIPE`; its log now fails
      quietly, as the Python one does.

**Consequences.**

- Apps with a window run on KWin, Cinnamon 6.8, Wayfire, Cage and Weston without `full_wayland`. A KDE app loses its
  global menu (`org_kde_kwin_appmenu_manager` stays hidden: it would let the app make the shell call another app's
  menu, and an app without a session bus cannot publish one anyway).
- An app that looks for a hidden global does not find it, and loses that feature, not its window. One that binds a name
  it was never shown ends its own connection (point 3 above).
- `wp_drm_lease_device_v1` is hidden, and is now classified as privileged (kind "devices").
- `gtk_shell1` keeps its window hints but loses its focus requests. `set_dbus_properties` and `set_a11y_properties`
  remain an accepted limit ([the allow list](wayland-allowlist.md)).
- A compositor that adds a global later no longer surprises the rule: the proxy filters it as it is announced.
- An app drawing without vsync loses nothing measurable on an idle machine. With every CPU busy the proxied client
  lost a sixth of its frame rate once, and a quarter in the first measurement, which was probably taken on a busy
  machine. A client at the display's rate is not slowed. Both implementations were measured side by side, against
  synthetic peers and on the compositors of the three supported systems
  ([evidence](../../develop/performance-evidence.md#the-filtering-proxy-python-and-c)).
- A new version of a sensitive interface is not shown until it is reviewed. The test suite fails when a saved registry
  lists a version above its cap, so the compositor assessment or CI triggers the review, not users.

**Revisit when** a real app is measured to lose frames because of the proxy (then the C++ prototype), a tool that needs
one kind of privileged protocol is wanted (then per-kind permissions, with `full_wayland` kept as the shorthand for all
of them), or a compositor applies its focus-stealing check to `gtk_shell1`'s requests.
