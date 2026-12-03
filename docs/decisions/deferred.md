# Deferred and planned work

What has been decided *not yet*, with the reason and the condition for taking it up. Each item has its full reasoning
on the decision page linked.

## Open work

Every open item is one row with one status. The status says what unblocks it; the table is sorted by how close each
item is to being taken up. The Scheduled rows are planned code work the maintainer approved; nothing else below is
started without the maintainer.

- **Scheduled**: the maintainer set a date or an event.
- **Waiting**: an outside event, not under the maintainer's control.
- **Recurring**: done again at every occurrence of the event.
- **Undecided**: the maintainer's call, with no date.
- **Paused**: evaluated, then stopped by the maintainer.
- **Deferred**: a feature not built now, with the condition for taking it up.

| Item | Status | Waiting on | Next step, or why not now | Reasoning |
|---|---|---|---|---|
| A check of the extracted tree by metadata | Scheduled | approved by the maintainer in December 2026; first | The checks before every run hash the image and the whole tree: two thirds of the time until Obsidian's window is drawn. Record each entry's inode, size, times, mode and link count; hash in full only when one differs, after extraction and `update`, and from time to time. A decision page records what it no longer catches (silent disk corruption between full checks). Three choices are open on the design page | [design](../develop/tree-check-design.md), [performance](../develop/performance-evidence.md) |
| A filtering Wayland proxy | Scheduled | approved by the maintainer in December 2026; after the check by metadata | appjail can only look at an app's socket, not shape it, so every privileged global a compositor leaves on it refuses the app (KWin's layer shell, Plasma shell, output management, appmenu and desktop controls; KDE keeps them on restricted sockets by design, asked in December 2026) and two allowed globals stay visible (GNOME's DRM file descriptor and `gtk_shell1`'s focus requests). The proxy hides them instead of refusing the app, refuses binds to hidden names and drops the focus requests, in a jail of its own as `xdg-dbus-proxy` is. Decided: Python, shipped (a pass-through measured at 2–3 % of a core for a client at the display's rate); a C++ prototype against the same recorded streams, measured and kept unshipped in `native/wlfilter/`; a version cap on the sensitive interfaces; `full_wayland` keeps the proxy with the privileged globals shown | [Unknown Wayland interfaces are refused](desktop/wayland-allowlist.md), [design](../develop/wayland-proxy-design.md), [performance](../develop/performance-evidence.md) |
| KWin without restricted sockets | Waiting | KWin stops offering `wp_security_context_v1` (its 6.8 commit [`97b5274a`](https://invent.kde.org/plasma/kwin/-/commit/97b5274a4f45dc5801da15231a9dfd7c682298c2) mentions plans to move away from it) | appjail would fall back to KWin's own socket and refuse the app, which is safe; but `full_wayland` would then give fake input, screen casting and clipboard reading, since KWin treats as sandboxed only security-context clients and Flatpak or snap units. Then decide whether `run` refuses `full_wayland` where no restricted socket is made and input or capture globals are listed | [The Wayland socket is judged by what it lists](desktop/wayland-registry.md) |
| Re-check related projects and references | Recurring | each minor release | Re-check the facts on related projects and the references cited on the concept pages | [related projects](project/related-projects.md) |
| Reporting upstream the crashes found while measuring | Undecided | the maintainer | Muffin and Cinnamon on `wl-copy`/`wl-paste`, Hyprland 0.53.3 when a window closes | [assessment](../compositor-assessment/ASSESSMENT.md) |
| Other architectures (arm64) | Paused | the maintainer resumes it | Evaluated: moderate code, expensive verification | [platform](project/platform.md) |
| GPG tier (tier 2) | Deferred | a wanted app signs with GPG and has no attestation | A signature proves a key, not its owner; it needs a per-app key pin, a jailed `gpgv` and update rules, while attestations and the quarantine hash already cover attested and unattested apps | [evidence tiers](acquisition/evidence-tiers.md) |
| Resolvers for other forges (GitLab, Codeberg/Forgejo, SourceForge, vendor sites) | Deferred | a wanted app is released only on another forge | Only GitHub is supported; other forges offer no per-asset digest or attestations, so tier 4 at best. In November 2026 the appjail-db catalog listed 13 apps on GitLab or Forgejo and about 180 pointing to vendor sites | [sources](acquisition/sources.md) |
| An allowlisting proxy for the LAN | Deferred | host filtering for `network` is wanted | With `network`, other hosts on the LAN stay reachable; attacks on them are outside the threat model | [network](desktop/network.md) |
| A restricted camera connection for apps that use PipeWire without the portal | Deferred | a wanted app needs a PipeWire camera and does not use the portal | Such an app sees only the private audio graph, which has no camera. appjail could call the portal for it and hand it the restricted connection as its `pipewire-0`; that needs a relay and a way to merge it with the private graph, and nothing measured shows an app that needs it. Webcamoid is not one: its V4L2 plugin works and its PipeWire plugin does not load | [camera](desktop/camera.md) |
| A pty proxy for terminal apps | Deferred | terminal apps are often granted `raw_terminal`, or the grant proves too coarse | Give the app a pseudo-terminal of its own and pass its output through a byte-level filter that keeps what drawing needs (colours, cursor movement, erase, charsets, alternate screen, mouse modes, title push and pop) and drops OSC, DCS, APC, PM, SOS, C1 controls and the queries whose replies reach your input, forwarding keystrokes and window-size changes, so terminal apps need no grant. Measured: htop sends none of the dropped classes. Costs: a state machine on untrusted bytes (sequences split across reads), which belongs in a jail of its own like `xdg-dbus-proxy`, an allow-list to keep right as terminals add extensions, and an app that sees a different pty from yours | [terminal output](isolation/terminal-output.md) |
| An opt-in narrower view of the host's system | Deferred | the host's programs and package list are judged to matter for an app or a threat, and a trial of interactive paths and Electron apps is done | Decided to keep the host's `/usr`; the limit is documented. If built: an opt-in per-app list of the host programs an app may run (a fixed short list broke two of four apps; a traced-files view needed a thousand mounts and failed one), recorded by a trace mode and reviewed at `update`. It would hide programs and menu entries, not package names or library versions | [decision](isolation/host-view.md), [evidence](../develop/host-view-evidence.md) |

## Not yet verified

Checks that need hardware, a desktop session or a network the test guests do not have. They are manual checks on a real
machine.

- Portals: the GNOME and KDE backends and their interactive dialogs (only the GTK backend is tested), and revoking a
  camera or screen share in the desktop's privacy settings.
- Compositors: a full desktop session (GNOME, Plasma, Cinnamon) with its daemons, the bus names they add and the Wayland
  globals they list; only headless or nested compositors were measured
  ([what the assessment does not cover](../develop/assessing-compositors.md#what-this-does-not-cover)).
- Camera: whether Webcamoid fixes its device listing (its V4L2 plugin lists `/dev` by file type, see [GPU and
  camera](../understand/desktop/devices.md#limits)); a capture from a real webcam (a laptop camera was used only for the
  listing), unplugging while the app runs, and a real camera through the Camera portal.
- Xwayland: GPU acceleration; clipboard and drag and drop through the `xwayland-rootful` window (briefly tested on
  GNOME).
- D-Bus: real MPRIS players and tray icons with process-id names.
- Audio: a real headset and microphone, the desktop's microphone indicator; two apps at once.
- URL handlers: a real click on a link in Plasma (Dolphin) or Cinnamon (Nemo, the menu) in a full session, and a login
  flow with a real service (Obsidian's links open notes). The launchers of KDE and Cinnamon, `xdg-mime default`,
  `gio open`, `xdg-open` and a real Electron application (Obsidian; Joplin's own check is unreliable) were measured in
  the guests ([evidence](../develop/url-handler-evidence.md)).
- Network: IPv6 over a real internet route (tested only on a simulated network).
- GUI: `appjail-gui` opening once, without jumping, on a real desktop with two monitors, and keeping its size and
  divider across a restart (measured under headless mutter with two virtual monitors); on a desktop at 200 %, drawn
  at twice the size with every page in view, within the monitor it opens on (stacked monitors, read from `xrandr`;
  the guests reproduce 192 dpi text through fontconfig).
