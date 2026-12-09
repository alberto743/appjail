# CodeRabbit review of the appjail history, ranked against HEAD ecea55a

> The statuses below are the mechanical first pass. `triage.md` refines them (still relevant at HEAD, may apply elsewhere, no longer relevant) after reading the HEAD code for the uncertain ones; `findings-triaged.json` holds the result.

Source: 28 PRs in a replay repo (one per release v0.1.0 to v0.7.3 plus the final range), reviews recorded in `prs/`, duplicates merged in `merged/`, per-finding verdicts in `findings-master.json`. Nothing in the appjail source was changed.

## How the status was decided
Mechanical, not by reading every finding: `open_at_head` = reported on the HEAD code itself; `open_code_unchanged` = the reviewed lines are byte-identical at HEAD (so the finding still applies unless handled elsewhere); `changed_likely_open` = the lines changed but every quoted identifier still exists; `changed_likely_stale` = the lines changed and a quoted identifier is gone; `needs_judgement` = cross-cutting notes or no anchor; `obsolete_file_removed`. Treat the two changed statuses as hints. The score is severity x category weight x status weight (Unverified findings x0.7).

## Counts
- changed_likely_open: 92
- changed_likely_stale: 11
- needs_judgement: 85
- obsolete_file_removed: 1
- open_at_head: 106
- open_code_unchanged: 266

By severity: none: 3, Major: 114, Minor: 407, Trivial: 37

Per tag (findings after de-duplication):

| tag | total | open at HEAD or unchanged | changed | judgement/stale/obsolete |
|---|---|---|---|---|
| HEAD | 106 | 106 | 0 | 0 |
| v0.1.0 | 62 | 23 | 23 | 16 |
| v0.1.2 | 7 | 1 | 4 | 2 |
| v0.2.0 | 39 | 24 | 13 | 2 |
| v0.2.1 | 12 | 3 | 3 | 6 |
| v0.2.2 | 9 | 0 | 4 | 5 |
| v0.3.0 | 22 | 13 | 1 | 8 |
| v0.3.1 | 3 | 1 | 1 | 1 |
| v0.3.2 | 2 | 0 | 1 | 1 |
| v0.3.3 | 7 | 2 | 1 | 4 |
| v0.3.4 | 8 | 2 | 1 | 5 |
| v0.3.5 | 1 | 1 | 0 | 0 |
| v0.3.6 | 7 | 3 | 1 | 3 |
| v0.3.7 | 4 | 1 | 0 | 3 |
| v0.4.0 | 13 | 6 | 5 | 2 |
| v0.5.0 | 122 | 93 | 17 | 12 |
| v0.6.0 | 18 | 6 | 5 | 7 |
| v0.6.1 | 28 | 19 | 2 | 7 |
| v0.7.0 | 57 | 52 | 2 | 3 |
| v0.7.1 | 9 | 6 | 1 | 2 |
| v0.7.2 | 16 | 3 | 7 | 6 |
| v0.7.3 | 9 | 7 | 0 | 2 |

## Priority 1: the top 60 open findings

### The re-extraction branch records a snapshot taken after the hash, so a changed AppImage can be accepted without a hash check.
- **Where:** `src/appjail/runner.py`:115-115 (reviewed at HEAD, PR 34/35)
- **Severity / category:** Major / Security & Privacy / The re-extraction branch records a snapshot taken after the hash, so a changed AppImage can be accepted without a hash check. (CWE-367)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** `full_check` takes its snapshot before hashing (line 90) so that a change during the hash shows up as newer metadata. When the tree is extracted again, line 115 takes a second snapshot after extraction. If the AppImage changes after line 91, that second snapshot records the changed image's metadata. `treecheck.write` then stores it with the pin, and `treecheck.unchanged` accepts it on the next start. The changed imag
- **Suggestion:**
```diff
--- "a/src/appjail/runner.py"
+++ "b/src/appjail/runner.py"
@@ -112,7 +112,11 @@
         except appimage.EXTRACT_ERRORS as e:
             raise RunError(f"cannot extract {name}: {e}") from e
         store.atomic_write(marker, digest + "\n")
-        snap = treecheck.snapshot(name)
+        after = treecheck.snapshot(name)
+        if snap is None or after is None or after["image"] != snap["image"]:
+            snap = None  # the AppImage changed during the check: the next start runs a full c
```

### Close received descriptors when filtering fails.
- **Where:** `src/appjail/wlproxy.py`:509-509 (reviewed at HEAD, PR 34/36)
- **Severity / category:** Major / Security & Privacy / Denial of Service (CWE-775)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** An app can send an open descriptor with an invalid frame, such as a message to object `0`. `_read` returns the descriptor, but filtering raises `Closed` before `peer.put` takes ownership. `drop` closes only descriptors already held or queued by a `Side`. Each failed connection therefore leaks its received descriptors. Repetition exhausts the proxy's descriptors and prevents other connections of the same app from work

