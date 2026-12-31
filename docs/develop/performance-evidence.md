# Performance: the evidence

Working notes, not a specification. Written in December 2026 from measurements in the Debian 13 guest with
`tests/bench/bench.py`, run by hand (pytest does not collect it). The question: which parts of appjail's own work cost
time a user notices, and what would a filtering Wayland proxy written in Python cost
([since built](../decisions/desktop/wayland-proxy.md))?

## Method

**Machine.** The Debian 13 guest (4 vCPUs, 4 GB, Linux 6.12, Python 3.13.5) on a machine whose CPU has
AVX2 but no SHA extensions, so SHA-256 runs in software: about 450 MB/s on one core (`hashlib` on 256 MB in memory;
SHA-512 and BLAKE2b about 630 MB/s). A CPU with SHA extensions (Intel since Ice Lake, AMD since Zen) hashes SHA-256
several times faster. Every figure below scales with that.

**Apps.** The approved test apps already installed in the guest: Lagrange 2.0.3 (image 11 MB, extracted tree 22 MB),
Obsidian 1.15.1 (132 MB, 340 MB) and Joplin 3.7.24 (198 MB, 622 MB).

**Sections** of the script, each with median and 95th percentile over 3 to 5 repetitions:

The competing cases of a section run in a random order, which the script prints (since 2026-12-26; the figures below
were taken in a fixed one, the plain case first).

| Section | What it times |
|---|---|
| `prepare` | the two checks `run` makes before every launch (`runner._prepare`): the SHA-256 of the stored AppImage (`store.sha256_file`) and the digest of the extracted tree (`appimage.tree_digest`), compared with `sha256sum` and with reading the files only; warm page cache, and cold (`--cold`, the cache dropped before each repetition) |
| `launch` | `runner.launch` up to the point where it would start the jail (its `runner` hook), each phase timed, under a headless weston |
| `termfilter` | the pump that cleans an app's terminal output (`termfilter.Terminal._pump`) on 100 MB through a pipe, against a plain Python copy and, with `--native-term`, the C++ prototype (`native/termfilter/`) |
| `catalog` | `catalog.parse` and `index.search` on a synthetic catalog of 8000 apps, 1.57 MB, the size of appjail-db's |
| `metadata` | the walk that reads only the metadata of each entry (`appimage.tree_metadata_digest`; a prototype walk before it was built), against `tree_digest`, on the apps and on a synthetic tree of many small files |
| `window` | `run` until the app's first frame: `full`, with the record of the last full check removed so that the start hashes, and `metadata`, the check by metadata (before it was built: today's checks, and `skip`, their result taken as given) |
| `wlproxy` | a pass-through Wayland proxy in pure Python, in its own process: it frames every message (reads its header) and forwards it with its file descriptors, without filtering. Clients: a `wl_display.sync` loop, `weston-simple-egl` with and without `-b` (no vsync), `weston-simple-shm`, under headless weston with the GL renderer (llvmpipe) |
| `wlfilter` | the same clients through the filtering proxy, `wlproxy.py` and, with `--native`, the C++ one |
| `synth` | both filtering proxies, straight and between a synthetic compositor and synthetic clients (`tests/wlsynth.py`): start, round trips, small, bulk and descriptor messages, 16 clients, and the proxy's CPU (`/proc/PID/schedstat`) and memory (`VmHWM`) |

```sh
tests/vm/sync.sh
tests/vm/ssh.sh 'cd ~/appjail && APPJAIL_BENCH=1 PYTHONPATH=src python3 tests/bench/bench.py all'
```

## Results

### The checks before every run

Warm page cache:

| App | `store.sha256_file` (image) | `tree_digest` (tree) | `sha256sum` / `find \| xargs sha256sum` | Reading the tree only | Tree on 4 hashing threads (candidate) |
|---|---|---|---|---|---|
| Lagrange | 0.03 s | 0.06 s | 0.03 s / 0.06 s | 0.008 s | 0.02 s |
| Obsidian | 0.34 s | 0.84 s | 0.31 s / 0.84 s | 0.045 s | 0.58 s |
| Joplin | 0.46 s | 1.63 s | 0.60 s / 1.64 s | 0.08 s | 0.89 s |

Cold page cache: Obsidian 0.36 s + 0.91 s and Joplin 0.52 s + 1.72 s. Reading Joplin's tree from disk alone takes
0.28 s.

