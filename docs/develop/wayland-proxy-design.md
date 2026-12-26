# A filtering Wayland proxy: design

The design of work approved by the maintainer in December 2026, kept as the record of how it was planned. It is built:
the decision is [Wayland goes through a filtering proxy](../decisions/desktop/wayland-proxy.md), and the behavior is
described on [Wayland](../understand/desktop/wayland.md). Four things changed while building it (listed on the decision
page): every `gtk_surface1.present` is dropped, not only those with the timestamp 0; the proxy connects to the
compositor once per client, through the socket bound read-only into its jail; `run` makes the listening socket and hands
it over; and `run --verbose` is the verbose log. Written in December 2026, after KDE answered that KWin keeps its
privileged globals on restricted sockets by design.

## The problem

appjail gives an app the compositor's socket as it is (the restricted one when the compositor makes one). It reads the
registry once, before the app starts, and can only accept the whole socket or refuse the app. Three costs follow:

- **KDE Plasma.** KWin lists the layer shell, the Plasma shell, output management, the appmenu manager and the
  desktop controls on its restricted socket, so every app with a window needs `full_wayland`. On Plasma, then, the
  rule never refuses an app, and the warning at every start becomes noise.
- **Accepted limits.** On GNOME an app receives a GPU render-node descriptor through `wp_drm_lease_device_v1`. On
  GNOME and Cinnamon 6.4 it can take the keyboard focus through `gtk_shell1`. Both are allowed only because refusing
  them would refuse every GNOME user.
- **Blind spots.** A global the compositor adds after start-up is not seen. Interfaces are judged by name, not by
  version.

## What the proxy does

```
app ── wayland-0 (served by the proxy) ── proxy, in its own jail ── restricted socket (or the compositor's) ── compositor
```

`run` gives the app a socket served by the proxy instead of the compositor's. The proxy:

1. **Hides globals.** It forwards a `wl_registry.global` event only when the interface is allowed by the existing
   tables in `wayland.py` (`RATIONALE`), and it caps the version of the sensitive ones at the one that was reviewed (the
   proposal capped every interface; [the decision](../decisions/desktop/wayland-proxy.md) keeps the cap to those). It
   drops `global_remove` for names it never showed. It does the same for globals the compositor adds later.
2. **Refuses binds.** A `wl_registry.bind` to a name the proxy did not show, or at a higher version than it showed,
   ends the connection with a protocol error. A client that guesses a name gets nothing.
3. **Filters requests** on allowed interfaces where a single request is the problem. The first case is
   `gtk_surface1.present` with timestamp 0, `gtk_surface1.request_focus` and `gtk_shell1.notify_launch`, the
   focus-stealing paths measured in `tests/compositors/focus_steal.py`. Each filtered request is dropped and logged.
4. **Fails closed.** A malformed header, a size beyond the limit, an unknown object in a tracked position, too many
   fds, or any exception ends that client's connection, never the proxy's other clients.

What changes for the user:

- **The rule hides instead of refusing.** A privileged or unknown global is hidden, and the app starts. Most apps
  never bind these globals. An app that does bind one loses the feature it gave (a KDE app's global menu, for
  example). It does not lose the window.
- **`full_wayland` becomes a rare opt-out.** It is only for a tool that really needs a privileged protocol, such as a
  screenshot tool or a panel. With it the app gets the compositor's socket directly, as it does today.
- **Accepted limits end.** `wp_drm_lease_device_v1` is hidden. The `gtk_shell1` exception keeps the interface but
  loses its focus requests.
