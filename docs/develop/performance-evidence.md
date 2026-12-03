# Performance: the evidence

Working notes, not a specification. Written in December 2026 from measurements in the Debian 13 guest with
`tests/bench/bench.py`, run by hand (pytest does not collect it). The question: which parts of appjail's own work cost
time a user notices, and what would a filtering Wayland proxy written in Python cost
([deferred](../decisions/deferred.md))?

## Method

**Machine.** The Debian 13 guest (4 vCPUs, 4 GB, Linux 6.12, Python 3.13.5) on a machine whose CPU has
AVX2 but no SHA extensions, so SHA-256 runs in software: about 450 MB/s on one core (`hashlib` on 256 MB in memory;
SHA-512 and BLAKE2b about 630 MB/s). A CPU with SHA extensions (Intel since Ice Lake, AMD since Zen) hashes SHA-256
several times faster. Every figure below scales with that.

**Apps.** The approved test apps already installed in the guest: Lagrange 2.0.3 (image 11 MB, extracted tree 22 MB),
Obsidian 1.15.1 (132 MB, 340 MB) and Joplin 3.7.24 (198 MB, 622 MB).

**Sections** of the script, each with median and 95th percentile over 3 to 5 repetitions:

| Section | What it times |
|---|---|
| `prepare` | the two checks `run` makes before every launch (`runner._prepare`): the SHA-256 of the stored AppImage (`store.sha256_file`) and the digest of the extracted tree (`appimage.tree_digest`), compared with `sha256sum` and with reading the files only; warm page cache, and cold (`--cold`, the cache dropped before each repetition) |
| `launch` | `runner.launch` up to the point where it would start the jail (its `runner` hook), each phase timed, under a headless weston |
| `termfilter` | the pump that cleans an app's terminal output (`termfilter.Terminal._pump`) on 50 MB through a pipe, against a plain Python copy |
| `catalog` | `catalog.parse` and `index.search` on a synthetic catalog of 8000 apps, 1.57 MB, the size of appjail-db's |
| `wlproxy` | a pass-through Wayland proxy in pure Python, in its own process: it frames every message (reads its header) and forwards it with its file descriptors, without filtering. Clients: a `wl_display.sync` loop, `weston-simple-egl` with and without `-b` (no vsync), `weston-simple-shm`, under headless weston with the GL renderer (llvmpipe) |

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

| Output | Python copy | `termfilter` |
|---|---|---|
| plain lines | 2776 MB/s | 13.5 MB/s |
| dense colour sequences | 2861 MB/s | 11.2 MB/s |

The cost is per line. A profile shows three regular-expression calls (`has_escape`, then the two of `clean_output`)
and a `flush` for every line. An app writing faster than 11 MB/s to your terminal would wait on the pipe. That is far
more than anyone reads on a terminal, but a terminal app that dumps a large log would slow down. Cleaning a whole read
at once could be faster, but it is not the same rule: an unterminated OSC would swallow the following lines.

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

## Conclusions

- **The one critical path is the checks before every run.** They take most of the time before an app starts: about
  1.2 s for Obsidian and 2.2 s for Joplin on this CPU, growing with the app's size. They are already C. The gains are
  in hashing less, not in hashing faster in another language, and each option is a change to a security check that
  needs its own decision:
    - record each file's inode, size and change time (ctime, which a user cannot set) when the tree is extracted, and
      compare those, hashing in full only when one differs or from time to time;
    - fs-verity, where the filesystem has it enabled;
    - hash on several threads (`hashlib` releases the GIL): measured 1.5 to 1.9 times faster on 4 cores, with a new
      digest format.
- **Not critical:** the terminal filter (11 MB/s; a filter per read is possible but not the same rule), the catalog
  (95 ms a search) and every other step of a launch (under 1 ms each).
- **A filtering Wayland proxy in Python is affordable** for ordinary apps: a few percent of a core and a few
  hundredths of a millisecond a round trip. It would cost about a quarter of the frame rate of a client that draws
  unthrottled (a benchmark, a game with vsync off). This sets the performance side of the language choice
  ([the proxy design](wayland-proxy-design.md)).

## Not measured

- Ubuntu 26.04 and Fedora 45, a CPU with SHA extensions, and a real disk instead of the guest's virtio disk.
- The start of the external programs (bwrap, `pasta`, `xdg-dbus-proxy`, the private audio graph) and the time until a
  window shows.
- A real app through the proxy (only weston's demo clients), and input at a high rate.
- `appjail-gui`, whose start was measured when its images were made ahead of time.