- Both checks are CPU bound. They run at about 380 to 430 MB/s, the speed of SHA-256 on this CPU, and the files are
  read twenty times faster than they are hashed.
- Python adds nothing measurable: `hashlib` is OpenSSL's C code, and `sha256sum` takes the same time. **Native code
  would not make this faster.**
- The time grows with the size installed: about 2.6 ms per MB of image plus tree.

### A check by metadata instead

`metadata` times a candidate check that reads no file contents. It records the path, inode, size, mtime, ctime, mode
and link count of every entry and compares them with `tree_digest`. `synthetic` is a tree of 20,000 small files
(154 MB), like an app with a large Python or Qt tree.

| Tree | Metadata walk, warm | `tree_digest`, warm | Metadata walk, cold | `tree_digest`, cold |
|---|---|---|---|---|
| Obsidian (99 files, 340 MB) | 1.1 ms | 832 ms | 4.7 ms | 955 ms |
| Joplin (189 files, 622 MB) | 1.3 ms | 1547 ms | 7.5 ms | 1657 ms |
| synthetic (20,000 files, 154 MB) | 69 ms | 867 ms | 186 ms | 1806 ms |

The walk costs per entry, not per byte. It is 10 to 1000 times cheaper than hashing, and the most for large apps with
few files.

### Until the first frame

`window` starts `run` as a user would and stops the clock at the app's first frame. In these figures that is the first
`wl_surface.attach` of a buffer, seen by a tracking proxy between the app and a headless weston. The proxy follows the
registry, the `wl_compositor` bound from it and the surfaces it creates, the same tracking a filter needs. In `skip`
the two hashes are replaced by their recorded values, which stands for a check by metadata (about 1 ms).
The script now waits for the `wl_surface.commit` that submits the buffer, a moment later.

| Obsidian | Today | `skip` | Saved |
|---|---|---|---|
| warm page cache | 1.60 s | 0.52 s | 1.08 s (67 %) |
| cold page cache | 2.09 s | 0.85 s | 1.24 s (59 %) |

For Obsidian, the checks are two thirds of the time until its window is drawn. Joplin drew a first frame in only two of
sixteen runs within 90 s, killed and restarted in a loop, and is left out. Lagrange drew no frame under headless weston.

### After the check by metadata was built

Measured on 4 December 2026, after [the check by metadata](../decisions/isolation/tree-check.md) was built, on another
machine: the Debian 13 guest (4 vCPUs, Linux 6.12, Python 3.13.5) on a CPU with SHA extensions,
so the full hashes are about four times faster than on the machine above. Same apps and versions, installed again, with
`full_wayland` granted so that they run under headless weston's own socket; warm page cache, 5 repetitions.

| Tree | `tree_metadata_digest` | `tree_digest` |
|---|---|---|
| Lagrange (26 files, 22 MB) | 0.20 ms | 18 ms |
| Obsidian (99 files, 340 MB) | 0.41 ms | 192 ms |
| Joplin (189 files, 622 MB) | 0.82 ms | 359 ms |
| synthetic (20,000 files, 154 MB) | 53 ms | 230 ms |

| Until the first frame | `full` | `metadata` | Saved |
|---|---|---|---|
| Obsidian | 0.678 s | 0.374 s | 0.30 s (45 %) |

Joplin and Lagrange drew a first frame in one run of ten each, as before, and are left out. Until the jail would start
(`launch`), `prepare` now takes 1.1 to 1.7 ms for the three apps, and appjail's own time before an app starts is 10 to
17 ms. Even with SHA extensions, the full check was almost half of the time until Obsidian's window was drawn.

### A launch until the jail starts

| App | Until the jail would start | of which the checks | Wayland restricted socket | Registry read | seccomp filter |
|---|---|---|---|---|---|
| Lagrange | 119 ms | 101 ms | 0.36 ms | 0.17 ms | 0.12 ms |
| Obsidian | 1242 ms | 1225 ms | 0.31 ms | 0.15 ms | 0.09 ms |
| Joplin | 2203 ms | 2186 ms | 0.35 ms | 0.17 ms | 0.10 ms |

The checks take 85 % (Lagrange) to 99 % (Joplin) of appjail's own time before an app starts. Everything else takes
under 1 ms. None of the three apps had `audio` or `portals`, so the private audio graph and the D-Bus proxy were not
started. The programs started after this point (bwrap, `pasta`, `xdg-dbus-proxy`, the audio daemons) were not timed.

