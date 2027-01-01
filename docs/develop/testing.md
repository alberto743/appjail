# Testing in the guests

appjail runs untrusted software, so its own tests do too: they download real AppImages, start real jails and talk to
real compositors and audio servers. None of that runs on the developer's machine. Everything that executes software runs
in a disposable qemu-kvm guest built from tracked files; the host only edits files, runs `git`, runs qemu and, for the
documentation and the static checks only, runs podman ([the tooling container](#the-tooling-container)).

## The guests

| `GUEST=` | System | Purpose | ssh port |
|---|---|---|---|
| `debian` (default) | Debian 13 | the reference | 2222 |
| `ubuntu` | Ubuntu 26.04 | the CI runner's system, to reproduce runner-only failures | 2223 |
| `fedora` | Fedora 45, SELinux enforcing | the system with a different layout (`/usr/lib64`, `/etc/pki`), another mandatory access control and newer PipeWire | 2227 |
| `debian-pulse` | Debian 13 with PulseAudio as the sound server | `tests/test_pulseaudio.py` | 2224 |
| `debian-compositors`, `ubuntu-compositors`, `fedora-compositors` | the base guest plus the compositors of `tests/vm/packages-compositors.txt` | `tests/compositors/` | 2225, 2226, 2228 |

The variants reuse their base's image. Each guest has its own directory `vm/<guest>/run` (overlay disk, ssh key, known
hosts, console log), which is ignored by git and can be deleted and rebuilt. The packages a guest needs are listed in
`tests/vm/packages.txt`, one commented line each; change requirements there, never by hand in a guest. The Fedora guests
install the same packages under their Fedora names, listed in `tests/vm/packages-fedora.map`.

Host requirements (Debian 13): `qemu-system-x86`, `qemu-utils`, `cloud-image-utils` (`cloud-localds`), `curl`, and
access to `/dev/kvm`. The tooling container below also needs rootless podman.

The images are the distributions' cloud images: Debian 13 genericcloud (about 340 MB, verified against `SHA512SUMS`),
Ubuntu 26.04 `resolute-server-cloudimg-amd64.img` (about 860 MB, verified against `SHA256SUMS`) and Fedora 45 Cloud Base
(about 580 MB, verified against its `CHECKSUM` file; the build is pinned in `guest.sh`). Provisioning replaces the cloud
kernel of Debian and Ubuntu with the regular one (`linux-image-amd64`, `linux-image-virtual`) so that `/dev/dri` exists
(Fedora's kernel has it), and adds `tester` to the `video` and `render` groups; the guest has passwordless sudo inside
it only. The camera tests load the kernel's `vivid` virtual camera with `sudo modprobe` inside the guest and skip where
they cannot. `tests/vm/guest.sh` holds the differences between the guests.

Debian and Ubuntu are fetched through names that do not change (`trixie/latest`, `resolute/current`). Fedora publishes
none: the image and its `CHECKSUM` file are named after the build (`45-1.4` in `guest.sh`), so that pin is bumped by
hand. Do it when `create.sh` fails to download a new guest (the mirror drops old builds), or when you want a newer
build: read the current build number in the release's `Cloud/x86_64/images/` directory, change the image and checksum
names in `guest.sh`, and rebuild with `create.sh --force`. A new Fedora release, as opposed to a new build, is reported
by the monthly `check-platforms.yml` ([CI and release](ci-release.md)).

## The scripts (`tests/vm/`, all honor `GUEST`)

1. `create.sh` downloads the cloud image into `dl/part/` and moves it to its name once it matches the distribution's
   checksums (after a failed download or check, run it again: nothing unverified is used; when a guest and its variants
   are created together, one downloads and the others wait), creates the overlay disk, the ssh key and the cloud-init
   seed. `--force` rebuilds the overlay and the seed.
2. `start.sh` boots the guest (ssh on 127.0.0.1 at its port, user `tester`); wait with
   `tests/vm/ssh.sh 'sudo cloud-init status --wait'`.
3. `provision.sh` brings it to the expected state: packages, the pinned ruff, a regular kernel for `/dev/dri`, group
   memberships and, on Ubuntu, unprivileged user namespaces allowed (as on the CI runner); it reboots the guest when the
   kernel or the groups changed. It is idempotent; rerun it after editing `packages.txt`. It ends by writing
   `~/.appjail-provisioned` in the guest: a hash of the guest's name and of the files provisioning reads (the package
   lists, `packages.sh`, `provision.sh`, `install-ruff.sh` and the pinned ruff).
4. `sync.sh` copies the project to `~/appjail` in the guest; `ssh.sh CMD` runs a command there; `test.sh` syncs and runs
   the suite; `test-guests.sh` makes guests ready and runs it on them with a progress line each; `docs.sh` builds this
   site; `down.sh` stops the guest.

To resume work: `test-guests.sh` does it all. By hand: `start.sh`, wait for ssh, `provision.sh` if one of the files
it reads changed, then `test.sh`.

## The tooling container

`tests/container/run.sh` is a quick loop for what needs no kernel feature and starts no jail: building the site and the
static checks. It is a rootless podman container (`debian:13-slim`, the hashed requirements of
`.github/requirements-docs.txt` and the ruff of `.github/requirements-ruff.txt`) that runs no appjail code. It never
replaces the guests: the suite on Debian is still the gate before a commit, and on all three before a push. The
repository is mounted read-only (`serve` reads the live sources through that mount and can write only `site/`
and `.cache/`, both ignored by git), and every command but `image` and `serve` runs without a network. `serve` listens
on the loopback only, on a port above the range Linux gives to outgoing connections
(`/proc/sys/net/ipv4/ip_local_port_range`, 32768-60999 by default; the default is in `run.sh`, `PORT` changes it).
Moving to a new Debian stable is a manual change of the `FROM` line.

```sh
tests/container/run.sh image    # build the image (the only step with network access)
tests/container/run.sh build    # strict site build, offline, into ./site
tests/container/run.sh serve    # live reload on the loopback (the URL is printed; PORT=... to change the port)
tests/container/run.sh check    # ruff, reuse lint, and the tests that need no jail (lint, reuse, docs, CI scripts)
```

## Guard rails for a coding agent

`.claude/settings.json` holds the host rule above for Claude Code, in every permission mode:

- `permissions.blockReadsOutsideWorkingDirectories` refuses file reads outside the repository. Claude asks for another
  directory with `/add-dir`; the agent's own directories (its memory, its plans, its temporary files) belong in the
  untracked `.claude/settings.local.json` under `permissions.additionalDirectories`, since their paths name the user.
- A `PreToolUse` hook on `Bash`, `.claude/hooks/host_exec_guard.py`, decides each command in one of three ways. The
  idea: what git shows and can bring back passes, what loses work or is public asks, what runs code on the host is
  denied.
    - **allowed** (it prints nothing): `git`, except as below; the tracked and unmodified `tests/vm/*.sh` and
      `tests/container/run.sh` (with `GUEST=` or `PARALLEL=` before them); read-only `gh` commands (plus `gh pr close N`
      and `gh pr reopen N`, which restart a pull request's CI); read-only text tools (without the options of `sort`,
      `uniq`, `tree`, `rg`, `file`, `date` and `find` that write a file or run a program); `awk` programs that only read
      and print, on the command line, in a file or in a heredoc of the same command; `sleep`, `timeout` and `time`;
      and the shell's own structure: `&&`, `||`, pipes, `if`, `for`, `while`, `case`, groups. `export` and `unset` take
      only `GUEST`, `PARALLEL` and the two token variables (`GITHUB_TOKEN=` and `GH_TOKEN=` emptied, so that the
      keyring login of `gh` answers).
      Writing (`>`, `cp`, `mkdir`, `touch`, `tee`, `sed -i`, `tar` to create) passes in the repository, as with the Edit
      tool, and in the agent's temporary directory (`/tmp/claude-UID/`), where `rm` and `mv` pass too inside a
      session's own directory. A target is known when it is a literal or a variable set by a plain assignment that runs
      once, in order. A `cd` is believed when the directory is there and inside the repository or the temporary
      directory, otherwise only for the commands joined to it by `&&`.
    - **ask** (the permission prompt, with the reason): what loses work or changes what others see, and what the hook
      cannot tell. The first: `git push` with force, deletion, a `+` or `:` refspec or a version tag (which publishes a
      release), `git clean`, `reset --hard`, `restore`, `checkout` of a file, `stash drop`, `branch -D`, `apply` to the
      work tree, `remote set-url` and similar; `gh` commands that change something on GitHub; removing or moving a file
      of the repository; any write under `vm/`, which git does not track; `tar x`. The second: a repository script that
      is not tracked or differs from `HEAD` (the reason gives its checksum and the `git diff HEAD -- FILE`); a target or
      an argument of `git`, `tar` and similar that Bash has yet to expand; an `awk` program that could run or write
      something. Approve an ask only for what you have read.
    - **denied**, in every permission mode, with the reason: interpreters, shells, absolute paths, `env`, `xargs` and
      other wrappers; an environment that changes how programs run (`PATH`, `LD_*`, `GIT_*`); arithmetic with a
      subscript or a substitution; function definitions; `git` options and settings that run a program (`-c`,
      `rebase --exec`, `config` writes) and `commit --no-verify`; `gh` commands that print a token or run a program;
      `sed` scripts that may run a command or write a file (with `sed --sandbox`, where `sed` itself refuses only those,
      any script passes, `-f` included); and writes outside the repository and the temporary directory or, by any
      command, to `.claude/`, `.git/`, `.githooks/` and the repository scripts.

  Substitutions such as `$(...)` are checked as commands of their own, from the directory their command runs in;
  the body of a heredoc is data, except the `$(...)`, backtick and arithmetic substitutions of one with an unquoted
  delimiter, which Bash runs whatever quotes the body holds, after joining its backslash-newlines (`<(...)` is text
  there). A backslash-newline joins two lines into one command, as in Bash, except inside single quotes and at the end
  of a comment, which ends at its newline; a comment is dropped, as Bash drops it. In a command with a heredoc, a
  comment that holds a quote or a `<<` is denied unless it has a line of its own. A substitution
  in an input redirection or a `case` word is checked with no variable known. The arguments of `git`, `tar` and
  the read-only tools are checked as Bash hands them over: an expansion the hook cannot read asks, since it may become
  an option or a remote archive, and so does one that expands to nothing, which Bash drops unless it is quoted (the
  hook cannot tell which: it checks the command without the word). Relative names are read from the directory Bash
  starts in, which Claude Code keeps
  from one command to the next. When one command has several outcomes the worst wins (deny, then ask), and an error
  of the hook itself denies.
- `permissions.disableBypassPermissionsMode` removes the mode where hooks are not documented to hold, and deny rules
  for `Edit(./.claude/**)`, `Edit(./.git/**)` (where `core.fsmonitor` or an alias would run a program) and
  `Edit(./.githooks/**)` keep the agent from changing its own rails: the developer edits those files.

The hook is a guard rail against mistakes, not a sandbox. It reads Bash with rules of its own, so a command written to
deceive it can pass: a spelling that an ordinary command could hold is fixed, one that only a contrived command holds is
accepted. Its limits:

- A repository script runs whatever it holds. "Tracked and equal to `HEAD`" proves that a change was committed, not
  that a person reviewed it: an agent allowed to commit can make the state the hook trusts, and a script it trusts can
  source a helper that changed. Review a change to `tests/vm/` and `tests/container/` in its commit before it runs.
- The hook reads the command before Bash runs it, not the file Bash opens: an earlier part of the same command (a
  `git checkout`, a `git apply`, which write the work tree) can change a script the hook found unchanged, or a file the
  Edit rules protect.
- A write in the repository is not asked for, so a command can overwrite a change that is not committed, as the Edit
  tool can: commit at each step.
- A variable in an arithmetic expansion is taken as a number, although Bash would evaluate a text in it.
- The read-only tools are a list of names with the options that write or run refused, not an allowlist of options:
  a tool that gains such an option in a later version is allowed until the list learns it. The git commands that ask are
  a list too: the common ways to lose work, not every one. An option of `sed` hidden in a variable (`O=-i; sed $O ...`)
  is not seen.
- It denies some harmless commands: a value that looks like an option it denies (`git grep -e -FOR`,
  `git log --grep --output`, `file --separator -C`). Use the Grep tool, or write the value attached (`--grep=...`).

`tests/test_claude_hook.py` checks the hook against a table of commands, among them each bypass the automated review
found.

## Running the tests

```sh
tests/vm/test.sh                    # the full suite on Debian 13
GUEST=ubuntu tests/vm/test.sh       # and on Ubuntu 26.04
GUEST=fedora tests/vm/test.sh       # and on Fedora 45
tests/vm/test.sh -k appimage -x     # any pytest arguments
tests/vm/test-guests.sh             # the full suite on all three, with a progress line each
tests/vm/test-guests.sh ubuntu fedora -- -k appimage -x   # some guests, with pytest arguments after --
```

`test-guests.sh [GUEST...] [-- PYTEST ARGS]` runs the suite on the guests named (default `debian ubuntu fedora`; any
name `guest.sh` knows). Each guest is made ready first:

- no disk yet: `create.sh`, then `start.sh` and cloud-init. When the cloud image still has to be downloaded, it asks
  first in a terminal; without one, the guest is reported with the command to create it and skipped;
- not running: `start.sh`, then it waits for ssh;
- no `~/.appjail-provisioned`, or one that differs from the files provisioning reads now: `provision.sh`.

It shows one line per guest: what the guest is doing while it is made ready, then a bar with the tests done over the
tests collected, redrawn every second in a terminal and printed once a minute otherwise. At the end come the summary of
each guest and the failures of any that failed or was skipped (exit status 1). The guests run in parallel when the
host's available memory covers every guest's (`mem_mib` in `guest.sh`, less what a running guest already holds) plus
2 GiB, and one after the other otherwise, where a guest started for the run is stopped after it, so that only one
uses its memory at a time; `PARALLEL=1` or `PARALLEL=0` forces the choice. pytest gets `-q` first, whose output the
progress is read from. The full output of each guest, preparation included, is in `vm/GUEST/run/test.log`.

The full suite must pass on Debian 13 before a commit, and on every supported system before a push: a pass on one is not
a pass for the push. A documentation-only commit is the exception: one that changes only `docs/`, Markdown files outside
`src/` and `tests/`, or `zensical.toml` (but not `docs/reference/policy.md`, which is generated from the source) is
checked with `tests/container/run.sh build` and `tests/container/run.sh check` in [the tooling
container](#the-tooling-container), or without it with `tests/vm/docs.sh` and `tests/vm/test.sh tests/test_docs.py
tests/test_reuse.py` on one guest. A push whose batch includes any other commit still needs every guest, and CI runs the
full suite on every push to `main`. Tests that start real jails run only with `APPJAIL_INTEGRATION=1`, which `test.sh`
sets. Opt-in suites download from the network and are run by hand, one group at a time:

| Suite | Environment | File |
|---|---|---|
| live GitHub metadata (no downloads) | `APPJAIL_LIVE=1` | `tests/test_github.py -k live` |
| `add`, run and tamper with a GUI app under weston (the tamper test restores the shared image) | `APPJAIL_E2E=1` | `tests/test_e2e.py` |
| an X11-only app under Xwayland | `APPJAIL_E2E=1` | `tests/test_xwayland_e2e.py` |
| real `update`, the tier 4 quarantine hash, URL apps | `APPJAIL_E2E=1` | `tests/test_update_e2e.py` |
| the DwarFS helper | `APPJAIL_E2E=1 APPJAIL_INTEGRATION=1` | `tests/test_tools.py` |
| Sigstore verification with the pinned `gh` | `APPJAIL_E2E=1 APPJAIL_INTEGRATION=1` | `tests/test_attest.py` |
| packaging (pip install in a venv, sdist) | `APPJAIL_E2E=1` | `tests/test_packaging.py` |
| the appjail-db catalog | `APPJAIL_E2E=1` | `tests/test_index_e2e.py` |

```sh
tests/vm/sync.sh && tests/vm/ssh.sh 'cd ~/appjail && APPJAIL_E2E=1 python3 -m pytest tests/test_e2e.py -v'
```

GitHub allows 60 unauthenticated requests an hour, shared by every run from the guest; a full run with the opt-in
suites uses about 45. Check `https://api.github.com/rate_limit` (it is free) before an end-to-end run. Downloading an
AppImage or any other binary for a test needs the maintainer's approval; the approved ones are listed in the project's
instructions.

To try the command line in the guest: `tests/vm/ssh.sh 'cd ~/appjail && PYTHONPATH=src python3 -m appjail ...'`. It
writes to the guest's own `~/.local/share/appjail` and `~/.config/appjail`.

To look at the window after changing it, take screenshots in the guest (light and dark, every page and four dialogs,
cropped to the window, with made-up apps in a throwaway home; it starts its own Xvfb and downloads nothing), then copy
them out:

```sh
tests/vm/sync.sh && tests/vm/ssh.sh 'cd ~/appjail && python3 tests/gui_screenshots.py /tmp/shots 1024x768'
tests/vm/fetch.sh shots /tmp/shots SOMEWHERE
```

`tests/vm/fetch.sh` copies files the guest made back to the host. The guest runs untrusted AppImages, so nothing from
it is unpacked on the host: each file is read with `cat` over ssh into a name the script checked (no path, no link), in
a directory that exists, and replaces the old file only when it was read whole and starts like a PNG (or a zip).

The window's own images (theme, logo, stand-ins) are stored in `src/appjail/gui/drawn.zip`. After changing a color, a
shape or a size, draw them again in the guest and copy the archive out; `tests/test_gui_drawn.py` fails until then:

```sh
tests/vm/sync.sh && tests/vm/ssh.sh 'cd ~/appjail && python3 tests/drawn_images.py --write'
tests/vm/fetch.sh drawn
```

800x600 is the smallest screen the window is laid out for (`test_gui_smoke.py` checks it and 1024x768, where the Add
form and the detail pane may scroll, 1366x768 and 1920x1080, where no page may scroll, and that the window is shown once
at its starting size, also on a 3840x1080 screen that stands for two monitors); a larger size shows the layout with
room to spare. `--readme OUTDIR` instead of the size takes the four images of the README and the guide; when the
window's look changes, take them again and replace those in `docs/assets/screenshots/`.

## What the tests cover

- **Real software:** `add` and `run` of real AppImages (SquashFS and DwarFS); tier 3 and tier 4 downloads and the
  quarantine hash; Sigstore verification with the real `gh`; the private Xwayland with an X11-only app; a GUI app with
  `network` behind `pasta`; the real xdg-desktop-portal with a fake backend and with the GTK backend; the real
  `xdg-dbus-proxy`; the menu entry through `gio`; the real appjail-db catalog; a real PipeWire and `pipewire-pulse`;
  the real permission store; Landlock ABI 6 on Linux 6.12; the `vivid` virtual camera.
- **Tampering:** a changed pin, stored AppImage or extracted tree makes `run` refuse; a changed digest on `update` is a
  new candidate; a granted file, folder or parent folder swapped for a symbolic link just before the jail starts does
  not reach its target, with and without `pasta`.
- **The terminal filter, both implementations** (the pump of `termfilter.py` and the C++ prototype in
  `native/termfilter/`, built when `g++` is installed): `tests/test_termfilter_native.py` feeds both the same bytes,
  read in the same pieces, and checks that they write the same bytes and report the same: built streams, every cut of a
  multibyte character, a sequence or a line, and fuzzed ones.
- **The Wayland proxy, both implementations** (`wlproxy.py` and the C++ prototype in `native/wlfilter/`, built when
  `g++` is installed):
    - `tests/test_wlproxy.py` runs the filter on byte streams, hostile and fuzzed ones included. It also runs both
      implementations over the same streams and checks that they agree.
    - `tests/test_wlproxy_synth.py` puts each implementation between synthetic peers (`tests/wlsynth.py`): a server
      that speaks the wire protocol and takes commands, and clients that check what comes out. It checks:
        - **consistency:** the registry against the policy, for random globals announced and removed, and every
          outcome of a bind;
        - **coherence:** bytes and file descriptors pass exactly and in order, cut anywhere; the focus requests are
          dropped only on their own objects; an id freed by `delete_id` is forgotten;
        - **robustness:**
            - the largest message and the most descriptors pass, and one more closes;
            - a client or a compositor that does not read is held back alone, with bounded memory, bounded
              descriptors (one with every small message) and small writes that do not cost many times their bytes;
            - a proxy out of file descriptors (`prlimit`) refuses connections, says so, does not spin, and serves again
              when some end;
            - peers that close, hang up or are refused stall no one, and a compositor's error still reaches its client;
            - the close pipe ends the proxy at once;
            - 1800 connections leave no descriptor behind;
            - fuzzed sessions over real sockets end alike in both implementations (of one that ends, only that: which
              messages before the offending one were forwarded depends on where the kernel cut the reads);
            - the same in the jail `run` gives the proxy.
    - In the `*-compositors` guests:
        - `tests/compositors/proxy.py` runs both implementations, jailed, in front of every compositor. It checks the
          registry, real clients (GTK 3, Qt 6, Xwayland), a guessed bind, the focus requests, and capture, typing and
          the clipboard.
        - `tests/compositors/synth.py` runs Python clients that speak the protocol, straight and through each
          implementation. They draw windows in shm buffers, reuse freed ids (a `gtk_surface1` id as a `wl_surface`),
          receive the compositor's own errors, and open many connections, malformed ones among them.
        - Results: `docs/compositor-assessment/proxy-*.json` and `proxy-synth-*.json`.
- **Policy:** the compositor registries measured on real compositors are replayed against the Wayland rule; the seccomp
  table is checked against the kernel's header; the documentation is checked against the parser (every command and
  option documented), for lines over 120 columns, and against the policy lists ([policy lists](../reference/policy.md)).
- **Measurements that are not tests:** `tests/a11y/` holds the scripts behind the
  [accessibility-bus evidence](a11y-evidence.md) (a GTK 3 and a Qt 6 window, a stand-in screen reader, a hostile client,
  the proxy in its own jail). They are run by hand in the Debian guest and pytest does not collect them; the lint test
  does check them. `tests/pulseserver/` measures whether the program behind the host's Pulse socket can be told
  ([the PulseAudio decision](../decisions/desktop/pulseaudio.md)). `tests/hostview/` is the same for the
  [host-view evidence](host-view-evidence.md): real apps traced
  in appjail's jail with four variants of the system view. `tests/bench/bench.py` (`APPJAIL_BENCH=1`) times the checks
  before every run, a launch, the terminal filter, the catalog, a pass-through Wayland proxy and both implementations
  of the filtering one (`synth`), for the [performance evidence](performance-evidence.md). `tests/survey/signatures.py`
  samples the `appjail-db` catalog and reads the release assets of each repository through the API (not a binary), to
  count the evidence they carry ([evidence tiers](../decisions/acquisition/evidence-tiers.md)); it uses one API request
  per repository from the 60 an hour, so run it by hand in a guest, one sample at a time; `tests/survey/sigformat.py`
  then downloads the small signature files it found and tells their formats apart (minisign, GPG, other).
- What is not verified yet is listed in [Deferred and planned work](../decisions/deferred.md#not-yet-verified).

## Writing a test

The [automated review](../decisions/project/code-review.md) found the same few defects in the tests again and again. A
new or changed test follows these rules:

- **See it fail first.** Run it against the code without the change, or with the behavior broken on purpose, and check
  that it fails for the reason it names. A test that was never seen failing may be testing nothing.
- **Check the effect, not a stand-in for it.** Compare with a value read independently of the code under test, and check
  that a loop or a search found something before judging what it found. What could not be tried is a skip or "untested",
  never a pass.
- **Skip only for what is missing** (a tool, a device, a kernel feature), with the reason. A skip on a symptom matches
  the one known signature and nothing wider.
- **Wait for a condition, with a deadline.** Use `helpers.wait_for`, not a sleep that is usually long enough. A fixed
  wait is right only when it is the window being observed ("nothing reconnects within 3 s"). Every read, FIFO open and
  `join` that can block has a limit.
- **Leave nothing behind, also on failure.** Processes, mounts, descriptors, environment variables, the umask and the
  working directory are restored in a fixture or a `finally`; end only what the test started.
- **Depend on nothing of the machine:** its uid, groups, locale, load, free ports, or other processes and their names.
  Text below `/proc` is read with `errors="replace"` (`tests/test_rules.py` checks it).

**An intermittent failure is a defect until its cause is known.** Several were real races in appjail, not in the test.
Reproduce it in the guest under load (busy processes on every CPU, the test repeated 20 times or more), read the log of
the failing run, and fix the cause; then repeat the same loaded runs. A longer wait or a retry is a fix only when the
cause is known to be outside appjail, and the commit message says what it is.

### The mutation run

At each minor release, look for behavior that no test holds. In a copy of the tree in the guest, inject one fault at a
time (a comparison turned round, a limit off by one, a condition removed, an error ignored) into the modules that decide
or parse: the policy modules, the parsers of untrusted data, the state changes in `install.py`, `updater.py` and
`indexstore.py`, and the data modules of the window. Run the unit suite for each. A fault that no test notices gets a
test, or a reason why it changes nothing. No tool for it is kept in the repository; the first run (November 2026) is
described in commit `a4bdd74`.

## Test conventions

A test that starts a jail behind `pasta` must kill the whole process group: stopping `pasta` alone leaves the jail
running. Background jobs started in a guest session do not survive it.

All tests are plain pytest. Shared fixtures are in `tests/conftest.py`, shared helpers in `tests/helpers.py`; a test
module never imports from another. `tests/test_lint.py` runs `ruff`, `tests/test_reuse.py` runs `reuse lint`. More on
fixtures and the `Services` seam: [Reading the source](source-tour.md#testing-a-change).

## Known behavior on the CI runner

- On the runner's Xwayland 24.1, a bare Xwayland crashes on ImageMagick's `display` under headless weston, with no jail
  involved; the X11 end-to-end test skips on that signature (the "Caught signal 11" message, or the client's "X
  connection to :0 broken" when the message does not reach standard error). Re-check when the runner's Xwayland changes.
- `e2e.yml` has shown two intermittent failures whose cause was not found: the GUI test hitting its 60 s limit, and a
  read timeout downloading a pinned tool. For these two only, rerun once before investigating.
- A test that fails only on CI is often a fixture assumption (the runner's uid is 1001, the guest's 1000): find the
  cause with a captured log before adding a workaround.