### Resolve write destinations before collapsing parent components.
- **Where:** `.claude/hooks/host_exec_guard.py`:428-430 (reviewed at HEAD, PR 34/37)
- **Severity / category:** Major / Security & Privacy / Path Traversal (CWE-22)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** If a directory symlink precedes a parent component, `normpath` can remove the symlink before `realpath` sees it. The hook can then classify a destination as scratch even though the filesystem resolves it outside scratch and the repository. Resolve the original absolute pathname for the containment check. Keep any lexical classification as an additional restriction, not as input to `realpath`. ([docs.python.org](https

### Check substitutions in the directory where Bash runs them.
- **Where:** `.claude/hooks/host_exec_guard.py`:871-872 (reviewed at HEAD, PR 34/37)
- **Severity / category:** Major / Security & Privacy / Authorization Bypass (CWE-863)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** From the repository root, `cd tests && printf '%s\n' "$(vm/test.sh)"` is denied because `_check` looks for `vm/test.sh` before it processes `cd tests`. The same ordering error can also authorize the wrong file: if a relative name resolves to an approved script from the root but resolves to a different executable after `cd`, the Git check covers only the first file. Analyze substitutions when walking their containing 

### Ask when the `awk` program is not known.
- **Where:** `.claude/hooks/host_exec_guard.py`:675-678 (reviewed at HEAD, PR 34/37)
- **Severity / category:** Major / Security & Privacy / Injection (CWE-94)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** If Bash expands a variable into the `awk` program argument, `_awk` scans the variable reference rather than the program `awk` will execute. A clean regex result does not establish that the runtime program is read-only. Ask unless the hook can establish the actual program text, then apply the existing checks to that text. Keep literal read-only programs on the allow path. ([gnu.org](https://www.gnu.org/software/gawk/m

### Check actual glob destinations before allowing writes.
- **Where:** `.claude/hooks/host_exec_guard.py`:428-432 (reviewed at HEAD, PR 34)
- **Severity / category:** Major / Security & Privacy / Path Traversal (CWE-22)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** If a glob in a scratch write path matches a directory symlink, Bash can resolve the write outside the permitted roots. `_classify` calls `realpath` on the unexpanded path, so it does not see the matching symlink. `_writes` then treats the destination as scratch and records no restriction. The existing check catches the same symlink when the path names it directly. Do not silently allow a write based on the unexpanded

### Apply protected-descendant checks to recursive copies.
- **Where:** `.claude/hooks/host_exec_guard.py`:747-748 (reviewed at HEAD, PR 37)
- **Severity / category:** Major / Security & Privacy / Authorization Bypass (CWE-284)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** An archive-mode copy can merge a source directory into `tests/vm` and overwrite a protected script. The destination and inferred child checks see directories, not the script. Since `cp` does not enable the descendant check, the hook prompts instead of denying the write. Apply the descendant check to recursive copy options and their effective destinations. Keep ordinary nonrecursive copies subject to the existing dire

### Relative script names resolve from the project root, not the Bash directory.
- **Where:** `.claude/hooks/host_exec_guard.py`:921-921 (reviewed at HEAD, PR 37)
- **Severity / category:** Major / Security & Privacy
- **Status:** open_at_head: reported against the HEAD code
- **Why:** Claude Code keeps a successful `cd` across Bash calls when it ends inside the project. After `cd docs`, the next Bash call can start in `docs/`. The hook does not carry that directory between calls. Each check starts with the project root as the working directory. For `tests/vm/<name>.sh`, the tracked-and-unmodified test therefore checks `<project>/tests/vm/<name>.sh`. Bash runs `docs/tests/vm/<name>.sh`. If `docs/te

### Reject a symlinked extraction root before `check_tree` walks it.
- **Where:** `src/appjail/appimage.py`:123-125 (reviewed at v0.1.0, PR 1)
- **Severity / category:** Major / Security & Privacy / Path Traversal (CWE-61)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** `extract` checks the output with `tree.is_dir()`, which follows symlinks. On the runtime fallback path, the image runtime creates `squashfs-root`, so a symlink there passes that check. `check_tree` then passes the link to `os.walk(root, followlinks=False)`. `followlinks=False` only blocks descent into symlinked subdirectories, so the walk still lists the link target. On the root entry, line 126 calls `os.chmod(dirpat
- **Suggestion:**
```diff
-        if not tree.is_dir():
-            raise ExtractError("extraction produced no files")
+        if tree.is_symlink():
+            raise UnsafeTree("extraction root is a symlink")
+        if not tree.is_dir():
+            raise ExtractError("extraction produced no files")
```

### Legacy app names keep their old portal identity, so a new name can inherit its grants.
- **Where:** `src/appjail/portal.py`:47-48 (reviewed at v0.3.0, PR 8)
- **Severity / category:** Major / Security & Privacy / Authorization Bypass (CWE-863)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** Under the base `app_id`, `foo-hbar` (and `foo_hbar`) map to `app.appjail.foo_hbar`. The base code replaces every non-alphanumeric character with `_` and does not escape a literal `h`. The new mapping sends `foo-bar` to the same `app.appjail.foo_hbar`, because `-` now becomes `_h`. The document portal and permission store key grants by this id, so an app installed as `foo-bar` can use document grants and remembered de

### Replace the per-tool denylist for the `READ_ONLY` utilities with exact option allowlists.
- **Where:** `.claude/hooks/host_exec_guard.py`:214-223 (reviewed at v0.7.2, PR 32)
- **Severity / category:** Major / Security & Privacy / Security Misconfiguration (CWE-184)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** The "read-only" tools still write files or run programs through options the checks miss. Reproduced with the installed tools: - `sort --out=o9 in.txt` wrote a file. The check matches `--output` and `--compress-program` prefixes only, and `--out` is an abbreviation that GNU getopt accepts. - `uniq in.txt o8` wrote a file. The second positional argument is an output file, and no check exists. - `tree -Co o10 t` wrote a

### Check the arguments that Bash will supply to restricted tools.
- **Where:** `.claude/hooks/host_exec_guard.py`:216-217 (reviewed at v0.7.2, PR 32)
- **Severity / category:** Major / Security & Privacy / Injection (CWE-88)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** With a normal nonempty `PWD`, `find . -${PWD:+delete}` passes this check. The literal argument does not equal `-delete`, but Bash expands it to `-delete` before invoking `find`. The command can delete working-tree files despite the explicit prohibition. Reject unresolved expansions in policy-sensitive arguments, or parse their effects conservatively. Keep literal read-only `find` arguments allowed. The command-name e

### Option matching in the git denylist misses attached values and long-option abbreviations, so those forms still run programs.
- **Where:** `.claude/hooks/host_exec_guard.py`:249-250 (reviewed at v0.7.2, PR 32)
- **Severity / category:** Major / Security & Privacy / Security Misconfiguration (CWE-184)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** The check at `.claude/hooks/host_exec_guard.py` lines 249-250 compares only the text before the first `=` with `GIT_DENY[sub]`. Git accepts two forms that this comparison does not match: - An attached short-option value, such as `-x<cmd>`. - An unambiguous long-option abbreviation, such as `--exe=<cmd>` for `--exec`. In a scratch repository, both `git rebase -i -x'printf RAN' HEAD~1` and `git rebase --exe='printf RAN

### Owner lookup errors make the launch check fail open.
- **Where:** `src/appjail/dbusproxy.py`:151-151 (reviewed at v0.5.0, PR 17)
- **Severity / category:** Major / Security & Privacy / Authorization Bypass (CWE-636)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** Line 151 treats every nonzero `GetNameOwner` exit as "no owner" and omits that name from the owner map. `dbus-send` also exits nonzero on a reply timeout or an error reply, so a transient bus failure removes a granted name from the check. `shared_owners` then cannot pair that name with a refused name owned by the same connection, and `check_owners` lets startup proceed with `--talk` access to that connection. The doc
- **Suggestion:**
```diff
--- "a/src/appjail/dbusproxy.py"
+++ "b/src/appjail/dbusproxy.py"
@@ -147,10 +147,14 @@
     for name in _STRING.findall(listed.stdout):
         if name.startswith(":") or not grants.DBUS_NAME_RE.fullmatch(name) or (wanted and not wanted(name)):
             continue
-        r = call("GetNameOwner", f"string:{name}")
-        found = _STRING.findall(r.stdout) if r.returncode == 0 else []
-        if found:  # a name can lose its owner between the two calls
-            owners[name] = found[0]

```

### Parse the Unix socket table without strict text decoding.
- **Where:** `src/appjail/audiomode.py`:54-54 (reviewed at v0.5.0, PR 17)
- **Severity / category:** Major / Security & Privacy / Denial of Service (CWE-248)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** Linux can include non-UTF-8 socket names in `/proc/net/unix`. One unrelated name in the launcher's network namespace can make `read_text()` raise before `host_server` even checks the Pulse row. The `OSError` handlers do not catch `UnicodeDecodeError`, so the audio-enabled app does not start. Parse the table as bytes, or use a lossless decoding strategy that preserves filesystem path comparisons. ([raw.githubuserconte

### Owned names that also appear in `dbus_filter` skip the shared-owner check.
- **Where:** `src/appjail/dbusproxy.py`:163-163 (reviewed at v0.5.0, PR 17)
- **Severity / category:** Major / Security & Privacy / Authorization Bypass (CWE-863)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** When a confined name, such as an MPRIS name, appears in both `dbus_filter` and `dbus_own`, `talk_names` omits it and line 163 also omits it from `owned`. `granted` can then be empty, so `check_owners` returns before it queries any owner. `rules` still emits `--own=<name>` for the same name (line 87). That option grants access to the current owner's whole connection. If the same process owns a refused name, startup pr
- **Suggestion:**
```diff
--- "a/src/appjail/dbusproxy.py"
+++ "b/src/appjail/dbusproxy.py"
@@ -160,7 +160,8 @@
     # An owned name is checked too: the proxy's own policy includes talking to whoever owns the name now, and that
     # reaches every object of its connection, like an unconfined talk name.
     owned = list(perms.dbus_own)
-    granted = talk_names(perms) + [n for n in owned if n not in perms.dbus_filter]
+    talked = talk_names(perms)
+    granted = talked + [n for n in owned if n not in talked]
     if n
```

### `perms --deny mic` saves a pulse-mode app without disclosing that capture stays available.
- **Where:** `src/appjail/permargs.py`:101-101 (reviewed at v0.5.0, PR 17)
- **Severity / category:** Major / Security & Privacy / Security Misconfiguration (CWE-636)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** `cmd_perms` saves `audio=True, mic=False, audio_mode="pulse"` and prints `mic: yes → no`. The pulse warning is skipped when the previous state already used pulse, so the user gets no notice that the host Pulse socket still includes the microphone. Any `perms` result that keeps pulse without `mic` must show this warning. The documented behavior is that `perms` states it.
- **Suggestion:**
```diff
--- "a/src/appjail/permargs.py"
+++ "b/src/appjail/permargs.py"
@@ -98,7 +98,7 @@
     for risky, text in RISKY_GRANTS:
         if getattr(new, risky) and not getattr(old, risky):
             console.warn(f"this grants {text}")
-    if new.audio and new.audio_mode == "pulse" and not new.mic and not (old.audio and old.audio_mode == "pulse"):
+    if new.audio and new.audio_mode == "pulse" and not new.mic:
         console.warn("audio in pulse mode uses the host's Pulse socket, which also lets t
```

### The documented vulnerability reporting route is disabled.
- **Where:** `SECURITY.md`:14-15 (reviewed at v0.5.0, PR 17)
- **Severity / category:** Major / Security & Privacy
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** Private vulnerability reporting is off for this repository. `SECURITY.md` sends researchers to that feature and gives no other private contact. A researcher who follows the policy cannot report privately. The policy also tells researchers not to open a public issue, so a report may have no private path. Enable private vulnerability reporting in the repository's security settings. Alternatively, add a private contact 

### Validate the decoded host before following a redirect.
- **Where:** `src/appjail/fetcher.py`:90-90 (reviewed at v0.5.0, PR 17)
- **Severity / category:** Major / Security & Privacy / SSRF (CWE-918)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If a public server returns `Location: http://%31%39%32.168.1.1/status`, this checks the encoded hostname. Address parsing and DNS resolution fail, so `private_host` returns `False`. CPython 3.12 `urllib.request.Request._parse` then decodes the connection host to `192.168.1.1`. An attacker who controls the redirect can therefore send a GET request to a reachable LAN service without `--allow-private-redirects`. The net

### Verify the image after taking the metadata that will be cached.
- **Where:** `src/appjail/install.py`:147-147 (reviewed at HEAD, PR 34/35)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_at_head: reported against the HEAD code
- **Why:** The caller hashes the staged image before extraction and installation. If an external editor or sync process changes the image after that hash but before this snapshot, the record stores the changed image's metadata under `record.sha256`. The first startup then skips hashing and does not detect the pin mismatch. Previously, startup hashed the image and rejected it. After taking this snapshot, hash the installed image

### The design allows one upstream connection for several clients.
- **Where:** `docs/develop/wayland-proxy-design.md`:88-88 (reviewed at HEAD, PR 35)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_at_head: reported against the HEAD code
- **Why:** Line 88 specifies one upstream socket, connected before the jail starts. Wayland object IDs are scoped to a connection, and each client allocates its own. Forwarding two clients over that one connection can make them reuse the same object IDs for different objects. Specify how the jailed proxy gives each accepted client an independent upstream connection. If the design keeps one upstream connection, specify how objec

### The metadata check can miss changes made through a shared mapping after a full check.
- **Where:** `src/appjail/appimage.py`:75-75 (reviewed at HEAD, PR 35)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_at_head: reported against the HEAD code
- **Why:** The design says writes through `mmap` update ctime (`docs/decisions/isolation/tree-check.md:34-35`). POSIX does not guarantee an immediate update for a `MAP_SHARED`, `PROT_WRITE` mapping. Its times may be marked for update at some later point before `munmap()` or `msync()`. A same-user process that keeps such a mapping across a full check can change the mapped bytes after the check. The ctime can stay the same. `stat

### A failed `verify` leaves a record that lets later starts skip the pin check.
- **Where:** `src/appjail/runner.py`:90-90 (reviewed at HEAD, PR 35)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_at_head: reported against the HEAD code
- **Why:** When `verify` finds an AppImage that does not match its pin, it reports the failure and leaves the existing check record in place. A later start can then find the metadata unchanged and skip the full check, so it does not refuse for the pin mismatch. This applies to a corrupted image whose metadata did not change, which is the disk-error case that `verify` targets. The stale record can last up to 30 days (`FULL_CHECK
- **Suggestion:**
```diff
     digest = store.sha256_file(image)
     if digest != m.sha256:
+        treecheck.write(name, m.sha256, None)  # drop the record so the next start runs the full check
         raise RunError(f"{name}: the stored AppImage does not match the pinned sha256 "
                        f"(pinned {m.sha256[:16]}…, found {digest[:16]}…); refusing to run")
```

### Give distinct digestless assets separate quarantine clocks.
- **Where:** `src/appjail/updater.py`:31-31 (reviewed at v0.1.0, PR 1)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If two matching AppImages in one release have the same size, selecting one on the first check and the other a week later produces the same key. If the user declined the optional hash of the first asset, the second inherits the elapsed quarantine. Include an asset identifier in the digestless key. Keep the digest as the key when GitHub supplies it.

### Prevent permission edits and updates from overwriting each other.
- **Where:** `src/appjail/cmd_apps.py`:157-157 (reviewed at v0.1.0, PR 1)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** `perms` saves a full manifest read before confirmation. If an update installs v2 while that confirmation is open, `perms` saves the v1 pin over the v2 install. The next `run` refuses the hash mismatch. In the reverse order, the update can restore network access after `perms` revoked it, because `update_app` also saves its earlier manifest snapshot. Use a shared per-app lock and revalidate the reviewed manifest under 

### Keep unrelated manifest edits out of AppJail's history commits.
- **Where:** `src/appjail/history.py`:55-55 (reviewed at v0.1.0, PR 1)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If another process edits app B's saved permissions, a later `appjail perms` operation on app A stages both manifests. The commit attributes both changes to app A's operation. `history.modified("B")` then reports B as clean. Pass the intended manifest path to the history writer and restrict both staging and committing to the paths that operation changed.

### Revoking one app's grants can revoke grants of an app with a colliding name.
- **Where:** `src/appjail/cmd_portals.py`:28-28 (reviewed at v0.1.2, PR 3)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** `foo-bar` and `foo_bar` both pass name validation (`manifest.py:19`), and the duplicate check compares only the exact name (`cmd_add.py:87-88`). Both apps can be installed. `portal.app_id` maps both to `app.appjail.foo_bar` (`portal.py:36-45`). The runner launches each app with that identity (`runner.py:199`). `cmd_portals` lists and revokes grants by that identity (`cmd_portals.py:28-46`). `appjail portals foo-bar -

### Preserve the displaced catalog until rollback commits.
- **Where:** `src/appjail/indexstore.py`:193-193 (reviewed at v0.2.1, PR 5)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** With current=B and previous=A, this write makes both files contain A. If the process stops before Line 194 completes, the only remaining copy of B disappears with process memory. The rollback can no longer be undone, and `state.json` still describes B as current. Keep a persistent copy of B until both catalog files and their state are committed. Recover that copy after an interrupted rollback.

### Preserve foreground commands when the window closes.
- **Where:** `src/appjail/gui/worker.py`:30-30 (reviewed at v0.3.0, PR 8)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** The window has no close handler that waits for this daemon thread. When the user closes the window during an update, Python can stop the thread without running its rollback. For example, `cmd_add.swap_in` replaces the installed tree and image before computing the tree digest and saving the manifest. Closing during that interval can leave new content with the old manifest, so the app no longer launches. Reject or defe

### Migrate existing sources before reserving `appjail-db`.
- **Where:** `src/appjail/indexstore.py`:24-24 (reviewed at v0.3.0, PR 8)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** The previous version allowed `index add appjail-db --file ...`. After this change, `sources()` rejects that saved registration as malformed. Search and all index commands then fail, including `index remove appjail-db`. Migrate the existing registration and its snapshot directory before assigning this name to the built-in source. Preserve both catalogs.

### Restrict cleanup to directories that this fixture created.
- **Where:** `tests/test_runner_jail.py`:130-130 (reviewed at v0.6.0, PR 18)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If `/run/media/USER/OTHER` already exists in the test guest, both cleanup paths recursively delete `OTHER` as well as `PHOTOS`. This also happens after a successful unmount. The `existed` flag checks only `/run/media`; it does not establish ownership of `/run/media/USER`. Use a unique mount directory and reject an existing destination. After a successful unmount, remove that directory with `rmdir`. Remove ancestor di

### Preserve the selected file when resolving symlinks.
- **Where:** `src/appjail/cmd_open.py`:22-22 (reviewed at v0.2.0, PR 4/6)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If `/work/link` points to `/other/subdir`, `/work/link/../notes.txt` selects `/other/notes.txt`. This line changes that path to `/work/notes.txt`. `runtimejail.file_binds` then binds the wrong file. With `--rw`, the app can modify that wrong file. Resolve the path before serializing the explicit mode suffix. Keep the suffix so filenames ending in `:rw` remain read-only by default.

### Do not treat a changed strong ETag as current based only on samples.
- **Where:** `src/appjail/fetcher.py`:151-152 (reviewed at v0.2.0, PR 4)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If a new version changes a byte outside the sampled windows, it can have the same size and fingerprint but a different strong ETag. This branch returns `installed`, and `refresh_validators` saves the new ETag against the old bytes. Subsequent checks can get `304` and never offer the update. This also happens when every range comes from the same version. If the server returns a different strong ETag for the same resou

### Scope `304` responses to the resource that supplied the validator.
- **Where:** `src/appjail/fetcher.py`:156-157 (reviewed at v0.2.0, PR 4)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** A download redirected to a CDN can save that resource’s ETag. If the entry URL later serves a different image itself with the same ETag, the conditional request can return `304`. The probe reports “up to date” without sampling the new image. ETags from different resources need not be distinct. Retain the validator’s resource URL, and accept `304` as unchanged only for that resource. If the resource changes or its ide

### Bind all fingerprint samples to one HTTP representation.
- **Where:** `src/appjail/fetcher.py`:169-174 (reviewed at v0.2.0, PR 4)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** During a server rollout, the first range can return the new image's ETag while the later ranges return the installed image's bytes. If both images have the same size and ELF offset, the probe can return the installed fingerprint with the new ETag. The updater then saves that ETag against the installed image. Once the rollout finishes, a `304` can hide the new version. RFC 9110 requires a shared strong validator to sa

### Serialize registry read-modify-write operations.
- **Where:** `src/appjail/indexstore.py`:100-100 (reviewed at v0.2.0, PR 6)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If two `index add` processes read the registry before either saves it, each holds a copy without the other source. Both can complete successfully, but the last `_save_sources` call removes the first source's registration. Its installed catalog then disappears from search. Hold an interprocess lock across the complete read-modify-write sequence in both `register` and `unregister`. Unique temporary filenames alone do n

### Upgrading makes existing app manifests unloadable.
- **Where:** `src/appjail/manifest.py`:162-163 (reviewed at v0.2.0, PR 6)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** Manifests written by the base release store `source = "cli/cli"` under `schema = 1`. The head rejects any `source` without a `github:`, `url:`, or `file:` prefix (`src/appjail/manifest.py:161-163`). `load` raises `ManifestError` for each such file, before the app can launch (`runner.py:50`), update (`cmd_update.py:154`), or appear in the apps commands (`cmd_apps.py:73, 202`). The head has no code that converts stored

### A concurrent URL update can install bytes that do not match the pinned digest.
- **Where:** `src/appjail/updater.py`:129-129 (reviewed at v0.2.0, PR 6)
- **Severity / category:** Major / Data Integrity & Integration
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** `install_pending` checks the shared `pending.AppImage` before it asks for confirmation (cmd_updateimage.py:281-284). A second `appjail update` for the same app can start a new quarantine during that prompt. `start_quarantine` then replaces the shared file and its record (lines 266-268). The first command copies the new file (line 289) and passes the old digest to `conclude` (line 291). `swap_in` does not compare the 
- **Suggestion:**
```diff
         staged = stage / "download.AppImage"
         shutil.copyfile(image, staged)
+        if appimage.sha256_file(staged) != pending["sha256"]:
+            raise Abort("the stored candidate changed during confirmation; run update again")
         info = {"etag": pending.get("etag"), "last_modified": pending.get("last_modified")}
```

### Close received descriptors if filtering fails.
- **Where:** `native/wlfilter/wlfilter.cpp`:791-791 (reviewed at HEAD, PR 34/36)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** After `read_side()` receives descriptors, `ready()` and `salvage()` filter the bytes before transferring the descriptors to `Side::put()`. If the filter rejects a message, the local vector is destroyed without closing its descriptors. Pair cleanup cannot close them because it never received them. Repeated failures can exhaust the prototype's descriptor limit and prevent new connections. Give the receive batch scoped 

### A full compositor backlog can stall the whole proxy loop.
- **Where:** `src/appjail/wlproxy.py`:416-416 (reviewed at HEAD, PR 34/36)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** `upstream` is still in blocking mode when `connect` runs. On Linux, a blocking `AF_UNIX` connect waits while the listener backlog is full. While it waits, the proxy cannot service other clients or process the close pipe. A jailed app that opens connections faster than a lagging compositor accepts them can trigger this stall. Shutdown can also hang. Make the upstream socket nonblocking before the connect. A full backl
- **Suggestion:**
```diff
--- "a/src/appjail/wlproxy.py"
+++ "b/src/appjail/wlproxy.py"
@@ -411,9 +411,10 @@
                 self.log("warning", f"no socket for the compositor: {e.strerror or e}")
                 client.close()
             return
         self.starved = False
+        upstream.setblocking(False)
         try:
             upstream.connect(self.upstream)
         except OSError as e:
             self.log("warning", f"the compositor refused a connection: {e.strerror or e}")
             upstream.close(
```

### Bound the readiness wait and clean up on startup failure.
- **Where:** `tests/test_wlproxy.py`:445-445 (reviewed at HEAD, PR 34/36)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** If the proxy starts but never writes its ready byte, `os.read` blocks before the fixture enters its cleanup block. If the proxy exits before signaling, the assertion also skips cleanup. Start cleanup as soon as resources are acquired, add a readiness deadline, and terminate and reap the child if startup or shutdown times out.

### Bound the timestamp-guard wait.
- **Where:** `src/appjail/treecheck.py`:44-44 (reviewed at HEAD, PR 34/35)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** If the clock moves back by one day, existing ctimes can be one day ahead of `start`. `unchanged` correctly requests a full check, but this sleep then blocks for about one day. Startup holds the app lock during that wait. Cap the wait and return `None` when the timestamp cannot settle within the short guard period. The caller can then complete the full check without caching its result. Preserve the normal short wait a

### Stop the latency benchmark when the peer disconnects.
- **Where:** `tests/bench/bench.py`:472-472 (reviewed at HEAD, PR 34/35)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** If the proxy exits before sending `wl_display.delete_id`, `recv()` returns `b""`. The loop keeps reading EOF and never reaches proxy cleanup. Check for EOF and set a per-round-trip deadline so a silent peer cannot hang the benchmark either.

### Keep the unfiltered control from invalidating the proxy trial.
- **Where:** `tests/compositors/proxy.py`:281-282 (reviewed at HEAD, PR 34/36)
- **Severity / category:** Major / Functional Correctness
- **Status:** open_at_head: reported against the HEAD code
- **Why:** `probe.functional()` tests the full socket first, including `wl-copy`, before it tests the supplied proxy socket. On Debian Muffin and Cinnamon, that control kills the compositor. The recorded Python result then reports “no victim”, and the C++ attacks are skipped. Both implementations still receive `passed: true`. Run the destructive control in a separate compositor session. Give each proxy attack trial a working co

### Vary and record the order of competing benchmarks.
- **Where:** `tests/bench/bench.py`:137-137 (reviewed at HEAD, PR 34)
- **Severity / category:** Major / Functional Correctness
- **Status:** open_at_head: reported against the HEAD code
- **Why:** The comparisons always run the implementations in the same order. In `synth`, direct runs first, Python second, and C++ last against the same server. The server retains accepted connections and scans that list on each event-loop iteration, so later runs inherit more server work. The other fixed-order comparisons can also mix implementation cost with cache or thermal effects. `--cold` controls only the page cache. Alt

### Put the filter readiness wait inside a bounded cleanup scope.
- **Where:** `tests/bench/bench.py`:540-542 (reviewed at HEAD, PR 34)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** If the native filter keeps its readiness pipe open without writing `b"1"`, the benchmark blocks before it can clean up. If the filter exits without signaling, the error also bypasses cleanup. Start cleanup as soon as the child is created. Bound the readiness wait, and close the pipes, reap the child, and unlink the socket on startup failure.

### Account for descriptors attached to dropped bytes.
- **Where:** `docs/develop/wayland-proxy-design.md`:77-79 (reviewed at HEAD, PR 35)
- **Severity / category:** Major / Functional Correctness
- **Status:** open_at_head: reported against the HEAD code
- **Why:** Wayland permits an fd to arrive later than its message. ([wayland.freedesktop.org](https://wayland.freedesktop.org/docs/book/Protocol.html)) If that fd arrives with a `present` request that the proxy drops, the read has no bytes to forward with the fd. The receiver can then wait indefinitely for the earlier request's fd. Specify how the proxy preserves descriptors in this case, and include it in the wire tests.

### Contain synthetic decode failures to the affected connection.
- **Where:** `tests/wlsynth.py`:313-313 (reviewed at HEAD, PR 36)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** The parity test mutates framed traffic. A mutation can preserve the frame length but leave a synthetic command with fewer fields than its decoder expects. The resulting `struct.error` escapes `serve`, so the next client can connect to the listener but gets no registry reply. Validate command lengths and contain decode errors within the affected connection. Valid commands should continue through the existing handlers.

### Reject a reused object ID before `_track` changes the recorded type.
- **Where:** `src/appjail/wlproxy.py`:198-198 (reviewed at HEAD, PR 36)
- **Severity / category:** Minor / Security & Privacy / Information Disclosure (CWE-200)
- **Status:** open_at_head: reported against the HEAD code
- **Why:** After a client binds a shown `gtk_shell1` global, it can send a registry bind whose new ID equals a live registry ID. The `gtk_shell1` branch in `_bind` calls `_track`, which sets `kinds[new]` to `gtk_shell1` with no membership check. Events for that registry then fail the `wl_registry` check in `_event`, so the proxy forwards hidden global names unfiltered. The compositor sends those events before it rejects the dup
- **Suggestion:**
```diff
--- "a/src/appjail/wlproxy.py"
+++ "b/src/appjail/wlproxy.py"
@@ -194,8 +194,10 @@
             return None
         return True
 
     def _track(self, new, kind):
+        if new in self.kinds:  # an id is free again only after delete_id
+            raise Closed(f"object {new} is already in use")
         self.kinds[new] = kind
         if len(self.kinds) > MAX_OBJECTS:  # the table must not grow with what an app sends
             raise Closed(f"more than {MAX_OBJECTS} objects of one connect
```

### Handle the string form of `attacks`.
- **Where:** `tests/compositors/proxy_report.py`:36-36 (reviewed at HEAD, PR 36)
- **Severity / category:** Major / Functional Correctness
- **Status:** open_at_head: reported against the HEAD code
- **Why:** `evaluate()` can store `"the compositor had ended"` instead of an attack mapping. For that result, this line calls `.items()` on a string and aborts report generation. Check the type before iteration and render an explicit “not run” result instead of “none”.

### Wake the selector for pauses that have already expired.
- **Where:** `tests/wlsynth.py`:194-194 (reviewed at HEAD, PR 36)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_at_head: reported against the HEAD code
- **Why:** A pause can expire after the loop checks it at Line 210 but before the next iteration computes `waits`. The expired pause is then excluded, even though `_watch()` has unregistered the socket. With no other activity, `select(None)` blocks and pending client data cannot wake it. Include expired active pauses with a zero timeout so the loop reaches the re-registration step.

### Handle launcher death before the watchdog opens the FIFO.
- **Where:** `src/appjail/jail.py`:122-122 (reviewed at v0.1.0, PR 1)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If the launcher dies after spawning pasta but before the watchdog opens the FIFO, the last writer closes first. The watchdog then blocks on the read-only open instead of observing EOF. The foreground shell can still start bwrap, and the app can outlive the launcher. Make the namespace supervisor own both startup and shutdown. It must refuse to start the app if the launcher is already gone and stop it if the launcher 

### Allow a digestless candidate to prove tier 1 after download.
- **Where:** `src/appjail/cmd_update.py`:63-64 (reviewed at v0.1.0, PR 1)
- **Severity / category:** Major / Functional Correctness
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** `add` can install a digestless asset at tier 1 because it verifies an attestation against the SHA-256 it computes after download. `update` cannot follow the same path. If the next release has no GitHub asset digest, the preflight sets `attested` to false and blocks before checking the downloaded bytes. Keep the early check when GitHub supplies a digest. Otherwise, allow the quarantined download and require the existi

### Add license metadata for `.coderabbit.yaml` before enabling this check.
- **Where:** `tests/test_reuse.py`:20-20 (reviewed at v0.1.0, PR 1)
- **Severity / category:** Major / Functional Correctness
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** The copied checkout contains `.coderabbit.yaml`, but neither that file nor `REUSE.toml` supplies its license metadata. With REUSE 5.0.2, the scan returns 1 and this assertion fails. The guest and ordinary CI install `reuse`, so the skip guard does not prevent the failure. Adding `.coderabbit.yaml` to the existing `REUSE.toml` annotation made the same scratch-copy scan pass.

### Attempt permission-store cleanup separately from document cleanup.
- **Where:** `src/appjail/cmd_apps.py`:101-101 (reviewed at v0.3.0, PR 8)
- **Severity / category:** Minor / Security & Privacy / Authorization Bypass (CWE-459)
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If document revocation fails, removal continues without attempting permission-store cleanup. A later app with the same name and portal opt-in can inherit remembered decisions.
- **Suggestion:**
```diff
--- "a/src/appjail/cmd_apps.py"
+++ "b/src/appjail/cmd_apps.py"
@@ -96,16 +96,20 @@
     later app with the same name starts with none; only worth a note when the app had portals and the store is
     unreachable."""
     app = portal.app_id(name)
-    try:
-        portal.revoke_documents(app, os.environ, portal.granted_documents(app, os.environ))
-        portal.forget_permissions(app, os.environ)
-    except jail.RunError as e:
+    for what, revoke in (
+        ("document-portal grants", la
```

### Limit the output processed in each poll.
- **Where:** `src/appjail/gui/app.py`:101-103 (reviewed at v0.3.0, PR 8)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** A launched app can print faster than Tk inserts its output. If that keeps the queue nonempty, this loop never returns. `_poll` cannot schedule its next callback, and the window stops processing normal user interaction. Process a fixed number of events or use a short time budget. Leave the remaining events for the next poll.

### Handle invalid UTF-8 as an unreadable manifest.
- **Where:** `src/appjail/gui/apps.py`:37-37 (reviewed at v0.3.0, PR 8)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If one installed manifest contains invalid UTF-8, `manifest.load` raises `UnicodeDecodeError`. This handler does not catch that exception. The initial `App.refresh()` then aborts GUI startup, so the user cannot manage other apps. Catch `UnicodeError` in this handler and in `detail`. Return the existing unreadable-manifest note and continue with the other apps.

### Keep the output reader alive after the GUI closes.
- **Where:** `src/appjail/gui/worker.py`:40-41 (reviewed at v0.3.0, PR 8)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** For an app not behind pasta, `runner.launch` passes the GUI’s output pipe to the app. If the GUI closes, a later write can terminate the app with SIGPIPE or an unhandled broken-pipe error. Keep draining the output after GUI exit, while retaining output streaming when the GUI is open.

### Keep unreaped processes in the lifetime check.
- **Where:** `src/appjail/linger.py`:31-31 (reviewed at v0.3.4, PR 12)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** After the launcher exits, descendant P can fork C after `os.listdir("/proc")`, then exit before `stat(P)`. This check discards zombie P, and the earlier listing does not contain C. Line 70 then permits supervisor exit while C still runs. The same check also discards a detached process whose main thread calls `pthread_exit()` while worker threads continue. Linux can retain a zombie thread-group leader until those thre

### Keep timeout monitoring active until output capture finishes.
- **Where:** `src/appjail/jail.py`:273-274 (reviewed at v0.4.0, PR 16)
- **Severity / category:** Major / Stability & Availability
- **Status:** open_code_unchanged: the reviewed lines are identical at HEAD
- **Why:** If the command leader exits while a descendant keeps the output pipes open, `proc.wait()` ends the monitoring loop. These bounded joins then return without confirming that capture finished. `supervise` can return success after roughly ten seconds even with `timeout=1`, while the descendant and reader threads remain active. Later output is missing from the returned result, and output-cap checks stop. Continue monitori

## Priority 2: the other open findings, by score

| tag | sev | category | location | title | status |
|---|---|---|---|---|---|
| v0.6.0 | Minor | Security & Privacy | `src/appjail/jail.py`:31 | Narrow the `/etc/pki` bind to trust-store paths. The full tree exposes host private keys to network-enabled ap | open_code_unchanged |
| v0.7.0 | Minor | Security & Privacy | `docs/understand/isolation/filesystem.md`:58 | Folder grants do not refuse key-named files. | open_code_unchanged |
| v0.7.0 | Major | Functional Correctness | `src/appjail/cmd_open.py`:85 | Make the relay decision atomic with launch ownership. | open_code_unchanged |
| v0.7.0 | Major | Stability & Availabili | `tests/test_limits.py`:225 | Bound the memory workload even when the scope does not enforce the limit. | open_code_unchanged |
| v0.7.0 | Major | Stability & Availabili | `tests/test_relay_stress.py`:249 | Close the reader and reap the workers when the driver fails. | open_code_unchanged |
| v0.7.0 | Major | Stability & Availabili | `tests/test_relay_stress.py`:478 | Apply a deadline to FIFO opens and writes. | open_code_unchanged |
| v0.7.0 | Major | Stability & Availabili | `tests/test_relay_stress.py`:503 | Reap the long-lived helpers after the stress test. | open_code_unchanged |
| v0.7.0 | Major | Stability & Availabili | `tests/test_relay_stress.py`:556 | Signal only the relay owned by this test. | open_code_unchanged |
| v0.7.0 | Major | Stability & Availabili | `tests/test_relay.py`:93 | Bound the wait for the supervisor to open the FIFO. | open_code_unchanged |
| v0.7.1 | Major | Functional Correctness | `src/appjail/gui/theme.py`:248 | Scrollbar thumbs cannot be dragged. | open_code_unchanged |
| v0.7.3 | Minor | Security & Privacy | `src/appjail/gui/drawn.py`:44 | Bound the uncompressed size of archive members before `_open` and `_stored` read them. | open_code_unchanged |
| v0.2.0 | Major | Functional Correctness | `src/appjail/cmd_updateimage.py`:252 | Enforce quarantine after a successful `--verify` comparison. | open_code_unchanged |
| v0.2.0 | Major | Functional Correctness | `src/appjail/indexstore.py`:58 | Reserve the registry filenames as source names. | open_code_unchanged |
| v0.2.0 | Minor | Security & Privacy | `src/appjail/cmd_addimage.py`:62 | Injection | open_code_unchanged |
| v0.2.0 | Major | Stability & Availabili | `src/appjail/cmd_addimage.py`:68 | Enforce the local file limit while copying. | open_code_unchanged |
| v0.2.0 | Major | Functional Correctness | `src/appjail/cmd_update.py`:157 | Do not silently ignore `--channel pinned` for URL apps. | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `src/appjail/grants.py`:161 | Keep a repair path for newly refused grants. | open_code_unchanged |
| v0.5.0 | Major | Stability & Availabili | `src/appjail/runner.py`:249 | Use the audio fallback when the private daemon cannot start. | open_code_unchanged |
| v0.5.0 | Major | Stability & Availabili | `src/appjail/wayland.py`:204 | Restore the timeout before connecting. | open_code_unchanged |
| v0.5.0 | Minor | Security & Privacy | `.githooks/forbidden-patterns`:10 | Reject home paths that start with nonletters. | open_code_unchanged |
| v0.5.0 | Minor | Security & Privacy | `docs/decisions/project/commit-hygiene.md`:11 | The e-mail rule admits any address that contains "noreply". | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `docs/develop/ci-release.md`:20 | Specify a prerelease suffix that the build accepts. | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `docs/understand/acquisition/jailed-steps.md`:71 | Document the writable extraction tmpfs. | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `docs/understand/acquisition/manifest.md`:43 | State the display default separately. | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `docs/reference/commands.md`:45 | Describe portal revocation as best effort. | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `docs/decisions/desktop/portal-identity.md`:24 | Document that portal cleanup can fail. | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `docs/decisions/updates/url-check.md`:14 | Do not promise quarantine for `--verify` updates. | open_code_unchanged |
| v0.5.0 | Major | Functional Correctness | `docs/decisions/updates/url-check.md`:15 | Correct the `--verify` full-download claim. | open_code_unchanged |
| v0.6.1 | Minor | Security & Privacy | `docs/decisions/acquisition/private-redirects.md`:29 | The intranet exception skips the connection and redirect checks, so a public connection can reach a LAN addres | open_code_unchanged |
| HEAD | Minor | Data Integrity & Integ | `tests/survey/sigformat.py`:74 | Classify the same release that the survey selected. | open_at_head |
| HEAD | Minor | Data Integrity & Integ | `tests/survey/signatures.py`:120 | Check the attestation list before recording presence. | open_at_head |
| HEAD | Minor | Data Integrity & Integ | `native/wlfilter/wlfilter.cpp`:687 | Bind refusals can send descriptors from an incomplete upstream event. | open_at_head |
| HEAD | Minor | Data Integrity & Integ | `docs/decisions/isolation/tree-check.md`:35 | The change-time claim does not cover repeated writes through a shared mapping. | open_at_head |
| HEAD | Minor | Data Integrity & Integ | `src/appjail/treecheck.py`:73 | Mapped writes can bypass the metadata check. | open_at_head |
| HEAD | Minor | Data Integrity & Integ | `tests/vm/provision.sh`:55 | Record the inputs consumed by provisioning. | open_at_head |
| v0.1.0 | Major | Security & Privacy | `src/appjail/jail.py`:209 | Bound stdout and stderr from untrusted extraction. | changed_likely_open |
| v0.1.0 | Major | Security & Privacy | `src/appjail/portal.py`:42 | Distinct app names can map to the same portal application ID, which lets one app receive another app's documen | changed_likely_open |
| v0.2.1 | Minor | Data Integrity & Integ | `src/appjail/catalog.py`:129 | Do not truncate source identifiers before validation. | open_code_unchanged |
| v0.2.1 | Major | Security & Privacy | `src/appjail/cmd_index.py`:23 | Quote the catalog URL in the printed `appjail add` command. | changed_likely_open |
| v0.3.0 | Minor | Data Integrity & Integ | `src/appjail/desktop.py`:384 | Protect an existing icon before replacing or deleting it. | open_code_unchanged |
| v0.3.0 | Minor | Data Integrity & Integ | `src/appjail/gui/argv.py`:75 | Re-add retained directory grants when removing the same path. | open_code_unchanged |
| v0.3.0 | Minor | Data Integrity & Integ | `tests/test_cmd_index.py`:141 | Record the selected commit for an unchanged catalog. | open_code_unchanged |
| v0.7.0 | Minor | Data Integrity & Integ | `docs/compositor-assessment/ASSESSMENT.md`:589 | Preserve the historical survey when reproducing results. | open_code_unchanged |
| v0.7.0 | Minor | Data Integrity & Integ | `src/appjail/cmd_open.py`:47 | Preserve filename bytes when decoding file URLs. | open_code_unchanged |
| v0.7.0 | Minor | Data Integrity & Integ | `src/appjail/relay.py`:92 | Preserve accepted link bytes when decoding the FIFO. | open_code_unchanged |
| v0.7.0 | Minor | Data Integrity & Integ | `tests/test_relay_stress.py`:121 | Check the original bytes at helper delivery, not just at the FIFO. | open_code_unchanged |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:33 | Split commands on merged punctuation tokens such as `;\n`, `&\n` and `&&\n`. | changed_likely_open |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:205 | A relative script path can run a file that the hook does not check. | changed_likely_open |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:262 | Attached short-option values bypass the `gh api` read-only check. | changed_likely_open |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:285 | Close the `sed` write and exec bypasses. | changed_likely_open |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:294 | An unexpected exception in the hook lets a denied command run. | changed_likely_open |
| v0.7.3 | Minor | Data Integrity & Integ | `tests/vm/fetch.sh`:19 | Reject oversized files before replacing the host copy. | open_code_unchanged |
| v0.7.3 | Minor | Data Integrity & Integ | `tests/vm/fetch.sh`:36 | A `GUESTDIR` that starts with `-` makes the remote `find` run actions. | open_code_unchanged |
| v0.2.0 | Minor | Data Integrity & Integ | `src/appjail/cmd_updateimage.py`:107 | A plain file update can replace a tier 4 app after a concurrent promotion. | open_code_unchanged |
| v0.5.0 | Minor | Data Integrity & Integ | `src/appjail/cmd_update.py`:145 | Pass the changed pattern to the installation context. | open_code_unchanged |
| v0.5.0 | Major | Security & Privacy | `src/appjail/audiomode.py`:80 | Refuse direct Pulse access when the server cannot be identified. | changed_likely_open |
| v0.5.0 | Minor | Data Integrity & Integ | `docs/reference/catalog-format.md`:40 | State which oversized fields are rejected. | open_code_unchanged |
| v0.5.0 | Major | Security & Privacy | `docs/understand/desktop/network.md`:24 | The network page overstates isolation for host addresses on other interfaces. | changed_likely_open |
| HEAD | Minor | Functional Correctness | `docs/decisions/desktop/wayland-proxy.md`:83 | Distinguish hiding a global from rejecting its bind. | open_at_head |
| HEAD | Minor | Stability & Availabili | `native/wlfilter/wlfilter.cpp`:640 | Set the upstream socket to nonblocking before `connect`, or a full compositor queue stalls the relay. | open_at_head |
| HEAD | Minor | Functional Correctness | `README.md`:104 | Separate grantable interfaces from requests that stay blocked. | open_at_head |
| HEAD | Minor | Stability & Availabili | `src/appjail/wayland.py`:473 | Close `ready_r` when startup fails. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy_synth.py`:52 | A failed native build blocks the Python synthetic tests. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy_synth.py`:103 | Give each descriptor a distinct identity in the order tests. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy_synth.py`:485 | Verify that the flood reaches the proxy before testing hangup. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy_synth.py`:703 | Preserve the events from the first wait in the socket parity test. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy.py`:300 | Keep every byte when splitting fuzz inputs. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy.py`:425 | Wait for a complete sync response before parsing it. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/compositors/proxy_report.py`:41 | Check the proxied focus status before reading its verdict. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/compositors/proxy_report.py`:48 | Do not attribute every synthetic error to the compositor. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/survey/sigformat.py`:77 | Inspect every eligible signature asset. | open_at_head |
| HEAD | Minor | Stability & Availabili | `tests/survey/signatures.py`:122 | Preserve survey results when an attestation request fails. | open_at_head |
| HEAD | Minor | Stability & Availabili | `tests/vm/test-guests.sh`:105 | Pre-created guests can start provisioning before cloud-init finishes. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/understand/desktop/wayland.md`:59 | Limit the resource guarantee to each connection. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/compositors/synth.py`:74 | Preserve the completed frame count when a worker fails. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy_synth.py`:517 | The refused-client check can read after the proxy drops the error. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy_synth.py`:617 | Run all four malformed-client cases in the concurrent test. | open_at_head |
| HEAD | Minor | Stability & Availabili | `.claude/hooks/host_exec_guard.py`:900 | Ask when Git cannot start. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/compositor-assessment/proxy-ubuntu-26.04.json`:369 | The "Passes" column in the assessment table omits what it does not judge. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/bench/bench.py`:353 | Do not report a buffer attachment as a first frame. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/bench/bench.py`:459 | Do not report proxy CPU for a client that exits early. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/bench/bench.py`:667 | Count returned descriptors before crediting a transfer. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/bench/bench.py`:858 | A `metadata` benchmark sample can include a full hash after a timed-out full run. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/compositors/proxy.py`:314 | Include registry-reader agreement in the assessment outcome. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/survey/signatures.py`:36 | Support authentication for the documented larger survey. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_claude_hook.py`:58 | Numeric `gh pr close` and `gh pr reopen` skip the ask rule. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_treecheck.py`:272 | Ensure that the test changes the root mode. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/develop/wayland-proxy-design.md`:4 | Update the proxy's status. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/develop/wayland-proxy-design.md`:32 | Align the version-cap scope with the decision. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/develop/wayland-proxy-design.md`:48 | Keep the proxy in the `full_wayland` description. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/guide/compositors.md`:32 | Limit the KWin guarantee to the measured version. | open_at_head |
| HEAD | Minor | Functional Correctness | `src/appjail/cmd_verify.py`:29 | Extraction timeouts stop bulk verification. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/bench/bench.py`:345 | `FirstFrame` keeps destroyed surface IDs, so a reused ID can record a false first frame. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/vm/test-guests.sh`:28 | Reject duplicate guest names before preparing guests. | open_at_head |
| HEAD | Minor | Functional Correctness | `native/wlfilter/Makefile`:12 | Keep the native build output path intact. | open_at_head |
| HEAD | Minor | Stability & Availabili | `native/wlfilter/wlfilter.cpp`:406 | Keep a closed stderr pipe from terminating the proxy. | open_at_head |
| HEAD | Minor | Stability & Availabili | `native/wlfilter/wlfilter.cpp`:675 | Do not record an event mask that epoll rejected. | open_at_head |
| HEAD | Minor | Stability & Availabili | `native/wlfilter/wlfilter.cpp`:766 | Shutdown salvage does not enforce the queued descriptor budget. | open_at_head |
| HEAD | Minor | Functional Correctness | `native/wlfilter/wlfilter.cpp`:777 | Check the drain deadline before writing. | open_at_head |
| HEAD | Minor | Stability & Availabili | `native/wlfilter/wlfilter.cpp`:852 | Report readiness only after epoll setup succeeds. | open_at_head |
| HEAD | Minor | Stability & Availabili | `tests/test_wlproxy_synth.py`:147 | Close test-owned descriptors when an assertion fails. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/test_wlproxy_synth.py`:676 | Stop mutating when the session is empty. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/wlsynth.py`:316 | Stop dispatching requests as soon as `PAUSE` takes effect. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/wlsynth.py`:449 | Partial writes in `Peer.send` drop bytes from timed sockets. | open_at_head |
| HEAD | Minor | Stability & Availabili | `tests/wlsynth.py`:583 | Clean up when the proxy fails to start. | open_at_head |
| HEAD | Minor | Stability & Availabili | `tests/wlsynth.py`:832 | Release the window's memfd on failure paths. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/decisions/desktop/wayland-proxy.md`:22 | State that Landlock is conditional. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/develop/wayland-proxy-design.md`:112 | State the frame-rate loss, not the remaining frame rate. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/guide/compositors.md`:33 | Qualify when the `full_wayland` warning appears. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/understand/desktop/wayland.md`:105 | Distinguish a hidden feature from a rejected bind. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/bench/bench.py`:662 | Limit the last FD window to the remaining count. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/compositors/proxy.py`:205 | Do not report skipped focus trials as blocked requests. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/compositors/proxy.py`:317 | Keep unexecuted attack checks out of a positive verdict. | open_at_head |
| HEAD | Minor | Functional Correctness | `tests/compositors/synth.py`:107 | Gate `gtk_surface1.release` on the negotiated version. | open_at_head |
| HEAD | Minor | Functional Correctness | `.claude/hooks/host_exec_guard.py`:303 | Keep quoted punctuation in the argument. | open_at_head |
| HEAD | Minor | Functional Correctness | `.claude/hooks/host_exec_guard.py`:372 | Preserve `&&` across a continuation newline. | open_at_head |
| HEAD | Minor | Functional Correctness | `.claude/hooks/host_exec_guard.py`:699 | Check the extraction directory specified by `--directory`. | open_at_head |
| HEAD | Minor | Functional Correctness | `.claude/hooks/host_exec_guard.py`:882 | Preserve the inherited working directory at subshell entry. | open_at_head |
| HEAD | Minor | Functional Correctness | `.claude/hooks/host_exec_guard.py`:906 | Do not prompt when only a tracked script's timestamp changes. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/decisions/acquisition/evidence-tiers.md`:43 | Limit the conclusion to signatures the survey can observe. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/decisions/deferred.md`:25 | Limit the GPG claim to signatures the survey observed. | open_at_head |
| HEAD | Minor | Functional Correctness | `docs/develop/performance-evidence.md`:126 | Add the command needed to reproduce the C++ results. | open_at_head |
| v0.1.0 | Major | Data Integrity & Integ | `src/appjail/cmd_add.py`:218 | Serialize the complete per-app update transaction. | changed_likely_open |
| v0.1.0 | Major | Data Integrity & Integ | `src/appjail/cmd_update.py`:107 | Save the restarted clock and replacement hash together. | changed_likely_open |
| v0.1.0 | Major | Data Integrity & Integ | `src/appjail/cmd_update.py`:123 | Keep the original install backups if rollback fails. | changed_likely_open |
| v0.1.0 | Major | Data Integrity & Integ | `src/appjail/cmd_update.py`:121 | An update can leave an old root under a new pin when `run` overlaps it. | changed_likely_open |
| v0.4.0 | Major | Data Integrity & Integ | `src/appjail/console.py`:80 | Serialized JSON output is truncated at 2000 characters. | changed_likely_open |
| v0.2.0 | Major | Data Integrity & Integ | `src/appjail/cmd_add.py`:218 | Keep a fresh install from replacing or deleting another install. | changed_likely_open |
| v0.2.0 | Major | Data Integrity & Integ | `src/appjail/indexstore.py`:180 | A failed install can leave a source without a current catalog file. | changed_likely_open |
| v0.2.0 | Major | Data Integrity & Integ | `src/appjail/cmd_updateimage.py`:291 | Verify the staged copy before installing a pending image. | changed_likely_open |
| v0.1.0 | Minor | Stability & Availabili | `src/appjail/github.py`:94 | Convert transport failures into `GitHubError`. | open_code_unchanged |
| v0.1.0 | Minor | Functional Correctness | `src/appjail/github.py`:180 | Accept slash-containing release tags. | open_code_unchanged |
| v0.1.0 | Minor | Functional Correctness | `tests/test_appimage.py`:17 | Gate real extraction tests on `APPJAIL_INTEGRATION`. | open_code_unchanged |
| v0.1.0 | Minor | Functional Correctness | `tests/test_dbus.py`:151 | Keep this proxy failure test independent of Bubblewrap. | open_code_unchanged |
| v0.1.0 | Minor | Stability & Availabili | `tests/test_e2e.py`:43 | Restore the AppJail environment when installation fails. | open_code_unchanged |
| v0.1.0 | Minor | Stability & Availabili | `tests/test_e2e.py`:156 | Restore the AppImage after the tamper test. | open_code_unchanged |
| v0.1.0 | Minor | Functional Correctness | `tests/test_portal.py`:212 | Assert that the opted-in call reached the portal. | open_code_unchanged |
| v0.1.0 | Minor | Stability & Availabili | `tests/test_portal.py`:261 | Stop only the GTK backend started for this fixture. | open_code_unchanged |
| v0.1.0 | Minor | Functional Correctness | `tests/test_runner.py`:825 | The startup check can match the Bubblewrap wrapper before the app runs. | open_code_unchanged |
| v0.1.0 | Minor | Functional Correctness | `tests/test_update_e2e.py`:63 | Fail the end-to-end tests if `runner.prepare` repairs the install. | open_code_unchanged |
| v0.1.0 | Minor | Stability & Availabili | `tests/test_xwayland_e2e.py`:51 | Restore the environment if the ImageMagick fixture fails. | open_code_unchanged |
| v0.2.1 | Minor | Stability & Availabili | `src/appjail/cmd_index.py`:146 | Exclude active operations from cleanup. | open_code_unchanged |
| v0.3.0 | Minor | Stability & Availabili | `src/appjail/cmd_index.py`:81 | Keep updating other sources when the HEAD lookup fails. | open_code_unchanged |
| v0.3.0 | Minor | Stability & Availabili | `src/appjail/dbusproxy.py`:73 | Include filter allocation in startup cleanup. | open_code_unchanged |
| v0.3.0 | Minor | Functional Correctness | `src/appjail/gui/console.py`:57 | Default the GUI menu-entry confirmation to No. | open_code_unchanged |
| v0.3.1 | Minor | Functional Correctness | `src/appjail/gui/app.py`:380 | Reject busy submissions before changing pending state. | open_code_unchanged |
| v0.3.3 | Minor | Functional Correctness | `src/appjail/gui/app.py`:265 | Initialize the writable checkbox from the installed entry. | open_code_unchanged |
| v0.3.3 | Minor | Functional Correctness | `src/appjail/gui/apps.py`:43 | Long MIME types are shortened before the GUI submits them. | open_code_unchanged |
| v0.3.4 | Minor | Functional Correctness | `src/appjail/desktop.py`:296 | Check that the menu entry references the cached icon. | open_code_unchanged |
| v0.3.6 | Minor | Functional Correctness | `src/appjail/gui/apps.py`:93 | Empty limit field now shows every catalog match. | open_code_unchanged |
| v0.3.6 | Minor | Functional Correctness | `src/appjail/gui/apps.py`:94 | Long catalog URLs are cut before they reach Add. | open_code_unchanged |
| v0.4.0 | Minor | Functional Correctness | `.github/scripts/bump_tools.py`:165 | Retry PR creation when the update branch already exists. | open_code_unchanged |
| v0.4.0 | Minor | Functional Correctness | `.github/scripts/bump_tools.py`:196 | Continue with the other tool after an update fails. | open_code_unchanged |
| v0.4.0 | Minor | Functional Correctness | `.github/scripts/release_notes.py`:83 | Exclude merged PR branch commits from the custom notes. | open_code_unchanged |
| v0.4.0 | Minor | Functional Correctness | `tests/test_store.py`:33 | The mode assertion depends on the ambient umask. | open_code_unchanged |
| v0.4.0 | Minor | Functional Correctness | `tests/test_xwayland_e2e.py`:86 | Do not treat every lost X connection as the known segfault. | open_code_unchanged |
| v0.6.0 | Minor | Functional Correctness | `tests/compositors/cinnamon_dbus.py`:36 | Include the screenshot filename in the GNOME arguments. | open_code_unchanged |
| v0.6.0 | Minor | Functional Correctness | `tests/test_camera_portal.py`:48 | A stale socket can make both camera portal tests skip silently. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `.github/scripts/check_platforms.py`:82 | The new-platform issue tells maintainers to pin the runner. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/decisions/desktop/a11y-bus.md`:29 | Include the other session-bus permissions. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/decisions/desktop/a11y-bus.md`:36 | Correct the `org.a11y` refusal claim. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/decisions/desktop/url-handlers.md`:96 | Links are dropped after about 15 seconds of refused forks. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/decisions/isolation/host-view.md`:27 | Correct the measured-system list. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/develop/a11y-evidence.md`:70 | Keep the listener active for the raw-bus comparison. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/develop/a11y-evidence.md`:120 | Test the deregistration broadcast before reporting its removal. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/develop/host-view-evidence.md`:177 | Add the text-screen-trained htop run. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/develop/url-handler-evidence.md`:40 | Label this table as the pre-relay baseline. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/develop/url-handler-evidence.md`:266 | Qualify the unchanged-URL conclusion. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/guide/menu-entry.md`:37 | Distinguish local file URLs from refused schemes. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/guide/permissions.md`:39 | Clarify how to start the debugger. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/reference/commands.md`:33 | The `--scheme` row says every granted scheme gets registered. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/reference/commands.md`:70 | Distinguish terminal input from piped input. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/reference/output.md`:8 | Describe the status for relayed links. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/reference/permissions.md`:25 | Describe the accessibility grant's additional effects. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/acquisition/untrusted-text.md`:33 | Describe filtering per stream. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/desktop/dbus.md`:54 | Distinguish the accessibility names that are refused. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/desktop/dbus.md`:77 | Document that other connections remain visible. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/desktop/index.md`:72 | Include the accessibility proxy's other permitted effects. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/desktop/menu-entries.md`:35 | Qualify when links use the relay. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/isolation/bubblewrap.md`:77 | State when terminal input is detached. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/isolation/resource-limits.md`:35 | Do not promise exit status 137 for every OOM kill. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `docs/understand/principles.md`:64 | Account for the `network_host` permission. | open_code_unchanged |
| v0.7.0 | Minor | Stability & Availabili | `src/appjail/relay.py`:177 | Unlink the link FIFO while the acquisition lock is held. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `src/appjail/store.py`:181 | Preserve best-effort cleanup for symlinks. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/a11y/run.sh`:11 | Check the selected Wayland socket before skipping startup. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/hostview/matrix.py`:181 | Relative paths under a host-path working directory are dropped from variant B. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/hostview/matrix.py`:246 | Retain the app's seccomp filter during measurements. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_limits.py`:290 | Fail the scope cleanup test when `systemctl` fails. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_open.py`:73 | Test query rejection with an existing file. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_private_audio.py`:214 | Compare samples from the same recording interval. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_private_audio.py`:214 | Check that the reference recorder captured samples before skipping. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_relay_stress.py`:121 | Check the supervisor's framing limit independently of the host limit. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_relay_stress.py`:229 | Make the contenders attempt acquisition while the holder is active. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_relay_stress.py`:265 | Compare delivered links with the exact links the workers generated. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_relay_stress.py`:938 | The flood test never observes task-limit exhaustion. | open_code_unchanged |
| v0.7.0 | Minor | Functional Correctness | `tests/test_relay.py`:182 | The early-link test relies on timing, not on the marker. | open_code_unchanged |
| v0.7.1 | Minor | Functional Correctness | `src/appjail/gui/app.py`:525 | Set the focused item before moving keyboard focus into the tree. | open_code_unchanged |
| v0.7.1 | Minor | Stability & Availabili | `src/appjail/gui/app.py`:664 | Open the portal dialog after the polling callback returns. | open_code_unchanged |
| v0.7.1 | Minor | Functional Correctness | `src/appjail/gui/dialogs.py`:375 | Restore the parent dialog's grab after a nested dialog closes. | open_code_unchanged |
| v0.7.1 | Minor | Stability & Availabili | `tests/test_gui_smoke.py`:376 | Wait for Xvfb readiness instead of sleeping. | open_code_unchanged |
| v0.7.3 | Minor | Stability & Availabili | `src/appjail/desktop.py`:345 | An icon write failure can stop `add --desktop` and `update`. | open_code_unchanged |
| v0.7.3 | Minor | Functional Correctness | `src/appjail/permargs.py`:235 | Validate the final environment table before installation I/O. | open_code_unchanged |
| v0.7.3 | Minor | Functional Correctness | `tests/test_cli_update.py`:207 | Assert the installed version in the archived-update test. | open_code_unchanged |
| v0.7.3 | Minor | Functional Correctness | `tests/test_private_audio.py`:421 | The settled check can pass on a transient two-node graph. | open_code_unchanged |
| v0.2.0 | Minor | Stability & Availabili | `src/appjail/cmd_index.py`:142 | An AM fetch failure stops `index update` before the remaining sources. | open_code_unchanged |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/cmd_updateimage.py`:102 | Check the supplied hash before reporting an identical replacement as current. | open_code_unchanged |
| v0.2.0 | Minor | Functional Correctness | `.github/workflows/build-dist.yml`:29 | Normalize the tag before checking the sdist filename. | open_code_unchanged |
| v0.2.0 | Minor | Stability & Availabili | `src/appjail/index.py`:49 | Add a tiebreaker to the sort key, or `search` raises `TypeError` on case-variant names. | open_code_unchanged |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/catalog.py`:119 | Keep serialized catalogs within the supported document limit. | open_code_unchanged |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/desktop.py`:210 | Read the actual `--rw` option, not a substring of `Exec`. | open_code_unchanged |
| v0.2.0 | Minor | Stability & Availabili | `src/appjail/imagesrc.py`:52 | A swapped-in FIFO can break `add --file` during the copy. | open_code_unchanged |
| v0.2.0 | Minor | Stability & Availabili | `src/appjail/catalog.py`:51 | Reject strings that cannot be encoded as UTF-8. | open_code_unchanged |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/desktop.py`:286 | Protect icons when the matching entry is not owned. | open_code_unchanged |
| v0.5.0 | Minor | Stability & Availabili | `src/appjail/audiojail.py`:231 | The final audio check can accept a graph after the Pulse socket is gone. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `src/appjail/audiomode.py`:108 | Explicit `audio_mode = pulse` with no Pulse socket gives silent no sound. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `src/appjail/cmd_addimage.py`:114 | Describe the private-start exception in the download summary. | open_code_unchanged |
| v0.5.0 | Minor | Stability & Availabili | `src/appjail/runtimejail.py`:300 | Keep the app launch working when a camera is unplugged. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `tests/test_private_audio.py`:262 | Require a readable graph before asserting that no camera is visible. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `.githooks/commit-msg`:12 | The commit-msg hook misses forbidden text on `#` lines that CI rejects. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `.github/scripts/bump_tools.py`:198 | Report failed branch cleanup instead of promising a retry. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `.github/scripts/commit_hygiene.py`:38 | Commit bodies containing U+0001 bypass the hygiene check. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/files.md`:17 | Explain how to downgrade a writable grant. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/files.md`:48 | Limit the stated key-file protection to the home directory. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/stylesheets/appjail.css`:10 | Link hover and focus text in the default scheme falls below 4.5:1 contrast. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/evidence.md`:51 | Describe the optional quarantine hash check. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/jailed-steps.md`:39 | Separate catalog redirect handling from app handling. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/manifest.md`:48 | Document when manifest history is unavailable. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/catalog/index.md`:35 | State the limit on displayed source changes. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/audio.md`:42 | Describe fallback without a usable host socket. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/index.md`:30 | Show the `full_wayland` exception. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/index.md`:45 | Show the Pulse mode microphone exception. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/index.md`:50 | Show the `network_host` path. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/index.md`:72 | Qualify the diagram's restrictions for opt-in grants. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/portals.md`:46 | Describe removal's portal-cleanup failure case. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/isolation/index.md`:65 | Include one-run grants in the diagram caption. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/isolation/seccomp.md`:43 | Qualify the `clone3` restriction. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/principles.md`:7 | Distinguish pinned helpers from application code. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/principles.md`:49 | Describe the host-side metadata parsing. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/principles.md`:70 | State the quarantine exceptions. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/principles.md`:79 | Qualify the candidate-hash guarantee. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/updates/blocks.md`:8 | Describe a block as preventing installation, not all side effects. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/updates/blocks.md`:15 | Limit remove-and-add recovery to owner or evidence changes. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/updates/url-and-file.md`:29 | Qualify when `--verify` forces a download. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/index.md`:63 | The figure caption says every failed check stops the install. Attestation failures do not. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/jailed-steps.md`:39 | Describe the conditional Content-Length check. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/manifest.md`:46 | Qualify the update failure guarantee. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/sources.md`:40 | Describe `--prerelease` as allowing prereleases. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/portals.md`:24 | Include the single-file grant alternative. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/isolation/filesystem.md`:41 | Limit the symlink guarantee to `AppRun`. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `README.md`:55 | The install step fails on a fresh supported system. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `SECURITY.md`:18 | Give reporters a way to provide the manifest. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `SECURITY.md`:40 | Clarify the baseline for tier 5. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `src/appjail/audiojail.py`:65 | Use the same executable paths for detection and startup. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `src/appjail/audiomode.py`:108 | `--deny mic` has no effect in `audio_mode = "pulse"`, and the CLI does not report this. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `src/appjail/cmd_update.py`:144 | Check the selected file before declaring the app current. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/acquisition/attestations.md`:17 | The decision does not hold for tier-1 updates. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/acquisition/evidence-tiers.md`:19 | Limit the same-account claim to pinned GitHub sources. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/acquisition/private-redirects.md`:7 | Document the host-network fallback. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/desktop/audio-graph.md`:25 | Document when microphone fallback is unavailable. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/develop/source-tour.md`:18 | Qualify the terminal-filtering guarantee. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/develop/source-tour.md`:67 | Describe the file and URL evidence paths separately. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/develop/testing.md`:33 | Explain recovery from a failed image verification. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/develop/testing.md`:85 | Distinguish image refusal from tree recovery. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/dbus.md`:58 | Warn that the single-instance name can be refused. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/installing.md`:46 | Correct the helper-tool sentence. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/menu-entry.md`:14 | Correct the menu-entry Exec and multi-file statements. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/searching.md`:28 | The catalog redirect note omits the private-URL exception. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/updates.md`:13 | Document the hash needed to complete a URL update. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/reference/commands.md`:5 | List the confirmation exceptions. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/reference/files.md`:35 | Clarify when the session-bus fallback applies. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/wayland.md`:15 | The clipboard sentence states a stronger guarantee than the core protocol gives. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/isolation/index.md`:28 | Qualify the restrictions in the diagram. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/principles.md`:25 | Limit the claim about fetching code to self-updates. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/problem.md`:60 | Exclude file updates from the quarantine claim. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/catalog/strict-data.md`:13 | Describe the limits on the update review. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/desktop/camera.md`:10 | Document the GPU exception to the sysfs limit. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/isolation/default-grants.md`:13 | Qualify the microphone grant for Pulse mode. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/isolation/refused-paths.md`:9 | Limit the claim to known secret paths. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/updates/quarantine.md`:17 | Qualify the tier 4 hash comparison. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `tests/compositors/clipboard.py`:190 | Report restricted-socket errors instead of testing the full socket. | open_code_unchanged |
| v0.5.0 | Minor | Stability & Availabili | `tests/compositors/probe.py`:100 | Preserve binary output types when a subprocess fails. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `tests/compositors/shared_connection.py`:92 | Service errors are recorded as blocked calls. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `tests/compositors/shared_connection.py`:127 | Report bus-discovery failures instead of successful empty measurements. | open_code_unchanged |
| v0.5.0 | Minor | Functional Correctness | `tests/vm/docs.sh`:7 | Serve the copied site over HTTP for host viewing. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `.github/scripts/check_platforms.py`:78 | Use a release identity that does not include the target. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `.github/scripts/check_platforms.py`:115 | Check beyond the latest 200 issues before creating a report. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `docs/decisions/project/flatpak-comparison.md`:23 | Include the Pulse audio mode. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `src/appjail/history.py`:57 | Handle an ignore file that cannot be decoded. | open_code_unchanged |
| v0.6.1 | Minor | Stability & Availabili | `src/appjail/store.py`:64 | Allow concurrent creation of the lock directory. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `CLAUDE.md`:9 | The network rule for the tooling container omits `image`. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `docs/decisions/deferred.md`:34 | Correct the Webcamoid camera result. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `docs/understand/acquisition/jailed-steps.md`:84 | Qualify the DNS-rebinding protection. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `docs/understand/desktop/wayland.md`:39 | Distinguish Cinnamon 6.8 from Cinnamon 6.4. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `docs/decisions/project/flatpak-comparison.md`:26 | Qualify the key-file protection. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `docs/develop/writing-docs.md`:10 | Add the tooling-image setup command. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `tests/container/run.sh`:25 | Non-root callers can fail `run.sh check` on a copied worktree. | open_code_unchanged |
| v0.6.1 | Minor | Stability & Availabili | `src/appjail/cmd_updateimage.py`:254 | Give each update its own temporary file. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `src/appjail/fetcher.py`:96 | Scoped link-local IPv6 literals lose their zone before connecting. | open_code_unchanged |
| v0.6.1 | Minor | Functional Correctness | `src/appjail/runner.py`:59 | Notify desktop callers when the app-lock wait expires. | open_code_unchanged |
| v0.6.1 | Minor | Stability & Availabili | `src/appjail/runner.py`:60 | A launch can delete the tree of a running app. | open_code_unchanged |
| v0.1.2 | Major | Functional Correctness | `src/appjail/cmd_portals.py`:26 | Allow grant cleanup after app removal. | changed_likely_open |
| v0.3.4 | Major | Stability & Availabili | `src/appjail/grants.py`:91 | Allow users to remove newly refused grants. | changed_likely_open |
| v0.6.0 | Minor | Security & Privacy | `docs/reference/policy.md`:54 | Refuse `JAVA_TOOL_OPTIONS` like the other loader hooks. | changed_likely_open |
| v0.7.0 | Major | Stability & Availabili | `docs/guide/gui.md`:18 | Closing the window can end apps that write output later. | changed_likely_open |
| v0.5.0 | Minor | Security & Privacy | `.github/scripts/commit_hygiene.py`:29 | Do not exempt personal addresses that contain `noreply`. | changed_likely_open |
| v0.5.0 | Major | Functional Correctness | `docs/index.md`:32 | Describe the host-side processing and extraction mounts. | changed_likely_open |
| v0.5.0 | Major | Stability & Availabili | `docs/guide/gui.md`:17 | Apps that write output after the window closes can stop. | changed_likely_open |
| HEAD | Minor | Architecture (cross-cu | `(cross-cutting)` |  | open_at_head |
| HEAD | Minor | Architecture (cross-cu | `(cross-cutting)` |  | open_at_head |
| HEAD | Minor | Architecture (cross-cu | `(cross-cutting)` |  | open_at_head |
| HEAD | Minor | Architecture (cross-cu | `(cross-cutting)` |  | open_at_head |
| HEAD | Minor | Architecture (cross-cu | `(cross-cutting)` |  | open_at_head |
| HEAD | Minor | Architecture (cross-cu | `(cross-cutting)` |  | open_at_head |
| v0.6.0 | Minor | Functional Correctness | `tests/compositors/focus_steal.py`:124 | Keep untestable focus trials inconclusive. | open_code_unchanged |
| v0.6.0 | Minor | Functional Correctness | `docs/decisions/isolation/refused-paths.md`:14 | Enforce or qualify the mount-point exception. | open_code_unchanged |
| v0.1.0 | Minor | Data Integrity & Integ | `src/appjail/manifest.py`:415 | Give each manifest writer a unique temporary file. | changed_likely_open |
| v0.1.0 | Minor | Data Integrity & Integ | `tests/test_runner.py`:324 | Put the isolation sentinel in a fixture-owned home. | changed_likely_open |
| v0.2.1 | Minor | Data Integrity & Integ | `tests/test_cmd_index.py`:374 | An interrupted install can replace the rollback catalog. | changed_likely_open |
| v0.3.2 | Minor | Data Integrity & Integ | `README.md`:295 | Qualify the owner-change warning for conflict entries. | changed_likely_open |
| v0.4.0 | Minor | Data Integrity & Integ | `DESIGN.md`:67 | Qualify the permissions field guarantee. | changed_likely_open |
| v0.6.0 | Minor | Data Integrity & Integ | `src/appjail/gui/dialogs.py`:274 | Preserve trailing spaces in environment values. | changed_likely_open |
| v0.5.0 | Minor | Data Integrity & Integ | `docs/reference/commands.md`:165 | Document the exit status of a declined update. | changed_likely_open |
| v0.1.0 | Minor | Stability & Availabili | `src/appjail/appimage.py`:132 | Make directories accessible before traversal. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `src/appjail/appimage.py`:193 | Recover from inaccessible directories during removal. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `src/appjail/cmd_update.py`:109 | Stop the batch when the attestation lookup hits a rate limit. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `src/appjail/jail.py`:215 | Check the watched directory when the child exits. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `src/appjail/cmd_apps.py`:74 | Report incomplete removal before deleting the manifest. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `src/appjail/cmd_update.py`:30 | Skip the repository lookup for pinned apps. | changed_likely_open |
| v0.1.0 | Minor | Stability & Availabili | `src/appjail/dbusproxy.py`:90 | Close the readiness descriptor when proxy startup fails. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `src/appjail/index.py`:147 | Sort by rank without comparing `Entry` objects. | changed_likely_open |
| v0.1.0 | Minor | Stability & Availabili | `src/appjail/runner.py`:60 | Concurrent first launches of one app can break each other's extraction. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `tests/test_index_e2e.py`:54 | Initialize the pinned snapshot in this test's setup. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `tests/vm/create.sh`:32 | Preserved guests fail SSH silently after the key rename. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `DESIGN.md`:43 | Distinguish owner-account identity from repository identity. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `DESIGN.md`:169 | The update install does commit the manifest, so DESIGN.md:169 is wrong. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `README.md`:23 | Disclose the download jail's host-network fallback. | changed_likely_open |
| v0.1.0 | Minor | Functional Correctness | `README.md`:24 | Disclose the unrestricted Wayland fallback. | changed_likely_open |
| v0.1.2 | Minor | Functional Correctness | `README.md`:62 | The `pip install --user` alternative fails on Debian 13. | changed_likely_open |
| v0.1.2 | Minor | Functional Correctness | `README.md`:129 | Separate the talk and ownership restrictions in the D-Bus row. | changed_likely_open |
| v0.1.2 | Minor | Stability & Availabili | `src/appjail/portal.py`:146 | A document deleted during enumeration aborts the whole grant listing. | changed_likely_open |
| v0.2.1 | Minor | Functional Correctness | `src/appjail/cmd_index.py`:33 | Preserve the complete installation command in search output. | changed_likely_open |
| v0.2.2 | Minor | Functional Correctness | `DESIGN.md`:6 | Clarify that downloaded code can run in a jail. | changed_likely_open |
| v0.2.2 | Minor | Functional Correctness | `DESIGN.md`:104 | Limit the rollback guarantee to the swap. | changed_likely_open |
| v0.2.2 | Minor | Functional Correctness | `DESIGN.md`:105 | Describe the ranged GET used for the size check. | changed_likely_open |
| v0.2.2 | Minor | Functional Correctness | `README.md`:152 | Distinguish talking to a name from owning it. | changed_likely_open |
| v0.3.0 | Minor | Functional Correctness | `src/appjail/grants.py`:151 | Keep existing grants removable after the policy change. | changed_likely_open |
| v0.3.1 | Minor | Functional Correctness | `DESIGN.md`:212 | DESIGN.md says "all" defers the menu entry, but the code adds it at once. | changed_likely_open |
| v0.3.3 | Minor | Functional Correctness | `src/appjail/cmd_desktop.py`:36 | Print long file-type lists across multiple output calls. | changed_likely_open |
| v0.3.6 | Minor | Stability & Availabili | `src/appjail/gui/app.py`:254 | Read portal grants outside the Tk thread. | changed_likely_open |
| v0.4.0 | Minor | Functional Correctness | `DESIGN.md`:155 | State when Landlock is available. | changed_likely_open |
| v0.4.0 | Minor | Stability & Availabili | `src/appjail/store.py`:70 | Tolerate concurrent creation of shared parent directories. | changed_likely_open |
| v0.6.0 | Minor | Functional Correctness | `docs/understand/desktop/wayland.md`:39 | Limit the Cinnamon statement to version 6.4. | changed_likely_open |
| v0.6.0 | Minor | Functional Correctness | `src/appjail/cmd_apps.py`:172 | Check that the private home was deleted before reporting success. | changed_likely_open |
| v0.6.0 | Minor | Functional Correctness | `tests/test_private_audio.py`:390 | An unplug probe that fails can pass the audio-graph checks. | changed_likely_open |
| v0.7.0 | Minor | Functional Correctness | `docs/reference/files.md`:59 | `AT_SPI_BUS_ADDRESS` is accepted in `[env]`, but the reference says it is reserved. | changed_likely_open |
| v0.7.1 | Minor | Functional Correctness | `src/appjail/gui/app.py`:165 | Preserve the user's palette choice when the probe finishes. | changed_likely_open |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/cmd_update.py`:107 | Keep desktop refresh errors separate from the update result. | changed_likely_open |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/desktop.py`:147 | Preserve the package import context in the fallback launcher. | changed_likely_open |
| v0.2.0 | Minor | Stability & Availabili | `src/appjail/desktop.py`:267 | SVG icon conversion timeouts abort the whole install. | changed_likely_open |
| v0.2.0 | Minor | Functional Correctness | `README.md`:172 | Document when a waiting URL update needs `--sha256` again. | changed_likely_open |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/cmd_add.py`:191 | An unwritable applications directory makes `add --desktop` report a failed add after the app is installed. | changed_likely_open |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/cmd_apps.py`:69 | Detect entries whose app directory is missing. | changed_likely_open |
| v0.2.0 | Minor | Stability & Availabili | `src/appjail/cmd_open.py`:28 | A hung notification can hide the file-open error. | changed_likely_open |
| v0.2.0 | Minor | Functional Correctness | `src/appjail/cmd_open.py`:49 | Notify users about manifest and filesystem failures. | changed_likely_open |
| v0.2.0 | Minor | Functional Correctness | `README.md`:112 | Document the full-download fallback. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/untrusted-text.md`:26 | Qualify the claim that every line is cleaned. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/desktop/audio.md`:39 | Qualify the PulseAudio refusal guarantee. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/isolation/filesystem.md`:57 | Limit the filename protection claim to the home directory. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/develop/ci-release.md`:9 | Correct the push triggers. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/understand/acquisition/jailed-steps.md`:10 | Qualify the claim that downloaded code never runs. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/develop/assessing-compositors.md`:60 | Use `weston-nested` for the Weston clipboard check. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/develop/source-tour.md`:154 | Add boolean permissions to both registries. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/appearance.md`:15 | Correct the claim that no host variable reaches the app. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/reference/output.md`:8 | Document the exit-status exception for `run`. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/reference/output.md`:16 | Document the desktop confirmation's Yes default. | changed_likely_open |
| v0.5.0 | Minor | Functional Correctness | `docs/decisions/desktop/menu-entries.md`:12 | Qualify the script-type exclusion. | changed_likely_open |
| v0.6.1 | Minor | Functional Correctness | `docs/guide/troubleshooting.md`:27 | State that the command must be retried. | changed_likely_open |
| v0.6.1 | Minor | Functional Correctness | `docs/understand/principles.md`:64 | The host-network sentence omits the `network_host` grant. | changed_likely_open |
| HEAD | Minor | Performance & Scalabil | `tests/test_wlproxy_synth.py`:453 | The stalled-memory check can miss a peak that has already drained. | open_at_head |
| v0.1.0 | Minor | Maintainability & Code | `tests/test_cli_update.py`:60 | Compare saved permissions with the pre-update permissions. | open_code_unchanged |
| v0.1.0 | Minor | Maintainability & Code | `.github/workflows/pypi.yml`:4 | Replace the account username with a placeholder. | open_code_unchanged |
| v0.3.5 | Minor | Maintainability & Code | `tests/test_seccomp.py`:35 | The coverage test cannot detect a removed `clone` rule. | open_code_unchanged |
| v0.3.7 | Minor | Performance & Scalabil | `src/appjail/permargs.py`:109 | Reject an invalid `--display-size` before the GitHub asset downloads. | open_code_unchanged |
| v0.7.0 | Minor | Maintainability & Code | `tests/test_devel.py`:170 | Devel tracing assertions ignore host Yama restrictions. | open_code_unchanged |
| v0.7.0 | - | Functional Correctness | `src/appjail/cmd_desktop.py` | Exclude URL schemes from the removed-file-type report. | open_code_unchanged |
| v0.5.0 | Minor | Maintainability & Code | `docs/understand/acquisition/evidence.md`:78 | Use a primary source for trust on first use. | open_code_unchanged |
| v0.6.1 | Minor | Maintainability & Code | `docs/develop/contributing.md`:27 | Contributor-written docs get only the maintainer's copyright line. | open_code_unchanged |
| HEAD | Trivial | Architecture (cross-cu | `(cross-cutting)` |  | open_at_head |
| v0.4.0 | Minor | Maintainability & Code | `DESIGN.md`:36 | Line 36 says `channel` is GitHub-only, but only non-stable values are. | changed_likely_open |
| v0.7.2 | Minor | Maintainability & Code | `docs/develop/testing.md`:93 | Qualify the claims about what the guard denies. | changed_likely_open |
| HEAD | Trivial | Maintainability & Code | `tests/test_runner.py`:817 | Use a distinct socket in the proxy test double. | open_at_head |
| HEAD | Trivial | Maintainability & Code | `tests/test_termfilter_native.py`:146 | Check that the filter drains input after a failed write. | open_at_head |
| HEAD | Trivial | Maintainability & Code | `tests/test_wlproxy_synth.py`:603 | Run all four bad-client cases under concurrent load. | open_at_head |
| v0.1.0 | Trivial | Maintainability & Code | `tests/test_attest.py`:170 | Set a dummy host token before testing credential isolation. | open_code_unchanged |
| v0.1.0 | Trivial | Maintainability & Code | `tests/test_github.py`:115 | Test redirect refusal at the transport boundary. | open_code_unchanged |
| v0.1.0 | Trivial | Maintainability & Code | `tests/test_tools.py`:54 | Test a same-size download with the wrong digest. | open_code_unchanged |
| v0.3.6 | Trivial | Maintainability & Code | `tests/test_gui_smoke.py`:240 | Keep hit preparation in the source-to-form test. | open_code_unchanged |
| v0.7.1 | Trivial | Maintainability & Code | `tests/test_gui_smoke.py`:630 | Observe the older search callback before asserting freshness. | open_code_unchanged |
| v0.2.0 | Trivial | Maintainability & Code | `tests/test_fetcher_url.py`:118 | Make the response omit `Content-Length` in this test. | open_code_unchanged |
| v0.2.0 | Trivial | Maintainability & Code | `tests/test_manifest.py`:90 | Use URL fixtures for the URL rejection cases. | open_code_unchanged |
| v0.5.0 | Trivial | Maintainability & Code | `tests/test_pngclean.py`:94 | Keep the header square to test the decompressed-length check. | open_code_unchanged |
| v0.6.1 | Trivial | Maintainability & Code | `tests/test_fetcher_url.py`:327 | Test handler wiring through both consumers. | open_code_unchanged |
| v0.7.2 | Trivial | Maintainability & Code | `tests/test_claude_hook.py`:105 | Add multi-line and attached-option cases to the policy tables. | changed_likely_open |
| v0.2.0 | Trivial | Maintainability & Code | `tests/test_cmd_index.py`:135 | Test the non-`am` `--commit` guard, which this test does not exercise. | changed_likely_open |

## Hotspots (files with most open findings)

- `.claude/hooks/host_exec_guard.py`: 20 findings across 2 release(s)
- `README.md`: 10 findings across 7 release(s)
- `src/appjail/cmd_update.py`: 10 findings across 3 release(s)
- `tests/test_wlproxy_synth.py`: 10 findings across 1 release(s)
- `DESIGN.md`: 9 findings across 4 release(s)
- `tests/bench/bench.py`: 9 findings across 1 release(s)
- `tests/test_relay_stress.py`: 9 findings across 1 release(s)
- `native/wlfilter/wlfilter.cpp`: 8 findings across 1 release(s)
- `docs/understand/principles.md`: 7 findings across 3 release(s)
- `src/appjail/desktop.py`: 7 findings across 4 release(s)
- `src/appjail/gui/app.py`: 7 findings across 5 release(s)
- `docs/develop/wayland-proxy-design.md`: 6 findings across 1 release(s)
- `src/appjail/runner.py`: 6 findings across 4 release(s)
- `tests/wlsynth.py`: 6 findings across 1 release(s)
- `docs/reference/commands.md`: 5 findings across 2 release(s)
- `docs/understand/acquisition/jailed-steps.md`: 5 findings across 2 release(s)
- `docs/understand/desktop/index.md`: 5 findings across 2 release(s)
- `docs/understand/desktop/wayland.md`: 5 findings across 4 release(s)
- `src/appjail/cmd_apps.py`: 5 findings across 4 release(s)
- `src/appjail/cmd_index.py`: 5 findings across 3 release(s)

## Filtered out as stale or obsolete

| tag | sev | category | location | title | status |
|---|---|---|---|---|---|
| v0.1.0 | Major | Security & Privacy | `src/appjail/manifest.py`:204 | Reject writable parents of protected startup files. | changed_likely_stale |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:26 | Deny a second positional operand for `uniq`. Without that check, `uniq` can write files outside the scratch di | changed_likely_stale |
| v0.2.1 | Major | Data Integrity & Integ | `src/appjail/indexstore.py`:203 | Keep registered source directories outside the sweep. | changed_likely_stale |
| v0.1.0 | Minor | Data Integrity & Integ | `src/appjail/cmd_index.py`:15 | Read search results and commit information from one snapshot. | changed_likely_stale |
| v0.1.0 | Minor | Data Integrity & Integ | `src/appjail/cmd_index.py`:55 | An index update can install over a baseline the user did not review. | changed_likely_stale |
| v0.1.0 | Minor | Data Integrity & Integ | `src/appjail/cmd_index.py`:55 | Concurrent index updates can leave the pin on a pruned snapshot. | changed_likely_stale |
| v0.1.0 | Minor | Functional Correctness | `tests/vm/test.sh`:10 | Preserve pytest argument boundaries across SSH. | changed_likely_stale |
| v0.2.2 | Minor | Functional Correctness | `README.md`:46 | Limit the `passt` requirement to isolated networking. | changed_likely_stale |
| v0.3.7 | Minor | Functional Correctness | `src/appjail/valid.py`:14 | Validation accepts Unicode digits that the X geometry parser rejects. | changed_likely_stale |
| v0.5.0 | Minor | Functional Correctness | `docs/guide/files.md`:93 | Make the udev example match its description. | changed_likely_stale |
| v0.5.0 | Minor | Functional Correctness | `docs/compositor-assessment/ASSESSMENT.md`:378 | Describe the current unknown-interface rule. | changed_likely_stale |
| v0.1.0 | Minor | Data Integrity & Integ | `src/appjail/indexsync.py`:201 | Make interrupted snapshot publication recoverable. | obsolete_file_removed |

## Needs judgement

85 findings (cross-cutting notes and changed lines with nothing to test) are in `findings-master.json` with status `needs_judgement`; the Major ones are listed here.

| tag | sev | category | location | title | status |
|---|---|---|---|---|---|
| v0.1.0 | Major | Security & Privacy | `src/appjail/cmd_update.py`:102 | Do not skip a recorded quarantine hash when the pending candidate changes. | needs_judgement |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:71 | Do not recognize heredocs inside quoted arguments. | needs_judgement |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:195 | Reject standalone environment changes that affect later commands. | needs_judgement |
| v0.7.2 | Major | Security & Privacy | `.claude/hooks/host_exec_guard.py`:300 | Check unquoted heredoc bodies without shell quote rules. | needs_judgement |
| v0.2.1 | Major | Architecture (cross-cu | `(cross-cutting)` |  | needs_judgement |
| v0.3.0 | Major | Architecture (cross-cu | `(cross-cutting)` |  | needs_judgement |
| v0.7.2 | Major | Architecture (cross-cu | `(cross-cutting)` |  | needs_judgement |
| v0.7.2 | Major | Architecture (cross-cu | `(cross-cutting)` |  | needs_judgement |