### Terminal output

| Output | Python copy | `termfilter` (Python) | C++ prototype |
|---|---|---|---|
| plain lines | 2722 MB/s | 18 MB/s | 223 MB/s |
| dense color sequences | 2883 MB/s | 17 to 18 MB/s | 214 MB/s |

The C++ column needs the prototype built in the guest first:

```sh
tests/vm/ssh.sh 'cd ~/appjail && make -C native/termfilter && \
  APPJAIL_BENCH=1 PYTHONPATH=src python3 tests/bench/bench.py termfilter --native-term native/termfilter/termfilter'
```

100 MB through a pipe to `/dev/null` on the idle guest; the Python and C++ figures are the middle of three runs and
differ by under 3 % between runs. The Python figures are higher than the 13.5 and 11.2 MB/s of an earlier run of the
same code on a busier machine.

The cost is per line. A profile shows three regular-expression calls (`has_escape`, then the two of `clean_output`)
and a `flush` for every line. An app writing faster than 18 MB/s to your terminal would wait on the pipe. That is far
more than anyone reads on a terminal, but a terminal app that dumps a large log would slow down. Cleaning a whole read
at once could be faster, but it is not the same rule: an unterminated OSC would swallow the following lines.

The C++ prototype (`native/termfilter/`, not shipped) applies the same rule, and is about twelve times faster. It
writes once for each read instead of once for each line, and it keeps printable ASCII lines as they are without
looking for sequences. It is equal to the Python pump byte for byte on built and fuzzed streams, read in pieces of one
byte and upward (`tests/test_termfilter_native.py`). A pump a person cannot outrun does not call for it, so it stays
unshipped.

### The catalog

| 8000 apps, 1.57 MB | Median |
|---|---|
| `json.loads` alone | 6 ms |
| `catalog.parse` (types, names, sources, `textsafe.clean` on every string) | 90 ms |
| `index.search` (reads and parses every catalog, then ranks) | 95 ms |

### A Wayland proxy in Python

| Client | Direct | Through the proxy | Proxy CPU (one core) |
|---|---|---|---|
| `wl_display.sync` round trip, 5000 times | 0.02 ms | 0.04 ms | |
| `weston-simple-egl -b` (no vsync, as fast as it can) | 6200–6800 fps | 4700–4900 fps (72–76 %) | 32–33 % at 36,000–39,000 messages/s |
| `weston-simple-egl` (vsync) | | | 2.3–2.8 % at 330 messages/s |
| `weston-simple-shm` (vsync) | | | 2.0–2.1 % at 280 messages/s |

Three runs agree within a few percent.

- A client drawing at the display's rate costs the proxy 2 to 3 % of one core and adds 0.02 ms to a round trip.
- Unthrottled, the proxy is the bottleneck at about 37,000 messages a second. That is about a hundred times what a
  client at 60 Hz sends, or thirty times a 1000 Hz mouse.
- This is a pass-through. A filter also has to look up each message's object to find its interface and decode the
  registry and a few requests. That adds work per message on top of these figures, so the figures are a lower bound.