- **A new limit.** The plan expected an app drawing without vsync to lose about a quarter of its frame rate; built and
  measured, it loses nothing on an idle machine and about a sixth when every CPU is busy
  ([evidence](performance-evidence.md#a-wayland-proxy-in-python)).

## What it must understand of the protocol

The proxy has to frame every message (the header: a 32-bit object id, then the size in the upper 16 bits and the
opcode in the lower 16 bits). It forwards file descriptors from the socket's ancillary data in the order received. The
protocol keeps their order the same as the order of the fd arguments in the messages, and any byte may carry them, so
the proxy must not reorder bytes across a forward ([the wire format][wire]). It decodes the body of very few messages:

| Message | Why |
|---|---|
| `wl_display.get_registry` (request) | which ids are registries |
| `wl_registry.global`, `global_remove` (events) | what to show |
| `wl_registry.bind` (request) | the name, interface and version asked; the new id's interface is known from here |
| `gtk_shell1.get_gtk_surface` (request) | the new id is a `gtk_surface1` |
| the filtered requests above | their arguments (a timestamp) |
| `wl_display.delete_id` (event) | an id may be reused: forget what it was |
| `wl_display.error` (event) | pass through, then close |

No other object needs to be known. It can only be created from an allowed object, so it has an allowed interface.
The proxy does not need the whole protocol or code generated from every XML file. It needs the signatures of the
messages above, written once and checked against the protocol files in the tests.

Two rules keep the fd order right without knowing every signature:

- The proxy drops only messages that carry no fd: `global`, `bind`, `present`, `request_focus` and `notify_launch`
  have none.
- It forwards each read's fds with the bytes of that read, in order.

## The jail and the lifetime

The proxy runs outside the app's jail, in a jail of its own built by `jail.py`, as `xdg-dbus-proxy` does
(`dbusproxy.py`). That jail has:

- no network;
- no home;
- two sockets: the upstream one, connected before the jail starts, and the listening one, bound into the app's jail;
- the seccomp filter and Landlock.

It lives as long as the app does. When the app's jail ends, the listening socket closes and the proxy exits (the
pattern of `linger.py` and the restricted socket's close pipe). The registry check at `run` becomes the proxy's own
start-up: the proxy reads the registry, and `run` refuses only when something the app cannot do without is missing,
which today is never.

## The language

The benchmark answers the performance question
([evidence](performance-evidence.md#a-wayland-proxy-in-python)):

- In pure Python, a pass-through costs 2 to 3 % of one core for a client at the display's rate and adds 0.02 ms to a
  round trip.
- It reached its limit at about 37,000 messages a second in that measurement (52,000 at 22 % of a core when repeated
  on an idle machine).
- The lookups per message that a filter adds are small next to the framing measured there.

| Language | For | Against |
|---|---|---|
| **Python, standard library** (recommended) | No build, no compiler, no new supply chain. It ships in the same pure wheel and keeps "standard library only". It is memory-safe, so a parser bug is an exception, which closes the connection (fail closed). It can be run by the system interpreter as an embedded script, as `relay.py` and `linger.py` are | Speed: four times the CPU per gibibyte of C++; an unthrottled client loses about a sixth of its frame rate on a busy machine. Memory per connection is higher than in C |
| Rust | Memory-safe parsing at native speed | A toolchain and a supply chain (vendored crates, or none); a binary per architecture. The binary would have to ship either as a platform wheel or as a pinned release asset installed like the pinned tools (`tools.py`). Either way, "standard library only" in the principles changes |
| C | Small and fast. `xdg-dbus-proxy`, the closest model, is C | A parser of hostile bytes in a memory-unsafe language, maintained here. The jail contains a bug but does not prevent it |
| C++ with pybind11 | Native speed | **Not a fit.** pybind11 binds C++ into the Python process, but the proxy is a separate jailed process that Python never calls. The bindings would add a build dependency and buy nothing. A native proxy would be a standalone program, which brings back the C and Rust rows |

The recommendation is Python first: the numbers allow it, and it changes nothing in how appjail is built and
shipped. Native code is reconsidered if a real app (not a demo client) is measured to lose frames because of the
proxy. Rust would then be preferred to C, because it parses hostile bytes.

## Prior art

| Project | Language | What it is |
|---|---|---|
| [`xdg-dbus-proxy`](https://github.com/flatpak/xdg-dbus-proxy) | C | A filtering proxy for D-Bus, from Flatpak, which appjail already runs in a jail of its own: the model for the jail and the lifetime |
| [Sommelier](https://chromium.googlesource.com/chromiumos/platform2/+/HEAD/vm_tools/sommelier/README.md) | | A nested Wayland compositor for ChromeOS that delegates compositing to the host compositor and can run in a jail or a VM. It is a compositor, not a filter |
| [wayland-proxy-virtwl](https://github.com/talex5/wayland-proxy-virtwl) | OCaml | A proxy for virtual machines (virtio-gpu) that generates the registry it offers and relays only the interfaces it implements. Closest in mechanism, written for another purpose |

None of them is a filtering proxy for a sandbox that could be used as it is.
`wp_security_context_v1` leaves the choice of what to hide to the compositor
([security-context-v1](https://wayland.app/protocols/security-context-v1)), and KWin's choice is the reason for this
page.

## Tests

- **Unit tests** of the framing, the registry filter, the bind refusal, the version cap, the dropped requests and
  `delete_id` reuse, on recorded byte streams (with fds) and on hostile ones: truncated headers, sizes below 8 or above
  the limit, ids out of range, a bind to a guessed name, fds without a message.
- **Fuzzing** the parser with random and mutated streams in the suite. The proxy must close the connection and never
  hang or forward a hidden global.
- **Compositor guests**:
  - KWin 6.3, 6.6 and 6.8 run an app without `full_wayland`, and the hidden globals are absent from a client's
    registry;
  - mutter: the render-node descriptor is gone, and `focus_steal.py` no longer takes the focus;
  - sway and labwc: an app runs as before.
  The saved registries of the assessment are replayed through the filter.
- **The real apps** of the approved list (Lagrange, Obsidian, Joplin, the X11 app through the private Xwayland) work
  through the proxy, with the benchmark rerun for each.

## Answered by the maintainer (December 2026)

1. **Language:** Python, as recommended. If native code turns out to be needed, C++ rather than Rust: the code that
   parses hostile bytes should be in a language the maintainer masters.
2. **Reporting:** the globals hidden at start are not reported on each run (a verbose log, and the list per compositor
   in the documentation, instead). A bind to a name the proxy never showed closes the connection with a clear warning.
3. **KDE's global menu** (`org_kde_kwin_appmenu_manager`) stays hidden. An app without a session bus cannot publish a
   menu anyway, and the global would let it make the shell call another app's menu.

4. **Version cap** on the sensitive interfaces only: `gtk_shell1`, `xdg_activation_v1`, the data device, primary
   selection, text input, shortcuts inhibit and pointer constraints. A review of a new version reads the diff of the
   protocol XML and puts the three questions to each new request and event. It reads the compositor's source where the
   XML is vague, raises the cap in `wayland.py` and records where the XML was read. A test fails when a saved registry
   lists a version above the reviewed one, so a review is triggered by the assessment or CI, not by users. Other
   interfaces stay judged by name.
5. **`full_wayland`** keeps the proxy: the privileged and unknown globals are shown, and the filters of single requests
   stay (option B). Permissions per kind (capture, input, clipboard, windows, desktop, the kinds of `PRIVILEGED`) are
   added only when a tool that needs one is wanted (option C), with `full_wayland` kept as the shorthand for all of
   them. The compositor's socket unfiltered (option A) remains only as an escape for debugging a single run, not as a
   permission.
6. **Prototypes in two languages:** the filter is written in Python and in C++ against the same recorded streams, and
   both are measured. The Python one is shipped. The C++ one is kept, not shipped, in a directory of its own
   (`native/wlfilter/`, outside the wheel and the sdist), to resume if a real app is shown to lose frames because of the
   Python proxy.

[wire]: https://wayland.freedesktop.org/docs/book/Protocol.html
