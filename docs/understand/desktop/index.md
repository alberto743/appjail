# Desktop access

A desktop app is useful because it talks to the rest of the desktop: it draws windows, plays sound, opens files you
choose, sends notifications, reaches the network. Each of these is a channel to something outside the jail, and each
channel is also a way out: the same socket that lets an app draw a window may let it capture the screen; the same bus
that carries a notification can reach the service that runs commands. This part explains each channel, what an
unrestricted one would allow, and how appjail narrows it.

## The channels

<figure>
<svg viewBox="0 0 720 488" role="img" aria-labelledby="dk-title dk-desc" style="max-width:100%;height:auto;font-family:inherit">
  <title id="dk-title">The channels between an app jail and the desktop</title>
  <desc id="dk-desc">The app jail on the left; each channel to the desktop on the right passes a check or a helper that narrows it: the filtering proxy on the Wayland socket, a private Xwayland inside the jail, the D-Bus proxy in its own jail, the portal identity, the private audio graph in its own jail, pasta for the network, only the device nodes granted, the menu entry with its link relay, and the accessibility bus behind a proxy of its own.</desc>
  <style>
    .dk-jail { fill: var(--md-code-bg-color, #f2f4f7); stroke: var(--md-accent-fg-color, #0284c7); stroke-width: 1.6; }
    .dk-help { fill: var(--md-code-bg-color, #f2f4f7); stroke: var(--md-accent-fg-color, #0284c7); stroke-width: 1.4; stroke-dasharray: 6 3; }
    .dk-host { fill: var(--md-default-bg-color, #fff); stroke: var(--md-default-fg-color--light, #777); stroke-width: 1.3; }
    .dk-t { fill: var(--md-default-fg-color, #222); font-size: 14px; font-weight: 600; }
    .dk-s { fill: var(--md-default-fg-color--light, #555); font-size: 12px; }
    .dk-l { stroke: var(--md-default-fg-color--light, #777); stroke-width: 1.4; fill: none; }
  </style>
  <rect class="dk-jail" x="10" y="10" width="170" height="468" rx="10"/>
  <text class="dk-t" x="26" y="40">App jail</text>
  <text class="dk-s" x="26" y="60">the app, and inside it</text>
  <text class="dk-s" x="26" y="76">a private Xwayland</text>
  <text class="dk-s" x="26" y="92">for X11-only apps</text>
  <rect class="dk-help" x="230" y="22" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="41">Wayland proxy (own jail)</text>
  <text class="dk-s" x="242" y="58">no privileged interfaces (1)</text>
  <rect class="dk-host" x="500" y="22" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="49">compositor (Wayland)</text>
  <rect class="dk-help" x="230" y="80" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="99">D-Bus proxy (own jail)</text>
  <text class="dk-s" x="242" y="116">only the granted names</text>
  <rect class="dk-host" x="500" y="80" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="107">session bus</text>
  <rect class="dk-help" x="230" y="138" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="157">portal identity</text>
  <text class="dk-s" x="242" y="174">app.appjail.NAME, safe set</text>
  <rect class="dk-host" x="500" y="138" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="165">desktop portals</text>
  <rect class="dk-help" x="230" y="196" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="215">private audio graph</text>
  <text class="dk-s" x="242" y="232">a speaker; a mic only with mic (2)</text>
  <rect class="dk-host" x="500" y="196" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="223">your audio server</text>
  <rect class="dk-help" x="230" y="254" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="273">pasta</text>
  <text class="dk-s" x="242" y="290">outbound only, not your host (3)</text>
  <rect class="dk-host" x="500" y="254" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="281">the internet</text>
  <rect class="dk-help" x="230" y="312" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="331">device binds</text>
  <text class="dk-s" x="242" y="348">GPU nodes, capture nodes</text>
  <rect class="dk-host" x="500" y="312" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="339">GPU, camera</text>
  <rect class="dk-help" x="230" y="370" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="389">menu entry by appjail</text>
  <text class="dk-s" x="242" y="406">a file per open; links via a relay</text>
  <rect class="dk-host" x="500" y="370" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="397">application menu</text>
  <path class="dk-l" d="M180 44 H230 M450 44 H500"/>
  <path class="dk-l" d="M180 102 H230 M450 102 H500"/>
  <path class="dk-l" d="M180 160 H230 M450 160 H500"/>
  <path class="dk-l" d="M180 218 H230 M450 218 H500"/>
  <path class="dk-l" d="M180 276 H230 M450 276 H500"/>
  <path class="dk-l" d="M180 334 H230 M450 334 H500"/>
  <path class="dk-l" d="M180 392 H230 M450 392 H500"/>
  <rect class="dk-help" x="230" y="428" width="220" height="44" rx="6"/>
  <text class="dk-t" x="242" y="447">accessibility proxy</text>
  <text class="dk-s" x="242" y="464">its window and events, its keys (4)</text>
  <rect class="dk-host" x="500" y="428" width="210" height="44" rx="6"/>
  <text class="dk-t" x="512" y="455">accessibility bus</text>
  <path class="dk-l" d="M180 450 H230 M450 450 H500"/>
</svg>
<figcaption>Only the window channel exists by default. Every other channel exists only when the manifest grants it, and
passes through the narrowing shown in the middle, unless you choose a wider grant: (1) <code>full_wayland</code> shows
the privileged interfaces; (2) with <code>audio</code>, <code>audio_mode = pulse</code> gives your audio server's own socket (never
that of PulseAudio or of a server that cannot be identified), microphone
included (an app with <code>mic</code> also gets it, if there is one, with a warning when the private graph cannot run); (3)
<code>network_host</code> gives your network, without <code>pasta</code>. (4) With
<code>accessibility</code> an app can also tell that an assistive tool is listening, and send it false key
events.</figcaption>
</figure>

## The pages

1. **[Wayland](wayland.md)**: the display protocol, its privileged interfaces, and the proxy that hides them from the
   app ([its limits and exceptions](wayland.md#limits)).
2. **[X11 and the private Xwayland](xwayland.md)**: why the host's X server is never shared, and how X11-only apps get a
   server of their own.
3. **[D-Bus and the filtering proxy](dbus.md)**: the session bus, why names alone are not enough, confined services,
   and the accessibility bus.
4. **[Portals](portals.md)**: dialogs the app does not control, and how the portals recognize a jailed app.
5. **[Audio](audio.md)**: why the host's sound sockets cannot be shared, and the private graph each app gets instead.
6. **[GPU and camera](devices.md)**: which device nodes are bound, and why only those.
7. **[Network](network.md)**: the private network namespace, the host network, and the LAN.
8. **[Menu entries and opening files](menu-entries.md)**: integrating with the desktop's menu without letting the
   AppImage decide what runs, and links that reach a running app.

How-to pages: [D-Bus and portals](../../guide/dbus.md), [Appearance](../../guide/appearance.md). The decisions behind
this part are in [Decisions: desktop access](../../decisions/desktop/index.md).

## A pattern across the channels

Three ideas recur on every page:

- **What decides is what the channel lets a client do**, measured where possible, not what a name or a protocol
  promises. The Wayland proxy filters the registry the socket lists; the D-Bus check reads who owns a name; the audio
  graph is inspected after it starts.
- **Where the host cannot restrict a client, appjail gives the app a private copy** of the service instead of a share
  of the host's: a private Xwayland, a private audio graph, a private network namespace.
- **The host's services trust their clients by identity**, and an app in a jail has none they recognize. PipeWire and
  xdg-desktop-portal restrict only clients they know to be sandboxed (Flatpak, Snap). That fact shapes the audio, camera
  and portal designs.