- Repeated later on an idle guest, the same benchmark gave 99–101 % of the direct frame rate at 52,000 messages a
  second and 22 % of a core. The loss above was that of a busy machine ([measured
  below](#the-filtering-proxy-python-and-c)).

### The filtering proxy: Python and C++

The filter itself, both implementations ([`wlproxy.py`](../decisions/desktop/wayland-proxy.md) and the C++ prototype in
`native/wlfilter/`), measured with the `synth` section: a synthetic compositor and synthetic clients
(`tests/wlsynth.py`) so that the peers cost almost nothing and the workload is exact. "Direct" is the same workload on
the socket with no proxy. Three full runs on the idle Debian 13 guest; a figure is the middle one, with the range of
the three where they differ by more than a few percent.

| | direct | Python | C++ |
|---|---:|---:|---:|
| **Time** | | | |
| start, to ready (ms) | – | 14.0 | 0.9–1.0 |
| start in the jail, to ready (ms) | – | 28.0 | 14.4–15.1 |
| connect and registry round trip, median (ms) | 0.05 | 0.12–0.14 | 0.07 |
| `sync` round trip, median (µs) | 30 | 46–47 | 36–38 |
| `sync` round trip, p99 (µs) | 97–130 | 81–104 | 73–112 |
| bulk requests, 4 KiB (MiB/s) | 3330–3760 | 890–1160 | 3330–3840 |
| bulk events, 4 KiB (MiB/s) | 1500–1660 | 590–760 | 1390–1540 |
| messages with an fd (thousand/s) | 101–105 | 42 | 110–113 |
| small requests, 16 B (thousand/s) | 2860–2960 | 2850–2970 | 2850–2930 |
| 16 clients at once, 16 B (thousand/s) | 2870–2970 | 2850–2950 | 2870–2970 |
| **Load of the proxy** | | | |
| CPU per small request (µs) | – | 0.16 | 0.01 |
| CPU per GiB of bulk requests (s) | – | 0.87–1.14 | 0.21–0.26 |
| CPU per GiB of bulk events (s) | – | 0.91–1.17 | 0.24–0.27 |
| CPU per message with an fd (µs) | – | 23 | 5.3–5.5 |
| CPU during small requests (% of one core) | – | 46–48 | 3 |
| CPU during 16 clients (% of one core) | – | 47–49 | 3–4 |
| CPU during `sync` round trips (% of one core) | – | 57–58 | 34–35 |
| CPU during bulk events (% of one core) | – | 66–68 | 36 |
| memory idle, RSS (MiB) | – | 11.7–11.8 | 3.2 |
| memory peak, RSS (MiB), 16 clients flooding | – | 34–35 | 49 |

What it says:

- **Latency:** the proxy adds about 16 µs to a `sync` round trip in Python and about 6–8 µs in C++, to the 30 µs of
  the synthetic server. On real compositors, below, it adds **13 µs in C++ and 24 µs in Python** to 19–27 µs.
- **The 16-byte rows do not separate the proxies.** Their rate is that of the Python server on the other side, not
  the proxy's (direct gives the same figure). What they do show is the load: **0.16 µs of CPU a request in Python and
  0.01 µs in C++**, so Python would take a whole core at about 6 million small messages a second and C++ would not.
  An app sends a few hundred a second.
- **Volume:** the CPU to copy a gibibyte through the proxy is 0.21–0.27 s in C++ and 0.87–1.17 s in Python, four
  times as much. C++ moves bulk requests and events about as fast as the socket does with no proxy; Python moves 0.25
  to 0.35 of the direct rate of bulk requests and 0.4 to 0.5 of bulk events. The Python figures come in two modes
  (about 0.9 and about 1.1 s a gibibyte) from one run to the next of the same code.
- **Descriptors:** a message with a file descriptor costs 23 µs of CPU in Python and 5 µs in C++; C++ carries 110
  thousand of them a second (direct: 103 thousand) and Python 42 thousand. At the 60 or so buffers a second of a
  window, neither matters.
- **Start:** 0.9 ms against 14 ms to be ready, 15 ms against 28 ms when started in the jail by `run`; the 14 ms that
  remain in C++ are the jail's, not the proxy's. Each `run` pays this once.
- **Memory:** 3 MiB against 12 idle. The peak follows what the compositor has not yet taken: each flooding client
  leaves up to 4 MiB queued (the backpressure limit) while the compositor is slow, and the C++ proxy, which reads
  faster than the Python server drains, holds about 3 MiB per flooding client against about 2 MiB for the Python
  proxy (49 and 34 MiB at 16 clients; 95 and 58 MiB at 32). A single client never took more than 8 MiB in C++
  and 16 MiB in Python. When the last connection ends, the C++ proxy hands the memory back (3.3 MiB after the 32
  clients), Python's interpreter keeps 12 to 23 MiB.

**What the first measurement got wrong.** The first runs of this table, taken with the synthetic server as it was,
showed the C++ proxy carrying fewer descriptor messages than Python (30 against 46 thousand a second) and a direct
`sync` that moved between 17 and 30 µs. Both came from the server: it walked every connection it had ever accepted,
closed ones included, on each wake-up, so its cost per message grew with the number of connections the earlier
workloads and proxies had opened, and whichever column ran later looked slower. The benchmark's server now forgets
connections that close (a test keeps it so); the three runs above agree.

On real compositors (Debian 13, Ubuntu 26.04 and Fedora 45, 10 to 12 of them each,
[results](../compositor-assessment/ASSESSMENT.md#results-the-filtering-proxy-on-these-compositors)): a
`sync` round trip takes 19–27 µs straight, 42–55 µs through the Python proxy and 32–42 µs through the C++ one.
A whole session of the synthetic clients (1050 round trips, 160 frames, 24 connections) took 0.05–0.16 s of the
proxy's CPU in Python and 0.02–0.08 s in C++.

Against headless weston with its demo clients (`bench.py wlfilter`, both implementations, the filter doing its work):

| | Python | C++ |
|---|---:|---:|
| `sync` round trip, median (ms) | 0.04 | 0.03 |
| `weston-simple-egl -b` (no vsync), frame rate against direct | 6655 of 6631 fps (100 %) | 6690 of 6672 fps (100 %) |
| proxy CPU for it (% of one core) | 32 | 12 |
| `weston-simple-egl` (vsync), proxy CPU | 2.3 | 0.9 |
| `weston-simple-shm` (vsync), proxy CPU | 1.8 | 0.5 |

The frame rate does not fall: the pass-through, the filter and the C++ filter all keep 99–100 % of the direct rate,
and the original `wlproxy` benchmark, unchanged, now gives the same (three runs, 99–101 %, 52,000 messages/s at 22 %
of a core). The section above measured 72–76 % at 36–39,000 messages/s and 32–33 % of a core, that is twice the
CPU per message. What differs is the machine's state, not the proxy. With the guest's four vCPUs all kept busy by other
processes the same benchmark gives 83 % (with one or two busy, 98–103 %), so the loss appears when the proxy, weston's
renderer and the client compete for the CPUs. I cannot prove that the earlier run was contended, only that this
reproduces a loss of that kind and size; read the sixth as the cost on a busy machine.

## Conclusions

- **The one critical path was the checks before every run.** They took most of the time before an app starts: about
  1.2 s for Obsidian and 2.2 s for Joplin on this CPU, growing with the app's size, and two thirds of the time until
  Obsidian's window is drawn. They are already C. The gains were in hashing less, not in hashing faster in another
  language, and each option is a change to a security check that needs its own decision:
    - record each file's inode, size and change time (ctime, which a user cannot set) when the tree is extracted, and
      compare those, hashing in full only when one differs or from time to time: **built**
      ([decision](../decisions/isolation/tree-check.md)), a start now takes 1 to 2 ms for the checks
      ([measured](#after-the-check-by-metadata-was-built));
    - fs-verity, where the filesystem has it enabled;
    - hash on several threads (`hashlib` releases the GIL): measured 1.5 to 1.9 times faster on 4 cores, with a new
      digest format.
- **Not critical:** the terminal filter (18 MB/s in Python, 220 MB/s in the C++ prototype that is kept unshipped), the
  catalog (95 ms a search) and every other step of a launch (under 1 ms each).
- **A filtering Wayland proxy in Python is affordable** for ordinary apps: a few percent of a core and a few
  hundredths of a millisecond a round trip. It costs about a sixth of the frame rate of a client that draws
  unthrottled (a benchmark, a game with vsync off) on a machine whose CPUs are all busy, and none on an idle one
  ([measured](#the-filtering-proxy-python-and-c)). This sets the performance side of the language choice
  ([the decision](../decisions/desktop/wayland-proxy.md)).
- **The filter built, in both languages** ([measured](#the-filtering-proxy-python-and-c)): the C++ one takes a quarter
  of the CPU per gibibyte, a quarter per descriptor message and a sixteenth per small message, moves data as fast as
  no proxy at all where Python moves a third to a half of that, starts in 1 ms instead of 14 ms, idles in 3 MiB
  instead of 12, and adds 13 µs a round trip against 24 µs. Neither is a limit for an app at the rate of a display,
  so appjail ships the Python one; the C++ prototype stays for an app shown to lose frames.

## Not measured

- Ubuntu 26.04 and Fedora 45, and a real disk instead of the guest's virtio disk. A CPU with SHA extensions was
  measured only after the check by metadata was built.
- The start of the external programs (bwrap, `pasta`, `xdg-dbus-proxy`, the private audio graph) on their own; the
  time until the first frame includes them, for Obsidian only.
- A real app through the proxy for frame rate (only weston's demo clients and synthetic clients), and input at a high
  rate. The real compositors were measured for latency and CPU only, headless, with no GPU.
- `appjail-gui`, whose start was measured when its images were made ahead of time.
