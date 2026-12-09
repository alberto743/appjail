# Fix list: the findings still relevant at HEAD, in priority order

Generated from `findings-prioritized.json` by `fix-list.jq`; the data come from `priority.jq` and `curation.json`. Only class A (418 findings, each confirmed by reading HEAD) is listed.

## How a finding gets its priority

The priority is about the damage if the finding is left alone, not about CodeRabbit's wording. It follows the place of the problem and CodeRabbit's own severity and category, and a few review-summary notes (no file) are placed by hand.

| Priority | What it is | Rule |
|---|---|---|
| **P1** | Shipped code or the Claude Code host guard that breaks a security or integrity guarantee, or loses or corrupts state | `src/` or `.claude/` with severity Major, or CodeRabbit category Security & Privacy or Data Integrity; plus review-summary notes about revoked grants restored, grants left behind, half-written state, a proxy or mount exposure |
| **P2** | Other defects in shipped code, the GUI, the hooks and the commit-hygiene checks | the rest of `src/`, `src/appjail/gui/`, `.githooks/`, `.github/`, the other review-summary notes |
| **P3** | Documentation that states more than the code does, and tests that can pass without testing | `docs/understand`, `docs/reference`, `docs/decisions`, README, SECURITY, CLAUDE; Major findings in `tests/` |
| **P4** | Test, tooling and development-documentation hygiene | other `tests/`, test tooling, compositor assessment, `docs/develop`, `docs/guide` |

Inside a priority the findings are grouped by area of the code and sorted by CodeRabbit's severity. Each entry has the note from `curation.json`, which says what the HEAD code does, and an "Also:" line where the same problem is in other places.

## Suggested order of work

1. **Host guard bypasses** (P1, `.claude/hooks/host_exec_guard.py`): the hard rule of CLAUDE.md depends on it. Fix by class, not one finding at a time: option abbreviations and attached options (`sed`, `sort`, `uniq`, `tree`, `rg`, `gh api`, `git -c`), the order of the substitution and `cd` checks, quoted parentheses, and path normalisation before `realpath`.
2. **Update and install integrity** (P1): the swap, its rollback, the check records and the quarantine state are written in separate steps (`install._swap_in`, `updater`, `treecheck`); group them in one change with a lock or a single record.
3. **Index store**: no lock anywhere in `indexstore.py` (`install`, `rollback`, `sweep`); one lock fixes about eight findings.
4. **Grants that outlive their owner**: portal revocation on `remove`, the `perms` rewrite that can restore a revoked grant, a scheme revoked between `open` and `run`, the handler consent bound to a name only.
5. **Manifest validation on load** (`manifest.py`, `grants.py`): strict validation makes it impossible to remove a grant that a newer version refuses; one change in the loader and the schema notes.
6. **Documentation that over-claims** (P3): the same few sentences recur (quarantine without its exceptions, host network, `network_host`, microphone in pulse mode, key files in a granted folder); fix them once in `principles.md` and the concept pages and the rest follow.
7. P2 and P4 as time allows; the test findings that leak environment variables or depend on the umask are one small helper each.

## P1: 75 findings

Breaks a security or integrity guarantee, or loses or corrupts state.

### Claude Code host guard (12)

- **Major** `.claude/hooks/host_exec_guard.py:430` `PR34:20`: Resolve write destinations before collapsing parent components.
  - _classify normalises the path with os.path.normpath before os.path.realpath, so a `link/..` component is collapsed before the symlink is seen. Read at HEAD.
- **Major** `.claude/hooks/host_exec_guard.py:872` `PR34:22`: Check substitutions in the directory where Bash runs them.
  - _check runs _substitutions over the whole text before _commands walks the cd chain, so $(...) bodies are analysed from the starting directory.
- **Major** `.claude/hooks/host_exec_guard.py:678` `PR37:3`: Ask when the `awk` program is not known.
  - _awk scans the literal argument; a $var program text is scanned unexpanded and AWK_RISK sees only the reference.
- **Major** `.claude/hooks/host_exec_guard.py:432` `PR34:21`: Check actual glob destinations before allowing writes.
  - _classify calls realpath on the unexpanded word; a glob inside a scratch path is not expanded, so a matching directory symlink is not seen.
- **Major** `.claude/hooks/host_exec_guard.py:748` `PR37:5`: Apply protected-descendant checks to recursive copies.
  - _files sets recursive only for mv and rm -r; cp -a or -R into a directory is not treated as recursive, so the protected-descendant check is not applied.
- **Major** `.claude/hooks/host_exec_guard.py:921` `PR37:9`: Relative script names resolve from the project root, not the Bash directory.
  - The hook starts every check with the project root as cwd and keeps nothing between Bash calls, while Claude Code keeps a successful cd.
- **Major** `.claude/hooks/host_exec_guard.py:223` `PR32:5`: Replace the per-tool denylist for the `READ_ONLY` utilities with exact option allowlists.
  - sort checks startswith of --compress-program, -o and --output: the abbreviation --out is not matched; uniq has no operand check; READ_ONLY is still a denylist. Also: The same abbreviation problem applies to every denylisted long option: FIND_DENY, rg --pre and GIT_DENY (PR32:7).
- **Major** `.claude/hooks/host_exec_guard.py:217` `PR32:6`: Check the arguments that Bash will supply to restricted tools.
  - VARIABLE only matches $NAME and ${NAME}; -${PWD:+delete} stays literal in the argument list and FIND_DENY does not match it. No test uses a parameter-expansion operator.
- **Major** `.claude/hooks/host_exec_guard.py:250` `PR32:7`: Option matching in the git denylist misses attached values and long-option abbreviations, so those forms still run programs.
  - _git compares the text before = with GIT_DENY[sub] exactly: attached short values (-x<cmd>) and long-option abbreviations are not matched.
- **Major** `.claude/hooks/host_exec_guard.py:262` `PR32:8`: Attached short-option values bypass the `gh api` read-only check.
  - The gh api check matches -X, -f, -F exactly and only the long options with `=`; `-XPOST` or `-fkey=value` pass.
- **Major** `.claude/hooks/host_exec_guard.py:294` `PR32:10`: An unexpected exception in the hook lets a denied command run.
  - main() has no try/except: an unexpected exception exits non-zero without a deny decision, and a non-blocking hook error lets the command run.
- **Major** `.claude/hooks/host_exec_guard.py:26` `PR32:0`: Deny a second positional operand for `uniq`. Without that check, `uniq` can write files outside the scratch directory.
  - uniq is in READ_ONLY and host_exec_guard.py has no uniq operand check (only sort, printf, find, rg, tree): `uniq in ~/.bashrc` is not stopped.

### catalog and index (8)

- **Major** `src/appjail/cmd_index.py:23` `PR5:2`: Quote the catalog URL in the printed `appjail add` command.
  - cmd_index.add_hint prints `appjail add --url <target>` with the catalog's text unquoted; a catalog is untrusted and a terminal user may paste the line.
- **Major** `src/appjail/indexstore.py:193` `PR5:5`: Preserve the displaced catalog until rollback commits.
  - indexstore.rollback writes current.json with the previous catalog before previous.json; an interruption between the two leaves two copies of the older catalog.
- **Major** `src/appjail/indexstore.py:24` `PR8:12`: Migrate existing sources before reserving `appjail-db`.
  - sources() raises IndexProblem for a registered source named appjail-db, so a saved registration of that name from an older version breaks every index command; there is no migration. Affects only users who had used that name.
- **Major** `src/appjail/indexstore.py:100` `PR6:15`: Serialize registry read-modify-write operations.
  - register and unregister read sources.json, change it and write it back with no inter-process lock.
- **Major** `src/appjail/indexstore.py:58` `PR4:33`: Reserve the registry filenames as source names.
  - SOURCE_RE accepts names such as sources.json, which collides with the registry file (source directories and registry share index/). The .new temporary name of the report is no longer used, but the namespace is still shared.
- **Minor** `src/appjail/catalog.py:129` `PR5:1`: Do not truncate source identifiers before validation.
  - catalog._app cleans the source with textsafe.clean(…, SOURCE_MAX), which cuts at the limit and appends an ellipsis, then parse_source validates the altered text.
- **Minor** `src/appjail/cmd_index.py:55` `PR1:26`: An index update can install over a baseline the user did not review.
  - indexstore has no lock at all (no flock in indexstore.py or cmd_index.py); review_and_install reads the current snapshot, asks, then install() writes, so a rollback or another update between the preview and the install is not noti… Also: indexstore.rollback (three separate writes: current.json, previous.json, state.json) and cmd_index.cmd_index_update over several sources
- **Minor** `src/appjail/cmd_index.py:55` `PR1:27`: Concurrent index updates can leave the pin on a pruned snapshot.
  - indexstore.install and rollback are read-modify-write sequences over current.json, previous.json and state.json with no lock, so two concurrent runs can interleave them. Also: indexstore.rollback

### commands and desktop integration (10)

- **Major** `src/appjail/permargs.py:101` `PR17:9`: `perms --deny mic` saves a pulse-mode app without disclosing that capture stays available.
  - Same code as PR17:67: the warning is skipped when the app was already in pulse mode.
- **Major** `src/appjail/cmd_apps.py:157` `PR1:23`: Prevent permission edits and updates from overwriting each other.
  - cmd_perms dumps the manifest it loaded before the confirmation, with no app_lock and no re-read, so an update that lands in between is overwritten (and the reverse for update). Also: The same load, confirm, dump pattern exists in cmd_desktop (file types, schemes) and cmd_portals-related edits
- **Major** `src/appjail/history.py:55` `PR1:33`: Keep unrelated manifest edits out of AppJail's history commits.
  - history.record stages everything with git add -A, so a manifest edited by another process lands in the commit of an unrelated operation.
- **Major** `src/appjail/cmd_open.py:22` `PR6:6`: Preserve the selected file when resolving symlinks.
  - file_spec still uses os.path.normpath on the joined path, which collapses link/.. lexically before binding. Also: src/appjail/cmd_open.py file_spec and any other --file or --rw normalisation (grants.py dirs)
- **Minor** `src/appjail/cmd_apps.py:101` `PR8:1`: Attempt permission-store cleanup separately from document cleanup.
  - revoke_portal_grants runs revoke_documents and forget_permissions in one try; a failure in the first skips the second.
- **Major** `src/appjail/linger.py:31` `PR12:2`: Keep unreaped processes in the lifetime check.
  - linger's live() skips zombie entries and reads /proc once per round, so a child forked between the listing and the stat is not seen.
- **Major** `src/appjail/cmd_open.py:85` `PR30:29`: Make the relay decision atomic with launch ownership.
  - cmd_open sends links only if relay.send finds a FIFO; runner.launch then starts the app even when relay.serving yields None because another launch won the FIFO, so two simultaneous link opens can start two instances.
- **Major** `src/appjail/cmd_portals.py:26` `PR3:2`: Allow grant cleanup after app removal.
  - cmd_portals still aborts with `unknown app` when the manifest is gone, so grants of a removed app cannot be revoked.
- **Minor** `src/appjail/desktop.py:384` `PR8:4`: Protect an existing icon before replacing or deleting it.
  - install_gui checks only the entry's ownership, then overwrites the icon file; remove_gui deletes the icon only when the entry is ours but never checks that the icon is ours.
- **Minor** `src/appjail/cmd_open.py:47` `PR30:28`: Preserve filename bytes when decoding file URLs.
  - classify decodes file: URLs with urllib.parse.unquote, which replaces invalid UTF-8 with U+FFFD instead of preserving the bytes.

### install, update and integrity (15)

- **Major** `src/appjail/runner.py:115` `PR34:6`: The re-extraction branch records a snapshot taken after the hash, so a changed AppImage can be accepted without a hash check.
  - full_check takes a second treecheck.snapshot after re-extraction (line 114) and writes it with the pin, so an image changed after the hash is recorded as verified.
- **Major** `src/appjail/install.py:147` `PR35:8`: Verify the image after taking the metadata that will be cached.
  - swap_in takes treecheck.snapshot after the image and tree are in place, with the image hashed earlier by the caller; a change between that hash and the snapshot is recorded as verified.
- **Major** `src/appjail/appimage.py:75` `PR35:6`: The metadata check can miss changes made through a shared mapping after a full check.
  - The tree check trusts ctime for writes through a shared mapping, which POSIX does not guarantee to update at once; documented as a guarantee in docs/decisions/isolation/tree-check.md. Also: docs/decisions/isolation/tree-check.md and docs/understand/isolation/ state the ctime guarantee
- **Major** `src/appjail/runner.py:90` `PR35:9`: A failed `verify` leaves a record that lets later starts skip the pin check.
  - full_check raises RunError on a pin mismatch before touching the check record and cmd_verify does nothing more, so the metadata record survives a failed verify until FULL_CHECK_INTERVAL.
- **Major** `src/appjail/updater.py:31` `PR1:15`: Give distinct digestless assets separate quarantine clocks.
  - candidate_key for a digestless asset is tag, publication time and size, so two same-size assets of one release share a quarantine.
- **Major** `src/appjail/cmd_update.py:107` `PR1:4`: Save the restarted clock and replacement hash together.
  - cmd_update.install_release still runs clear_pending, note_seen and record_hash as three separate writes in the changed-during-quarantine branch, and wait_in_quarantine writes note_seen and record_hash as two separate writes; a kil… Also: cmd_update.py:76-90 and 160-170 (wait_in_quarantine and the first-seen path); cmd_updateimage.py clear_pending calls at 199, 232 and 272
- **Major** `src/appjail/cmd_update.py:123` `PR1:6`: Keep the original install backups if rollback fails.
  - install._swap_in restores in a plain loop: if one os.replace fails, the remaining backups and the marker restores never run and the exception hides the original failure; the same function serves add and every update path. Also: cmd_updateimage.py:69 and install.py add path both rely on this single restore loop
- **Major** `src/appjail/treecheck.py:44` `PR35:11`: Bound the timestamp-guard wait.
  - treecheck.snapshot sleeps wait/1e9 seconds with no cap; a ctime a day ahead (clock set back) sleeps about a day under the app lock, for up to three rounds.
- **Major** `src/appjail/cmd_update.py:64` `PR1:29`: Allow a digestless candidate to prove tier 1 after download.
  - update_github sets attested only when the asset has a GitHub digest and has_attestation succeeds, then blocks a tier 1 app before any download; a digestless candidate cannot prove tier 1 after download as add does.
- **Major** `src/appjail/cmd_updateimage.py:252` `PR4:16`: Enforce quarantine after a successful `--verify` comparison.
  - download_and_decide calls conclude as soon as a full download matches the pending digest, which --verify can reach before the quarantine is over.
- **Major** `src/appjail/cmd_addimage.py:68` `PR4:6`: Enforce the local file limit while copying.
  - add --file and update --file copy with shutil.copyfile and compare sizes afterwards; the staging filesystem is filled before the check. Also: src/appjail/cmd_addimage.py and cmd_updateimage.py (both copy the user's file)
- **Major** `src/appjail/runner.py:249` `PR17:10`: Use the audio fallback when the private daemon cannot start.
  - PrivateAudio starts the daemons with subprocess.Popen and only AudioUnavailable is caught by runner; an OSError from Popen is not translated.
- **Minor** `src/appjail/treecheck.py:73` `PR34:27`: Mapped writes can bypass the metadata check.
  - Same limit as PR35:6: the metadata check trusts ctime and a shared writable mapping can change content without it. Also: docs/decisions/isolation/tree-check.md
- **Minor** `src/appjail/cmd_updateimage.py:107` `PR4:15`: A plain file update can replace a tier 4 app after a concurrent promotion.
  - update_file loads the manifest once (run.m) before the prompt; the tier 4 refusal uses that copy.
- **Minor** `src/appjail/cmd_update.py:145` `PR17:5`: Pass the changed pattern to the installation context.
  - update_github builds UpdateRun(m) before apply_pattern, so run.m keeps the old pattern and install_release records it again.

### jail, grants and proxies (17)

- **Major** `src/appjail/wlproxy.py:509` `PR34:9`: Close received descriptors when filtering fails.
  - wlproxy reads fds with the data, then pair.filter.requests/events may raise Closed before peer.put takes them; the except Closed path only drops the pair, so those descriptors leak.
- **Major** `src/appjail/dbusproxy.py:151` `PR17:6`: Owner lookup errors make the launch check fail open.
  - bus_owners treats any non-zero GetNameOwner exit as no owner (found = [] when returncode != 0), including a timeout or error reply.
- **Major** `src/appjail/audiomode.py:54` `PR17:1`: Parse the Unix socket table without strict text decoding.
  - host_server reads /proc/net/unix with read_text() (strict UTF-8) and catches only OSError; UnicodeDecodeError would propagate.
- **Major** `src/appjail/dbusproxy.py:163` `PR17:7`: Owned names that also appear in `dbus_filter` skip the shared-owner check.
  - check_owners adds owned names to granted only when they are not in dbus_filter, while rules still emits --own for them, so the shared-owner check can be skipped for a name granted both ways.
- **Major** `src/appjail/fetcher.py:152` `PR4:21`: Do not treat a changed strong ETag as current based only on samples.
  - probe returns installed when size and sampled chunks match, and refresh_validators then stores the new ETag; a change outside the sampled windows is hidden from later 304 checks. Read cmd_updateimage.probe. Also: docs/decisions/updates/url-check.md should state that the fingerprint is a sample.
- **Major** `src/appjail/fetcher.py:157` `PR4:22`: Scope `304` responses to the resource that supplied the validator.
  - check() sends the stored ETag to the entry URL and treats 304 as unchanged without recording which resource issued the ETag.
- **Major** `src/appjail/fetcher.py:174` `PR4:23`: Bind all fingerprint samples to one HTTP representation.
  - check() reads the first range and later ranges with separate requests and no If-Range or ETag comparison between them.
- **Major** `src/appjail/manifest.py:163` `PR6:17`: Upgrading makes existing app manifests unloadable.
  - manifest.loads rejects a source without a kind prefix; manifests of earlier releases (source = "owner/repo") fail to load, with no migration. Only upgrades from before v0.2 are affected.
- **Major** `src/appjail/wlproxy.py:416` `PR34:8`: A full compositor backlog can stall the whole proxy loop.
  - wlproxy creates the upstream socket in blocking mode and connect()s before setblocking(False), so a full compositor backlog blocks the proxy loop.
- **Minor** `src/appjail/wlproxy.py:198` `PR36:33`: Reject a reused object ID before `_track` changes the recorded type.
  - _bind calls self._track(new, "gtk_shell1") with no check that new is unused, unlike the other tracked kinds.
- **Major** `src/appjail/jail.py:122` `PR1:10`: Handle launcher death before the watchdog opens the FIFO.
  - The Lifeline watchdog is `cat < fifo`; the open blocks until a writer exists, so a launcher that dies after spawning pasta but before the watcher opens the FIFO leaves the jail running. The launcher opens the FIFO read-write at cr…
- **Major** `src/appjail/jail.py:274` `PR16:7`: Keep timeout monitoring active until output capture finishes.
  - supervise leaves the monitor loop when the leader exits and joins the readers for 5 s only; a descendant holding the pipes open is neither killed nor limited afterwards.
- **Minor** `src/appjail/jail.py:31` `PR18:4`: Narrow the `/etc/pki` bind to trust-store paths. The full tree exposes host private keys to network-enabled apps.
  - etc_args still binds /etc/pki as a whole read-only (checked in jail.py etc binds).
- **Major** `src/appjail/grants.py:161` `PR17:8`: Keep a repair path for newly refused grants.
  - manifest.load validates grants strictly before cmd_perms applies --rm-dir, so a newly refused directory cannot be removed with perms (same cause as PR12:1).
- **Major** `src/appjail/wayland.py:204` `PR17:12`: Restore the timeout before connecting.
  - wayland._connect calls sock.connect before _list sets the timeout, so a full compositor backlog blocks the connect.
- **Major** `src/appjail/grants.py:91` `PR12:1`: Allow users to remove newly refused grants.
  - cmd_perms loads the manifest with manifest.load, which validates strictly before any change, so a newly refused grant cannot be removed with perms (same for PR8:5, PR8:18, PR12:5, PR18:13, PR16:11). Read the loader, did not run it…
- **Minor** `src/appjail/relay.py:92` `PR30:30`: Preserve accepted link bytes when decoding the FIFO.
  - relay decodes FIFO lines with decode("utf-8", "replace") while send encodes with surrogateescape.

### state, races and rollback (review-summary notes) (13)

- **Minor** (review-summary note) `PR35:16`: runner.full_check raises RunError on a pin mismatch before it touches the check record, so a previous positive
  - runner.full_check raises RunError on a pin mismatch before it touches the check record, so a previous positive record stays.
- **Minor** (review-summary note) `PR1:58`: The update writes the permissions of the manifest it loaded before the confirmation.
  - The update writes the permissions of the manifest it loaded before the confirmation.
- **Minor** (review-summary note) `PR1:59`: install.swap_in replaces tree, image, markers and manifest in separate steps, so a kill between them leaves th
  - install.swap_in replaces tree, image, markers and manifest in separate steps, so a kill between them leaves the old manifest with a new image.
- **Minor** (review-summary note) `PR1:60`: indexstore register, install and rollback take no lock and update the recorded commit separately from the tree
  - indexstore register, install and rollback take no lock and update the recorded commit separately from the tree used by search.
- **Minor** (review-summary note) `PR3:6`: The same revoke step in cmd_apps can fail and remove still deletes the manifest.
  - The same revoke step in cmd_apps can fail and remove still deletes the manifest.
- **Minor** (review-summary note) `PR8:16`: cmd_apps.revoke_portal_grants runs the document and the PermissionStore steps in one try, so a failure of the 
  - cmd_apps.revoke_portal_grants runs the document and the PermissionStore steps in one try, so a failure of the first skips the second.
- **Minor** (review-summary note) `PR8:17`: indexstore replaces current.json and state.json in two writes with no lock.
  - indexstore replaces current.json and state.json in two writes with no lock.
- **Minor** (review-summary note) `PR18:10`: cmd_apps perms dumps the manifest read before the edit with no lock, so a concurrent revoke can be undone.
  - cmd_apps perms dumps the manifest read before the edit with no lock, so a concurrent revoke can be undone.
- **Minor** (review-summary note) `PR18:11`: jail.ETC_DIRS binds the whole of /etc/pki, not only the trust data.
  - jail.ETC_DIRS binds the whole of /etc/pki, not only the trust data.
- **Minor** (review-summary note) `PR30:53`: cmd_open validates links against the schemes it loaded, and runner.launch loads the manifest again later, so a
  - cmd_open validates links against the schemes it loaded, and runner.launch loads the manifest again later, so a revoke in between is not seen.
- **Minor** (review-summary note) `PR4:29`: desktop entries are matched by the X-Appjail-App marker with the app name only.
  - desktop entries are matched by the X-Appjail-App marker with the app name only.
- **Minor** (review-summary note) `PR24:14`: store.refuse_if_running measures the launcher lock, as the finding describes.
  - store.refuse_if_running measures the launcher lock, as the finding describes.
- **Trivial** (review-summary note) `PR18:12`: grants._removable_media judges the path only, never whether anything is mounted there.
  - grants._removable_media judges the path only, never whether anything is mounted there.

## P2: 109 findings

Defects in shipped code that do not cross a security boundary, and the commit-hygiene checks.

### CI and release tooling (7)

- **Minor** `.github/scripts/bump_tools.py:165` `PR16:0`: Retry PR creation when the update branch already exists.
  - bump_tools.bump runs git commit, git push and gh label create through run(check=True) before open_pr; a failure after the push leaves a pushed branch with no pull request, and the next run skips that release because ls-remote find… Also: the same ls-remote check in bump() for every tool in SPECS
- **Minor** `.github/scripts/bump_tools.py:196` `PR16:1`: Continue with the other tool after an update fails.
  - bump_tools.main calls bump(name) for each tool and bump raises SystemExit for a release without a digest, so the later tool is never checked.
- **Minor** `.github/scripts/check_platforms.py:82` `PR30:0`: The new-platform issue tells maintainers to pin the runner.
  - check_platforms still tells maintainers to pin ubuntu-NN.04, against the CLAUDE.md CI rule to keep ubuntu-latest. Also: CLAUDE.md CI section and docs/develop/ci-release.md for the runner policy
- **Minor** `.github/workflows/build-dist.yml:29` `PR4:31`: Normalize the tag before checking the sdist filename.
  - build-dist.yml compares dist/appjail-${GITHUB_REF_NAME#v}.tar.gz literally; a tag such as v1.0.0-beta.1 builds as 1.0.0b1.
- **Minor** `.github/scripts/bump_tools.py:198` `PR17:18`: Report failed branch cleanup instead of promising a retry.
  - open_pr ignores the result of git push --delete (check=False) and then says the branch was deleted.
- **Minor** `.github/scripts/check_platforms.py:78` `PR24:0`: Use a release identity that does not include the target.
  - The issue title includes the project's current target (the project targets X), so a changed target changes the title and the exact-title check no longer matches a closed issue.
- **Minor** `.github/scripts/check_platforms.py:115` `PR24:1`: Check beyond the latest 200 issues before creating a report.
  - check_platforms lists issues with --limit 200.

### Claude Code host guard (6)

- **Minor** `.claude/hooks/host_exec_guard.py:900` `PR34:23`: Ask when Git cannot start.
  - tracked_unmodified.git() calls subprocess.run without catching OSError; a missing git escapes check().
- **Minor** `.claude/hooks/host_exec_guard.py:303` `PR37:0`: Keep quoted punctuation in the argument.
  - _tokens treats any token made only of punctuation characters as operators after shlex has removed the quotes, so a quoted () argument becomes two operators (fails closed: a denial).
- **Minor** `.claude/hooks/host_exec_guard.py:372` `PR37:1`: Preserve `&&` across a continuation newline.
  - After && the continuation newline is a separate token, so before is a newline and the cwd chain from cd is dropped (fails closed: an extra prompt or denial).
- **Minor** `.claude/hooks/host_exec_guard.py:699` `PR37:4`: Check the extraction directory specified by `--directory`.
  - _tar reads only -C for the extraction directory, not --directory.
- **Minor** `.claude/hooks/host_exec_guard.py:882` `PR37:7`: Preserve the inherited working directory at subshell entry.
  - At ( the next command has before equal to ( which is not in continues, so the chain cwd is cleared inside the subshell (an extra prompt).
- **Minor** `.claude/hooks/host_exec_guard.py:906` `PR37:8`: Do not prompt when only a tracked script's timestamp changes.
  - tracked_unmodified uses git diff-index --name-only HEAD, which lists stat-dirty files whose content is unchanged (an extra prompt).

### GUI (16)

- **Major** `src/appjail/gui/worker.py:30` `PR8:10`: Preserve foreground commands when the window closes.
  - App.close destroys the root at once and the command thread is a daemon thread, so a command running when the window closes is cut off in the middle. Also: The same applies to Python being killed during any multi-step write (swap_in has rollback only for exceptions)
- **Major** `src/appjail/gui/app.py:103` `PR8:6`: Limit the output processed in each poll.
  - App._drain loops while the queue is not empty with no bound, and _poll calls it for every queue before rescheduling.
- **Major** `src/appjail/gui/apps.py:37` `PR8:7`: Handle invalid UTF-8 as an unreadable manifest.
  - apps.card catches ManifestError and OSError; manifest.load can raise UnicodeDecodeError, which is neither. Also: gui/apps.py card, detail and any other manifest.load caller that catches only ManifestError and OSError
- **Major** `src/appjail/gui/worker.py:41` `PR8:11`: Keep the output reader alive after the GUI closes.
  - spawn_detached gives the app a pipe to the GUI process; the pump is a daemon thread and the pipe closes with the GUI, so a later write from the app gets SIGPIPE.
- **Major** `src/appjail/gui/theme.py:248` `PR31:4`: Scrollbar thumbs cannot be dragged.
  - Tk's ttk::scrollbar::Press (library/ttk/scrollbar.tcl, read from the upstream source) starts a drag only when the identified element matches the case-sensitive glob *thumb or *grip, and gui/theme.py names the layout element Vertic…
- **Minor** `src/appjail/gui/drawn.py:44` `PR33:1`: Bound the uncompressed size of archive members before `_open` and `_stored` read them.
  - drawn._open reads the stamp and _stored reads members with ZipFile.read, which decompresses without a bound. The archive ships inside the package, so only a damaged install is exposed.
- **Minor** `src/appjail/gui/dialogs.py:274` `PR18:3`: Preserve trailing spaces in environment values.
  - ListEditor.add strips the whole entry, so trailing spaces in an environment value are lost.
- **Minor** `src/appjail/gui/console.py:57` `PR8:9`: Default the GUI menu-entry confirmation to No.
  - GuiConsole.confirm passes the command's default to the dialog, and cmd_desktop asks with default Yes, which contradicts the No default documented in gui/console.py. docs/decisions/project/gui.md and docs/reference/output.md do not… Also: docs/decisions/project/gui.md and docs/reference/output.md (PR17:109 and PR17:95)
- **Minor** `src/appjail/gui/app.py:380` `PR9:1`: Reject busy submissions before changing pending state.
  - The Add handler sets names_before_add before self.run, which refuses when busy, so a rejected submission overwrites the pending follow-up.
- **Minor** `src/appjail/gui/app.py:265` `PR11:1`: Initialize the writable checkbox from the installed entry.
  - The menu-entry dialog reads the installed state but drops the writable flag (_rw), and the rw checkbox starts unchecked.
- **Minor** `src/appjail/gui/apps.py:43` `PR11:2`: Long MIME types are shortened before the GUI submits them.
  - apps.file_types cleans the MIME lists with a display limit while the CLI accepts types up to 255 characters, so a long type cannot be selected as shown.
- **Minor** `src/appjail/gui/apps.py:93` `PR14:1`: Empty limit field now shows every catalog match.
  - search_hits passes 10 ** 9 when the limit field is empty, so an empty field means all matches (the CLI default is 20).
- **Minor** `src/appjail/gui/apps.py:94` `PR14:2`: Long catalog URLs are cut before they reach Add.
  - apps.search_hits cleans h.source to 300 characters and the Add form is filled from that value; a longer catalog URL is cut.
- **Minor** `src/appjail/gui/app.py:525` `PR31:1`: Set the focused item before moving keyboard focus into the tree.
  - The filter entry's Down binding only calls self.tree.focus_set(); no item is focused after _fill_list rebuilds the rows.
- **Minor** `src/appjail/gui/app.py:664` `PR31:2`: Open the portal dialog after the polling callback returns.
  - The portals dialog is opened from the done callback that _poll runs, so the next poll is not scheduled until the dialog closes.
- **Minor** `src/appjail/gui/dialogs.py:375` `PR31:3`: Restore the parent dialog's grab after a nested dialog closes.
  - dialogs has a single grab_set and no restoration of a parent's grab after a nested dialog closes.

### catalog and index (7)

- **Minor** `src/appjail/cmd_index.py:146` `PR5:4`: Exclude active operations from cleanup.
  - indexstore.sweep, called at the start of every cmd_index_update, unlinks every .*.tmp under the index tree, which is also the temporary name store.atomic_write gives a concurrent writer before os.replace. Also: store.atomic_write names its temp file .NAME.HEX.tmp in the target directory, so any future sweep of another tree would have the same effect
- **Minor** `src/appjail/index.py:49` `PR4:32`: Add a tiebreaker to the sort key, or `search` raises `TypeError` on case-variant names.
  - index.search sorts tuples (rank, source name, App); App is a frozen dataclass without ordering, so two case-variant names with the same lowercased rank raise TypeError.
- **Minor** `src/appjail/catalog.py:119` `PR4:2`: Keep serialized catalogs within the supported document limit.
  - fetch_text returns catalog.dumps(parse(text)) with indent=1, which can exceed MAX_BYTES for a catalog accepted at the limit, and review_and_install parses it again.
- **Minor** `src/appjail/catalog.py:51` `PR6:2`: Reject strings that cannot be encoded as UTF-8.
  - catalog.parse accepts a JSON \ud800 escape; textsafe.clean keeps it and dumps/encode("utf-8") later raises UnicodeEncodeError, which the index commands do not catch.
- **Minor** `src/appjail/index.py:147` `PR1:34`: Sort by rank without comparing `Entry` objects.
  - Same code as PR4:32: the sort key ends with the unorderable App.
- **Minor** `src/appjail/cmd_index.py:33` `PR5:3`: Preserve the complete installation command in search output.
  - Same defect as PR5:2: add_hint prints the catalog URL unquoted.
- **Minor** `src/appjail/cmd_index.py:226` `PR10:1`: Show the full revision in status.
  - cmd_index status prints cur["revision"][:72], which cuts a longer revision.

### commands and desktop integration (11)

- **Minor** `src/appjail/cmd_verify.py:29` `PR35:7`: Extraction timeouts stop bulk verification.
  - cmd_verify catches RunError, ManifestError and OSError; JailError from an extraction timeout is not caught and ends the loop.
- **Minor** `src/appjail/desktop.py:345` `PR33:0`: An icon write failure can stop `add --desktop` and `update`.
  - install_icon writes the private copy with store.atomic_write; an OSError there is not a DesktopError, so install, install_entry and refresh_after_update do not handle it.
- **Minor** `src/appjail/permargs.py:235` `PR33:2`: Validate the final environment table before installation I/O.
  - permargs.env_from_args validates each key and value but not the final table size, so check_env_table fails later at check_record, after a download.
- **Minor** `src/appjail/desktop.py:210` `PR4:19`: Read the actual `--rw` option, not a substring of `Exec`.
  - installed_state decides rw with `" --rw " in line` on the Exec value, which also matches a launcher path containing it.
- **Minor** `src/appjail/imagesrc.py:52` `PR4:24`: A swapped-in FIFO can break `add --file` during the copy.
  - regular_file checks once; add --file and update --file reopen the path in shutil.copyfile after the prompts, so a replaced file is copied. Also: Same in cmd_updateimage.update_file
- **Minor** `src/appjail/desktop.py:286` `PR6:12`: Protect icons when the matching entry is not owned.
  - desktop.remove always calls remove_icons even when the entry is not ours, and install_icon runs before write_entry refuses an unowned entry.
- **Minor** `src/appjail/history.py:57` `PR24:11`: Handle an ignore file that cannot be decoded.
  - history.record reads the existing .gitignore with read_text() and catches only JailError and OSError; UnicodeDecodeError escapes.
- **Minor** `src/appjail/cmd_desktop.py:36` `PR11:0`: Print long file-type lists across multiple output calls.
  - cmd_desktop --show builds one Offered line with ", ".join and prints it through console.kv, which cuts at 2000 characters. Also: The same one-line join of long lists in other show output (Refused/ignored types)
- **Minor** `src/appjail/desktop.py:147` `PR4:18`: Preserve the package import context in the fallback launcher.
  - launcher_argv falls back to [sys.executable, -m, appjail] without any PYTHONPATH, so an entry made from a source checkout cannot import appjail.
- **Minor** `src/appjail/cmd_apps.py:69` `PR4:7`: Detect entries whose app directory is missing.
  - desktop.dangling decides by manifest existence only (default exists lambda).
- **Minor** `src/appjail/cmd_open.py:49` `PR4:11`: Notify users about manifest and filesystem failures.
  - cmd_open now notifies for ManifestError, but not for OSError (filesystem failures, StoreBusy), so a menu launch can still fail silently.

### commit hygiene (4)

- **Minor** `.githooks/forbidden-patterns:10` `PR17:47`: Reject home paths that start with nonletters.
  - forbidden-patterns still requires a letter after /home/ and /Users/, so /home/12345/x passes both the hook and CI.
- **Minor** `.github/scripts/commit_hygiene.py:29` `PR17:19`: Do not exempt personal addresses that contain `noreply`.
  - Both the hook (grep -viF noreply) and commit_hygiene.problems (noreply anywhere in the address) accept a personal address that merely contains noreply.
- **Minor** `.githooks/commit-msg:12` `PR17:17`: The commit-msg hook misses forbidden text on `#` lines that CI rejects.
  - .githooks/commit-msg runs grep -v '^#' on the message before both checks, so a # line kept by -F or --cleanup=verbatim is not checked, while CI sees the whole message.
- **Minor** `.github/scripts/commit_hygiene.py:38` `PR17:20`: Commit bodies containing U+0001 bypass the hygiene check.
  - commit_hygiene.main splits git log output on the \x01 byte, which a commit body may contain.

### install, update and integrity (10)

- **Minor** `src/appjail/store.py:181` `PR30:32`: Preserve best-effort cleanup for symlinks.
  - store.remove_tree unlinks a symlink argument without catching OSError, whatever strict is.
- **Minor** `src/appjail/cmd_updateimage.py:102` `PR4:14`: Check the supplied hash before reporting an identical replacement as current.
  - update_file with the installed bytes and a different --sha256 prints that it is the installed file and returns current without reporting the hash mismatch.
- **Minor** `src/appjail/cmd_addimage.py:114` `PR17:4`: Describe the private-start exception in the download summary.
  - cmd_addimage still prints "but not to a private network address" while any_guard permits redirects when the start URL is itself private.
- **Minor** `src/appjail/cmd_update.py:144` `PR17:68`: Check the selected file before declaring the app current.
  - is_current still treats the same tag and publication time as the same file when no digest is given, before the new pattern's selection is considered.
- **Minor** `src/appjail/cmd_updateimage.py:254` `PR26:1`: Give each update its own temporary file.
  - start_quarantine writes the fixed name pending.AppImage.part for every update of an app.
- **Minor** `src/appjail/runner.py:59` `PR26:4`: Notify desktop callers when the app-lock wait expires.
  - StoreBusy is an OSError and cmd_open's handler lists only Abort, JailError, RunError and ManifestError, so no notification is shown when the app lock times out.
- **Minor** `src/appjail/runner.py:60` `PR26:5`: A launch can delete the tree of a running app.
  - _prepare calls full_check without before_extract, so a second launch whose tree check fails removes and re-extracts the tree under app_lock while a running launch (which holds only the run lock) uses it; only cmd_verify refuses wh…
- **Minor** `src/appjail/cmd_update.py:107` `PR4:12`: Keep desktop refresh errors separate from the update result.
  - refresh_after_update catches only desktop.DesktopError; an OSError raised while writing the entry reaches the batch handler after the new version is committed.
- **Minor** `src/appjail/cmd_add.py:191` `PR4:3`: An unwritable applications directory makes `add --desktop` report a failed add after the app is installed.
  - install_entry converts only DesktopError, so an OSError while writing the menu entry makes add --desktop report failure after the app is installed (same as PR33:0).
- **Minor** `src/appjail/cmd_update.py:132` `PR1:7`: Start each candidate's quarantine when that candidate is first seen.
  - cmd_update takes one now for the whole batch and passes it to note_seen of every app.

### jail, grants and proxies (12)

- **Minor** `src/appjail/wayland.py:473` `PR34:7`: Close `ready_r` when startup fails.
  - wayland.Proxy start allocates ready_r after the listener and pipe, and only the select block closes it; an exception from seccomp.open_fd or argument building before that leaks it.
- **Minor** `src/appjail/github.py:180` `PR1:9`: Accept slash-containing release tags.
  - TAG_RE allows no slash, so --tag release/1.0 is rejected; the URL is built with urllib.parse.quote(tag), whose default keeps the slash.
- **Minor** `src/appjail/dbusproxy.py:73` `PR8:3`: Include filter allocation in startup cleanup.
  - ProxyBase.__enter__ calls seccomp.open_fd before the try block, so a failure there leaks the temporary directory and both pipe descriptors.
- **Minor** `src/appjail/relay.py:177` `PR30:31`: Unlink the link FIFO while the acquisition lock is held.
  - relay.serving closes its FIFO descriptor and unlinks the path without the acquisition lock.
- **Minor** `src/appjail/audiojail.py:231` `PR17:0`: The final audio check can accept a graph after the Pulse socket is gone.
  - _look_again accepts a graph when the wanted nodes are present and does not look at the sockets again, which _wait_until_up required.
- **Minor** `src/appjail/audiomode.py:108` `PR17:3`: Explicit `audio_mode = pulse` with no Pulse socket gives silent no sound.
  - resolve returns (PULSE, None) when usable_pulse finds no socket and no refusal reason, so an explicit pulse app with no host Pulse socket runs silently without sound.
- **Minor** `src/appjail/runtimejail.py:300` `PR17:11`: Keep the app launch working when a camera is unplugged.
  - runtimejail camera binding calls os.stat(node) on nodes found by _capture_nodes with no handling of a node that vanished in between.
- **Minor** `src/appjail/audiojail.py:65` `PR17:66`: Use the same executable paths for detection and startup.
  - availability accepts any tool found under /usr (including /usr/local/bin) while DAEMONS runs bare names under PATH=/usr/bin:/bin.
- **Minor** `src/appjail/audiomode.py:108` `PR17:67`: `--deny mic` has no effect in `audio_mode = "pulse"`, and the CLI does not report this.
  - warn_new_grants warns about the pulse microphone only when the old state was not pulse; perms --deny mic on a pulse app saves mic=False and says nothing (permargs.py line 133). Also: docs/understand/desktop/audio.md and docs/reference should state that mic denial has no effect in pulse mode
- **Minor** `src/appjail/fetcher.py:96` `PR26:2`: Scoped link-local IPv6 literals lose their zone before connecting.
  - _addresses strips the %zone before Pinned.connect dials str(address), so a scoped link-local literal loses its scope.
- **Minor** `src/appjail/jail.py:215` `PR1:12`: Check the watched directory when the child exits.
  - supervise checks the watched tree only inside the polling loop; after proc.wait() succeeds no final tree_usage check runs.
- **Minor** `src/appjail/grants.py:151` `PR8:5`: Keep existing grants removable after the policy change.
  - See PR12:1: strict validation on load.

### state, races and rollback (review-summary notes) (36)

- **Major** (review-summary note) `PR5:8`: Same defect as PR5:2: cmd_index.add_hint prints the catalog URL unquoted.
  - Same defect as PR5:2: cmd_index.add_hint prints the catalog URL unquoted.
- **Major** (review-summary note) `PR32:14`: The hook only compares a repository script with HEAD; nothing records who reviewed that revision, and the agen
  - The hook only compares a repository script with HEAD; nothing records who reviewed that revision, and the agent can commit if permissions allow.
- **Major** (review-summary note) `PR32:15`: The script check is made on the command text before Bash runs; an earlier part of the same command can still c
  - The script check is made on the command text before Bash runs; an earlier part of the same command can still change what runs (checked by reading tracked_unmodified and _script).
- **Minor** (review-summary note) `PR5:9`: indexstore.rollback writes current.json, then previous.json, without a journal: an interruption between them l
  - indexstore.rollback writes current.json, then previous.json, without a journal: an interruption between them leaves both files holding the older catalog.
- **Minor** (review-summary note) `PR8:18`: See PR12:1: strict validation on load.
  - See PR12:1: strict validation on load.
- **Minor** (review-summary note) `PR8:19`: gui/console.py passes self.lines[-40:] as the review text of ask, confirm and choose.
  - gui/console.py passes self.lines[-40:] as the review text of ask, confirm and choose.
- **Minor** (review-summary note) `PR8:20`: gui/app.py and gui/worker.py run commands in daemon threads, so closing the window can end an approved command
  - gui/app.py and gui/worker.py run commands in daemon threads, so closing the window can end an approved command.
- **Minor** (review-summary note) `PR12:3`: desktop.refresh_cache runs gtk-update-icon-cache on data_home()/icons/hicolor, the effective XDG tree, though 
  - desktop.refresh_cache runs gtk-update-icon-cache on data_home()/icons/hicolor, the effective XDG tree, though only the icons appjail wrote need refreshing.
- **Minor** (review-summary note) `PR14:4`: gui/apps.py cleans hit.source to 300 characters and _use_hit copies hit.source into the Add form, so a longer 
  - gui/apps.py cleans hit.source to 300 characters and _use_hit copies hit.source into the Add form, so a longer source is cut.
- **Minor** (review-summary note) `PR15:2`: XWAYLAND_SCRIPT waits only for the display number and starts openbox in the background without checking it.
  - XWAYLAND_SCRIPT waits only for the display number and starts openbox in the background without checking it.
- **Minor** (review-summary note) `PR15:3`: manifest.dumps writes display_size whenever it is not the default, whatever the display mode.
  - manifest.dumps writes display_size whenever it is not the default, whatever the display mode.
- **Minor** (review-summary note) `PR16:11`: See PR12:1: strict validation on load.
  - See PR12:1: strict validation on load.
- **Minor** (review-summary note) `PR30:54`: relay.serving closes its FIFO descriptor and then unlinks the path without checking it is still its own FIFO.
  - relay.serving closes its FIFO descriptor and then unlinks the path without checking it is still its own FIFO.
- **Minor** (review-summary note) `PR17:123`: manifest.SCHEMA_VERSION has been 1 since the project's first commit, the unknown-key check (_unknown) rejects 
  - manifest.SCHEMA_VERSION has been 1 since the project's first commit, the unknown-key check (_unknown) rejects any key a reader does not know, and the writer emits mic, camera, audio_mode and linger when set; git log shows each add… Also: PR12:6, PR18:14 same schema issue
- **Minor** (review-summary note) `PR24:15`: updater.py unlinks the shared image .part file of an app when a new attempt starts.
  - updater.py unlinks the shared image .part file of an app when a new attempt starts.
- **Trivial** (review-summary note) `PR35:20`: treecheck sleeps for the whole difference when a change time is in the future, with no cap, while the app lock
  - treecheck sleeps for the whole difference when a change time is in the future, with no cap, while the app lock is held.
- **Trivial** (review-summary note) `PR1:61`: updater.note_seen stamps first_seen with the now of the command start.
  - updater.note_seen stamps first_seen with the now of the command start.
- **Trivial** (review-summary note) `PR5:11`: cmd_index.review_and_install calls indexstore.load (catalog.parse) on the current snapshot before the confirma
  - cmd_index.review_and_install calls indexstore.load (catalog.parse) on the current snapshot before the confirmation, so an unreadable or legacy current catalog stops every update of that source; indexstore.loaded() re-raises for th…
- **Trivial** (review-summary note) `PR8:21`: indexstore raises IndexProblem when any registered source entry is malformed, which blocks every source.
  - indexstore raises IndexProblem when any registered source entry is malformed, which blocks every source.
- **Trivial** (review-summary note) `PR9:2`: _add stores names_before_add before run() checks busy, so a refused second Add overwrites the first request.
  - _add stores names_before_add before run() checks busy, so a refused second Add overwrites the first request.
- **Trivial** (review-summary note) `PR11:3`: _menu_entry unpacks the stored writable mode as _rw and never uses it, so the rw box starts unchecked.
  - _menu_entry unpacks the stored writable mode as _rw and never uses it, so the rw box starts unchecked.
- **Trivial** (review-summary note) `PR11:4`: The refused types are joined into the hint of the dialog with no overall limit.
  - The refused types are joined into the hint of the dialog with no overall limit.
- **Trivial** (review-summary note) `PR11:5`: gui/apps.py file_types cleans each MIME type to 130 characters and the cleaned text is the item sent back.
  - gui/apps.py file_types cleans each MIME type to 130 characters and the cleaned text is the item sent back.
- **Trivial** (review-summary note) `PR11:6`: cmd_desktop.refresh_after_update reads installed_state, file_type_state and scheme_state separately and catche
  - cmd_desktop.refresh_after_update reads installed_state, file_type_state and scheme_state separately and catches only DesktopError.
- **Trivial** (review-summary note) `PR12:5`: See PR12:1: strict validation on load.
  - See PR12:1: strict validation on load.
- **Trivial** (review-summary note) `PR12:6`: Same verified cause: linger was added after schema 1 was fixed, the writer emits linger = true, and an older r
  - Same verified cause: linger was added after schema 1 was fixed, the writer emits linger = true, and an older reader rejects the unknown key.
- **Trivial** (review-summary note) `PR12:7`: indexstore validates the persisted commit in state.json and raises IndexProblem for a malformed one, with no r
  - indexstore validates the persisted commit in state.json and raises IndexProblem for a malformed one, with no repair path.
- **Trivial** (review-summary note) `PR14:5`: _use_hit clears only name, tag, sha256 and max_size and the private-redirect box, and keeps the permission fie
  - _use_hit clears only name, tag, sha256 and max_size and the private-redirect box, and keeps the permission fields of the draft.
- **Trivial** (review-summary note) `PR16:12`: bump_tools treats a remote branch found by ls-remote as an existing proposal.
  - bump_tools treats a remote branch found by ls-remote as an existing proposal.
- **Trivial** (review-summary note) `PR18:13`: See PR12:1: strict validation on load.
  - See PR12:1: strict validation on load.
- **Trivial** (review-summary note) `PR18:14`: Same verified cause: the [env] table was added to schema 1 without a bump, and an older reader rejects the key
  - Same verified cause: the [env] table was added to schema 1 without a bump, and an older reader rejects the key.
- **Trivial** (review-summary note) `PR31:7`: The portals dialog is opened from the off_thread completion and run() drops the action with a bell when busy i
  - The portals dialog is opened from the off_thread completion and run() drops the action with a bell when busy is set, so it is not postponed.
- **Trivial** (review-summary note) `PR31:8`: gui/app.py _search starts a new worker for every request and only drops an older result by search_seq after th
  - gui/app.py _search starts a new worker for every request and only drops an older result by search_seq after the work is done.
- **Trivial** (review-summary note) `PR33:7`: desktop.install_icon writes the private copy with store.atomic_write outside any handler, and install() catche
  - desktop.install_icon writes the private copy with store.atomic_write outside any handler, and install() catches only DesktopError.
- **Trivial** (review-summary note) `PR33:8`: install_icon prefers the private copy when it validates as a PNG, with no check of which version made it.
  - install_icon prefers the private copy when it validates as a PNG, with no check of which version made it.
- **Trivial** (review-summary note) `PR25:9`: tests/container/run.sh serve mounts the repository read-write, as CLAUDE.md records.
  - tests/container/run.sh serve mounts the repository read-write, as CLAUDE.md records.

## P3: 99 findings

Documents that promise more than the code, and tests that can pass vacuously.

### documentation (89)

- **Minor** `docs/understand/isolation/filesystem.md:58` `PR30:25`: Folder grants do not refuse key-named files.
  - filesystem.md still lists any folder that contains a key-named file as refused, while its Limits section says a key file in a granted folder stays visible.
- **Minor** `docs/decisions/project/commit-hygiene.md:11` `PR17:48`: The e-mail rule admits any address that contains "noreply".
  - The hook and commit_hygiene still accept any address that contains noreply (see PR17:17 and PR17:19). Also: docs/decisions/project/commit-hygiene.md
- **Major** `docs/understand/acquisition/jailed-steps.md:71` `PR17:55`: Document the writable extraction tmpfs.
  - jail.py base arguments mount --tmpfs /tmp writable in the jail, outside the watched work directory, and jailed-steps.md states the 4 GiB limit without that.
- **Major** `docs/understand/acquisition/manifest.md:43` `PR17:56`: State the display default separately.
  - manifest.md says a missing permission key means no, while display defaults to wayland.
- **Major** `docs/reference/commands.md:45` `PR17:91`: Describe portal revocation as best effort.
  - commands.md still says remove deletes the portal grants and decisions, though cmd_apps catches a failure of the cleanup and still deletes the app.
- **Major** `docs/decisions/desktop/portal-identity.md:24` `PR17:106`: Document that portal cleanup can fail.
  - portal-identity.md states the cleanup of remove without saying it can fail.
- **Major** `docs/decisions/updates/url-check.md:14` `PR17:113`: Do not promise quarantine for `--verify` updates.
  - url-check.md describes --verify, while cmd_updateimage installs a verified pending candidate before its quarantine ends.
- **Major** `docs/decisions/updates/url-check.md:15` `PR17:114`: Correct the `--verify` full-download claim.
  - url-check.md still says --verify forces a full download and comparison with no condition.
- **Minor** `docs/decisions/acquisition/private-redirects.md:29` `PR24:3`: The intranet exception skips the connection and redirect checks, so a public connection can reach a LAN address through a redirect
  - fetcher.any_guard decides refuse_private from one name lookup of the URL host, and the connection resolves again.
- **Minor** `docs/decisions/isolation/tree-check.md:35` `PR34:25`: The change-time claim does not cover repeated writes through a shared mapping.
  - tree-check.md still says writes through a shared mapping set the change time.
- **Minor** `docs/reference/catalog-format.md:40` `PR17:89`: State which oversized fields are rejected.
  - catalog.py rejects a name that does not match NAME_RE and cuts source before parse_source, so the sentence that long texts are cut applies only to description and note.
- **Minor** `docs/reference/commands.md:165` `PR17:92`: Document the exit status of a declined update.
  - cmd_update returns 1 only for blocked or failed results, so a declined update exits 0.
- **Minor** `docs/decisions/desktop/wayland-proxy.md:83` `PR34:0`: Distinguish hiding a global from rejecting its bind.
  - decisions/desktop/wayland-proxy.md line 83 says an app that binds a hidden global loses the feature, not its window, while the proxy ends that connection. Also: docs/understand/desktop/wayland.md Limits
- **Minor** `README.md:104` `PR34:5`: Separate grantable interfaces from requests that stay blocked.
  - README Limits still say an app loses a feature unless you accept it per app, while guide/compositors.md says the focus requests stay dropped even with full_wayland.
- **Minor** `docs/understand/desktop/wayland.md:59` `PR34:1`: Limit the resource guarantee to each connection.
  - docs/understand/desktop/wayland.md still says an app that floods the proxy can only slow itself down.
- **Minor** `docs/decisions/desktop/wayland-proxy.md:22` `PR36:27`: State that Landlock is conditional.
  - decisions/desktop/wayland-proxy.md lists Landlock among the proxy jail's layers without the condition that it is available.
- **Minor** `docs/decisions/desktop/a11y-bus.md:29` `PR30:2`: Include the other session-bus permissions.
  - a11y-bus.md still says that without dbus_filter the app has no session bus.
- **Minor** `docs/decisions/desktop/a11y-bus.md:36` `PR30:3`: Correct the `org.a11y` refusal claim.
  - The name policy blocks org.freedesktop.a11y but not org.a11y.Bus as a talk name, while the docs say the app gets neither bus nor address.
- **Minor** `docs/decisions/desktop/url-handlers.md:96` `PR30:4`: Links are dropped after about 15 seconds of refused forks.
  - url-handlers.md describes the fork retry for about 15 seconds but not that the link is dropped when every fork is refused.
- **Minor** `docs/decisions/isolation/host-view.md:27` `PR30:5`: Correct the measured-system list.
  - host-view.md says Ubuntu and Fedora were measured at line 12 and lists them as not measured at line 27.
- **Minor** `docs/reference/commands.md:33` `PR30:14`: The `--scheme` row says every granted scheme gets registered.
  - The --scheme row in reference/commands.md says the entry registers the scheme, without the condition that the app's own entry declares it (only the desktop section has it).
- **Minor** `docs/reference/commands.md:70` `PR30:15`: Distinguish terminal input from piped input.
  - Piped stdin is kept when the output is a terminal; commands.md says input is closed.
- **Minor** `docs/reference/output.md:8` `PR30:17`: Describe the status for relayed links.
  - The exit-status text in output.md and commands.md says only that an app which started returns its own status, with no word on a link relayed to a running app.
- **Minor** `docs/reference/permissions.md:25` `PR30:18`: Describe the accessibility grant's additional effects.
  - reference/permissions.md says the app can only register itself and send its own events and key events.
- **Minor** `docs/understand/acquisition/untrusted-text.md:33` `PR30:19`: Describe filtering per stream.
  - termfilter.plan filters per stream when stdout or stderr is a terminal and closes only a terminal stdin, which untrusted-text.md does not describe.
- **Minor** `docs/understand/desktop/dbus.md:54` `PR30:20`: Distinguish the accessibility names that are refused.
  - dbus.md says without a grant an app gets neither the bus nor its address, while grants.py does not refuse org.a11y.Bus in dbus_filter.
- **Minor** `docs/understand/desktop/dbus.md:77` `PR30:21`: Document that other connections remain visible.
  - dbus.md says the proxy refuses calls that see other applications, and does not say the unique names and other connections stay visible (--sloppy-names).
- **Minor** `docs/understand/desktop/index.md:72` `PR30:22`: Include the accessibility proxy's other permitted effects.
  - The diagram label in desktop/index.md still reads the app's own window only.
- **Minor** `docs/understand/desktop/menu-entries.md:35` `PR30:23`: Qualify when links use the relay.
  - menu-entries.md says an open on a running app writes the link to the FIFO, without the case of a file and a link together.
- **Minor** `docs/understand/isolation/bubblewrap.md:77` `PR30:24`: State when terminal input is detached.
  - With both outputs redirected termfilter.plan returns None and the app keeps the terminal stdin; bubblewrap.md says input is detached without that condition.
- **Minor** `docs/understand/isolation/resource-limits.md:35` `PR30:26`: Do not promise exit status 137 for every OOM kill.
  - resource-limits.md still says appjail then returns the status 137 for an OOM kill without qualification.
- **Minor** `docs/understand/principles.md:64` `PR30:27`: Account for the `network_host` permission.
  - principles.md still says an app's jail is never put on the host network whatever it says, while the same section names the network_host grant. Also: docs/understand/isolation and docs/reference/permissions.md on network_host
- **Minor** `docs/understand/acquisition/jailed-steps.md:39` `PR17:25`: Separate catalog redirect handling from app handling.
  - jailed-steps.md describes the plain-http step and --sha256 for catalogs and apps together, while cmd_index only warns for a catalog redirect through http.
- **Minor** `docs/understand/acquisition/manifest.md:48` `PR17:26`: Document when manifest history is unavailable.
  - manifest.md Limits do not say that history is best effort and absent when the config directory is inside another repository (history._inside_another_repo).
- **Minor** `docs/understand/catalog/index.md:35` `PR17:28`: State the limit on displayed source changes.
  - cmd_index.show_diff prints at most 20 source changes and a count of the rest, and catalog/index.md does not state the limit.
- **Minor** `docs/understand/desktop/audio.md:42` `PR17:30`: Describe fallback without a usable host socket.
  - audio.md has the same fallback sentence, no Pulse server to tunnel to.
- **Minor** `docs/understand/desktop/index.md:30` `PR17:31`: Show the `full_wayland` exception.
  - The diagram label says no privileged interfaces without the full_wayland exception.
- **Minor** `docs/understand/desktop/index.md:45` `PR17:32`: Show the Pulse mode microphone exception.
  - The diagram label says a mic only with mic, without the pulse mode exception.
- **Minor** `docs/understand/desktop/index.md:50` `PR17:33`: Show the `network_host` path.
  - The diagram label says outbound only, not your host, with no network_host path.
- **Minor** `docs/understand/desktop/index.md:72` `PR17:34`: Qualify the diagram's restrictions for opt-in grants.
  - The diagram labels still show the default paths only.
- **Minor** `docs/understand/desktop/portals.md:46` `PR17:35`: Describe removal's portal-cleanup failure case.
  - portals.md says remove deletes the grants without the failure case.
- **Minor** `docs/understand/isolation/index.md:65` `PR17:37`: Include one-run grants in the diagram caption.
  - The caption says the grants exist only when the manifest asks, though run --file and --dir grant for one run.
- **Minor** `docs/understand/principles.md:70` `PR17:42`: State the quarantine exceptions.
  - principles.md rule 5 still says a new version is held in quarantine without the exceptions of file sources and --quarantine 0.
- **Minor** `docs/understand/updates/blocks.md:8` `PR17:44`: Describe a block as preventing installation, not all side effects.
  - blocks.md says nothing is downloaded or recorded, while its own table has a block after the download and a clock restart.
- **Minor** `docs/understand/updates/blocks.md:15` `PR17:45`: Limit remove-and-add recovery to owner or evidence changes.
  - blocks.md still names removing the app and adding it again as the only way forward for every block, including a content change during quarantine.
- **Minor** `docs/understand/updates/url-and-file.md:29` `PR17:46`: Qualify when `--verify` forces a download.
  - url-and-file.md still says --verify forces a full download and comparison with no condition.
- **Minor** `docs/understand/acquisition/index.md:63` `PR17:52`: The figure caption says every failed check stops the install. Attestation failures do not.
  - acquisition/index.md still says any failed check deletes the download and writes nothing, while attestations.md says a failed verification never aborts an add.
- **Minor** `docs/understand/acquisition/jailed-steps.md:39` `PR17:54`: Describe the conditional Content-Length check.
  - principles.md still says the cap comes with an exact Content-Length.
- **Minor** `docs/understand/acquisition/manifest.md:46` `PR17:57`: Qualify the update failure guarantee.
  - manifest.md says a failure never leaves a manifest that points at nothing, which a killed process in swap_in can.
- **Minor** `docs/understand/desktop/portals.md:24` `PR17:59`: Include the single-file grant alternative.
  - portals.md still says the portal is the only way to give an app a file without choosing a folder, though run --file does it.
- **Minor** `docs/understand/isolation/filesystem.md:41` `PR17:60`: Limit the symlink guarantee to `AppRun`.
  - appimage.check_tree skips every symlink without looking at its target, and filesystem.md says no symbolic link leaves the tree; only AppRun is resolved.
- **Minor** `README.md:55` `PR17:61`: The install step fails on a fresh supported system.
  - README.md lists pipx install appjail (or pip install --user) while the distribution package lists do not include pipx.
- **Minor** `SECURITY.md:18` `PR17:64`: Give reporters a way to provide the manifest.
  - appjail perms prints only the permission lines, so SECURITY.md asking for the manifest with it omits the source, hash and tier.
- **Minor** `docs/decisions/acquisition/private-redirects.md:7` `PR17:73`: Document the host-network fallback.
  - private-redirects.md does not mention the APPJAIL_ALLOW_HOST_NETWORK fallback of the download jail, which only jailed-steps.md Limits has.
- **Minor** `docs/decisions/desktop/audio-graph.md:25` `PR17:74`: Document when microphone fallback is unavailable.
  - audio-graph.md says an app with mic gets the host's Pulse socket when no Pulse server exists, which cannot be.
- **Minor** `docs/reference/commands.md:5` `PR17:90`: List the confirmation exceptions.
  - output.md lists the unconfirmed commands but not the Yes default of desktop NAME.
- **Minor** `docs/understand/desktop/wayland.md:15` `PR17:97`: The clipboard sentence states a stronger guarantee than the core protocol gives.
  - wayland.md line 15 still says the clipboard is read only when the user pastes. Also: docs/understand/desktop/clipboard-related pages
- **Minor** `docs/understand/isolation/index.md:28` `PR17:98`: Qualify the restrictions in the diagram.
  - The isolation diagram text says no nested namespaces and a Landlock scope for every app.
- **Minor** `docs/understand/problem.md:60` `PR17:100`: Exclude file updates from the quarantine claim.
  - problem.md still says a new version waits for a quarantine period with no exception for file apps or --quarantine 0.
- **Minor** `docs/decisions/catalog/strict-data.md:13` `PR17:103`: Describe the limits on the update review.
  - strict-data.md says an update shows every changed source, while cmd_index.show_diff prints at most 20 source changes.
- **Minor** `docs/decisions/desktop/camera.md:10` `PR17:104`: Document the GPU exception to the sysfs limit.
  - runtimejail binds the whole sysfs trees with gpu (sysfs=not perms.gpu), and camera.md states the narrow bind without that exception.
- **Minor** `docs/decisions/isolation/default-grants.md:13` `PR17:107`: Qualify the microphone grant for Pulse mode.
  - default-grants.md says microphone is an explicit grant, with no mention of the pulse mode exception.
- **Minor** `docs/decisions/isolation/refused-paths.md:9` `PR17:108`: Limit the claim to known secret paths.
  - refused-paths.md states the refusal without the path-based limit.
- **Minor** `docs/decisions/updates/quarantine.md:17` `PR17:112`: Qualify the tier 4 hash comparison.
  - quarantine.md describes the tier 4 hash check without the case where the user declines the first download. Also: docs/understand/acquisition/evidence.md has the condition
- **Minor** `docs/decisions/project/flatpak-comparison.md:23` `PR24:6`: Include the Pulse audio mode.
  - The sound row says the capture node exists only with mic, with no pulse-mode exception.
- **Minor** `CLAUDE.md:9` `PR24:2`: The network rule for the tooling container omits `image`.
  - CLAUDE.md allows no network for tests/container/run.sh except serve, while the image command builds with podman build.
- **Minor** `docs/understand/acquisition/jailed-steps.md:84` `PR24:9`: Qualify the DNS-rebinding protection.
  - jailed-steps.md Limits still states the DNS-rebinding protection unconditionally.
- **Minor** `docs/understand/desktop/wayland.md:39` `PR24:10`: Distinguish Cinnamon 6.8 from Cinnamon 6.4.
  - wayland.md line 39 says GNOME and Cinnamon sockets list none of the privileged interfaces while its own table lists Cinnamon 6.8 with privileged kinds.
- **Minor** `docs/decisions/project/flatpak-comparison.md:26` `PR25:4`: Qualify the key-file protection.
  - flatpak-comparison.md home row still says key files are refused as a blanket rule, which the filesystem Limits section contradicts.
- **Minor** `README.md:62` `PR3:0`: The `pip install --user` alternative fails on Debian 13.
  - README.md still offers `pip install --user appjail`.
- **Minor** `DESIGN.md:104` `PR7:2`: Limit the rollback guarantee to the swap.
  - docs/understand/updates/history.md line 8 and manifest.md still say rollback happens when a step fails; install.finish_update calls clear_pending after _swap_in has committed, so a failure there reports an error and keeps the new … Also: docs/understand/acquisition/manifest.md:50 (PR17:57)
- **Minor** `docs/understand/desktop/wayland.md:39` `PR18:1`: Limit the Cinnamon statement to version 6.4.
  - Same sentence in wayland.md line 39, not limited to Cinnamon 6.4.
- **Minor** `docs/reference/files.md:59` `PR30:16`: `AT_SPI_BUS_ADDRESS` is accepted in `[env]`, but the reference says it is reserved.
  - AT_SPI_BUS_ADDRESS is set by runtimejail but is not in grants.ENV_REFUSED.
- **Minor** `README.md:172` `PR4:1`: Document when a waiting URL update needs `--sha256` again.
  - cmd_updateimage blocks a tier 4 URL app with DOWNGRADE at the first sight of a change (line 207) and again at the end of the quarantine (line 236) whenever --sha256 is missing, so the hash must be given on every retry; url-and-fil… Also: docs/guide/updates.md options table and docs/understand/updates/url-and-file.md Evidence bullet
- **Minor** `docs/understand/isolation/filesystem.md:57` `PR17:36`: Limit the filename protection claim to the home directory.
  - grants.sensitive_reason checks the secret suffixes on the path relative to the home only, and filesystem.md states the filename rule without that limit.
- **Minor** `docs/reference/output.md:16` `PR17:95`: Document the desktop confirmation's Yes default.
  - output.md still says prompts default to No while cmd_desktop.py asks Write the menu entry with default=True.
- **Minor** `docs/decisions/desktop/menu-entries.md:12` `PR17:105`: Qualify the script-type exclusion.
  - desktop._MIME_DENY is a list of named types, so text/javascript passes.
- **Minor** `docs/understand/principles.md:64` `PR26:0`: The host-network sentence omits the `network_host` grant.
  - Same sentence in principles.md, unchanged.
- **Minor** `README.md:100` `PR8:0`: Limit the ask-first guarantee to commands that prompt.
  - The README GUI caption says the commands review and ask before anything changes, while desktop NAME defaults to Yes and desktop --remove, --prune and index rollback do not ask.
- **Minor** `README.md:104` `PR4:0`: Make the install examples runnable.
  - README Install still gives pipx install appjail and pip install --user, and pipx is not in the package lists above it.
- **Minor** `SECURITY.md:10` `PR17:62`: Include later supported systems.
  - SECURITY.md names Debian 13, Ubuntu 26.04 and Fedora 45 without saying later releases are supported.
- **Minor** `docs/decisions/project/gui.md:11` `PR17:109`: Document the menu-entry confirmation default.
  - decisions/project/gui.md says the dialogs default to No, while the menu-entry command asks with default Yes.
- **Minor** `docs/decisions/project/output.md:10` `PR17:110`: State that pipes also receive warnings.
  - decisions/project/output.md says warnings go to standard output and in the same paragraph that a pipe sees only results.
- **Minor** `docs/decisions/project/flatpak-comparison.md:31` `PR24:7`: State when quarantine does not apply.
  - flatpak-comparison.md still says a new version waits in quarantine with no exception for file apps or --quarantine 0.
- **Minor** `README.md:46` `PR7:5`: Limit the `passt` requirement to isolated networking.
  - README Requirements installs passt for everyone without saying it is only needed for network and downloads.
- **Minor** `docs/decisions/isolation/refused-paths.md:14` `PR18:16`: Enforce or qualify the mount-point exception.
  - refused-paths.md states the /run/media/USER exception, which grants._removable_media judges by path only.
- **Minor** `docs/understand/acquisition/evidence.md:78` `PR17:51`: Use a primary source for trust on first use.
  - evidence.md cites Wikipedia for trust on first use, against the primary-sources rule of CLAUDE.md.
- **Minor** `docs/decisions/project/related-projects.md:49` `PR17:111`: Re-check the feature comparisons for this release.
  - related-projects.md says the feature claims were not re-read.
- **Minor** `docs/decisions/project/flatpak-comparison.md:31` `PR24:16`: Qualify the owner-pinning guarantee.
  - flatpak-comparison.md says the repository owner is pinned without limiting it to pinned GitHub sources.

### tests and test tooling (10)

- **Major** `tests/test_runner_jail.py:130` `PR18:8`: Restrict cleanup to directories that this fixture created.
  - The drive fixture removes /run/media/USER recursively whenever /run/media existed before, not only the PHOTOS mount it made.
- **Major** `tests/test_wlproxy.py:445` `PR34:19`: Bound the readiness wait and clean up on startup failure.
  - start_proxy in tests/test_wlproxy.py asserts the ready byte with an unbounded os.read before the try/finally.
- **Major** `tests/wlsynth.py:313` `PR36:22`: Contain synthetic decode failures to the affected connection.
  - wlsynth Server._message unpacks bodies with struct unpack_from and nothing in serve contains struct.error, so one mutated client stops the synthetic compositor.
- **Major** `tests/wlsynth.py:194` `PR36:43`: Wake the selector for pauses that have already expired.
  - serve builds waits only from pauses with paused_until > now, so a pause that expires between the check and the select is not woken.
- **Major** `tests/test_limits.py:225` `PR30:37`: Bound the memory workload even when the scope does not enforce the limit.
  - The HOG workload appends 8 MiB blocks in an endless loop.
- **Major** `tests/test_relay_stress.py:249` `PR30:45`: Close the reader and reap the workers when the driver fails.
  - test_many_writers_never_interleave_a_line asserts the deadline inside the loop, before os.close(rd) and finish().
- **Major** `tests/test_relay_stress.py:478` `PR30:47`: Apply a deadline to FIFO opens and writes.
  - The relay stress tests open the FIFO with a blocking os.open(fifo, O_WRONLY) and write with no deadline.
- **Major** `tests/test_relay_stress.py:503` `PR30:48`: Reap the long-lived helpers after the stress test.
  - test_helpers_that_never_exit starts helpers that exec sleep 300 and the test terminates only the supervisor.
- **Major** `tests/test_relay_stress.py:556` `PR30:49`: Signal only the relay owned by this test.
  - relay_pids scans all of /proc for relay processes, and the kill test uses len(pids) == 1 on that list.
- **Major** `tests/test_relay.py:93` `PR30:51`: Bound the wait for the supervisor to open the FIFO.
  - test_relay.push opens the FIFO with a blocking os.open(fifo, O_WRONLY).

## P4: 135 findings

Test, tooling and development-documentation hygiene.

### documentation (25)

- **Minor** `docs/compositor-assessment/proxy-ubuntu-26.04.json:369` `PR34:24`: The "Passes" column in the assessment table omits what it does not judge.
  - The Passes column header in the ASSESSMENT.md tables is unchanged and the page does not say what it does not judge.
- **Minor** `docs/develop/wayland-proxy-design.md:32` `PR35:1`: Align the version-cap scope with the decision.
  - wayland-proxy-design.md line 32 caps every forwarded global while the decision at the end caps only the sensitive interfaces.
- **Minor** `docs/guide/compositors.md:32` `PR35:5`: Limit the KWin guarantee to the measured version.
  - guide/compositors.md still says on KWin 6.8 and later the app has no privileged interface, without the measured-version limit.
- **Minor** `docs/develop/wayland-proxy-design.md:112` `PR36:29`: State the frame-rate loss, not the remaining frame rate.
  - The language table row in wayland-proxy-design.md still says a sixth of the frame rate while the measurement text says it loses about a sixth.
- **Minor** `docs/guide/compositors.md:33` `PR36:30`: Qualify when the `full_wayland` warning appears.
  - guides/compositors.md says a warning at each start, while runner._wayland_socket warns only when the socket lists privileged or unknown globals.
- **Minor** `docs/develop/performance-evidence.md:126` `PR37:12`: Add the command needed to reproduce the C++ results.
  - performance-evidence.md mentions --native-term in the table but gives no build or run command for the C++ row.
- **Minor** `docs/develop/a11y-evidence.md:70` `PR30:6`: Keep the listener active for the raw-bus comparison.
  - tests/a11y/run.sh waits for the keystroke listener to exit before the raw-bus run (section 3), so the raw column has no registered listener.
- **Minor** `docs/develop/a11y-evidence.md:120` `PR30:7`: Test the deregistration broadcast before reporting its removal.
  - The section 4 drop list in tests/a11y/run.sh has EventListenerRegistered but not EventListenerDeregistered.
- **Minor** `docs/develop/host-view-evidence.md:177` `PR30:8`: Add the text-screen-trained htop run.
  - host-view-evidence.md has the htop command trained on strace-key and no command with --train tui for the text-screen result.
- **Minor** `docs/develop/url-handler-evidence.md:40` `PR30:9`: Label this table as the pre-relay baseline.
  - url-handler-evidence.md section What appjail does today still says scheme types are dropped and links refused.
- **Minor** `docs/develop/url-handler-evidence.md:266` `PR30:10`: Qualify the unchanged-URL conclusion.
  - url-handler-evidence.md concludes the URL arrives unchanged, while its own KDE table shows %20 decoded and the scheme lower-cased.
- **Minor** `docs/guide/menu-entry.md:37` `PR30:12`: Distinguish local file URLs from refused schemes.
  - menu-entry.md says file and anything that is not a valid link are refused, though local file URLs are opened as files.
- **Minor** `docs/guide/permissions.md:39` `PR30:13`: Clarify how to start the debugger.
  - permissions.md gives perms --allow devel and run --raw -- ... without saying the arguments after -- go to AppRun, not to a debugger.
- **Minor** `docs/guide/files.md:17` `PR17:21`: Explain how to downgrade a writable grant.
  - grants.merge_dirs keeps rw when a path has both modes, and guide/files.md does not say how to lower a grant.
- **Minor** `docs/stylesheets/appjail.css:10` `PR17:23`: Link hover and focus text in the default scheme falls below 4.5:1 contrast.
  - Computed from the colours in appjail.css: #0284c7 on white is 4.10:1, below 4.5:1. The theme's accent is the link colour on hover and focus. The dark scheme was not computed.
- **Minor** `docs/develop/source-tour.md:67` `PR17:77`: Describe the file and URL evidence paths separately.
  - source-tour.md says add --file and add --url follow the same steps with imagesrc.py, but they do not call gather_evidence.
- **Minor** `docs/develop/testing.md:33` `PR17:79`: Explain recovery from a failed image verification.
  - tests/vm/create.sh and testing.md say nothing about removing a cached image after a failed download or checksum.
- **Minor** `docs/guide/dbus.md:58` `PR17:82`: Warn that the single-instance name can be refused.
  - guide/dbus.md recommends --add-dbus-own with the application id, while grants.check_dbus_own refuses names in desktop service namespaces.
- **Minor** `docs/guide/installing.md:46` `PR17:84`: Correct the helper-tool sentence.
  - installing.md still says two kinds of AppImage need a helper, though gh verifies attestations.
- **Minor** `docs/guide/menu-entry.md:14` `PR17:85`: Correct the menu-entry Exec and multi-file statements.
  - guide/menu-entry.md says the entry always starts the app through appjail run, and that one file is given, while the entry runs open with %F when file types are chosen.
- **Minor** `docs/guide/updates.md:13` `PR17:87`: Document the hash needed to complete a URL update.
  - guide/updates.md lists --sha256 but does not say that a tier 4 URL app needs it again on the retry at the end of the quarantine (cmd_updateimage.py lines 207 and 236).
- **Minor** `docs/develop/writing-docs.md:10` `PR25:6`: Add the tooling-image setup command.
  - writing-docs.md lists build and serve and has no command that builds the tooling image.
- **Minor** `docs/compositor-assessment/ASSESSMENT.md:431` `PR17:102`: Wait for SSH before waiting for cloud-init.
  - ASSESSMENT.md runs cloud-init status --wait right after start.sh, with no wait for SSH.
- **Minor** `docs/guide/gui.md:15` `PR17:115`: Document the limit on dialog review text.
  - guide/gui.md says the dialog shows the facts printed just before, while gui/console.py passes only the last 40 lines.
- **Minor** `docs/develop/testing.md:93` `PR32:12`: Qualify the claims about what the guard denies.
  - testing.md still calls the allowed tools read-only and the awk and sed programs read-only, while the guard has open write and exec forms. Also: .claude/hooks/host_exec_guard.py

### state, races and rollback (review-summary notes) (2)

- **Minor** (review-summary note) `PR35:18`: create.sh downloads straight to the cache path and verifies only when the file is absent.
  - create.sh downloads straight to the cache path and verifies only when the file is absent.
- **Minor** (review-summary note) `PR35:19`: tests/vm/test-guests.sh uses the per-guest test.started marker as proof of ownership and cleanup resolves the 
  - tests/vm/test-guests.sh uses the per-guest test.started marker as proof of ownership and cleanup resolves the guest and PID again; duplicate guest names are not rejected either (PR35:14).

### tests and test tooling (108)

- **Major** `native/wlfilter/wlfilter.cpp:791` `PR36:6`: Close received descriptors if filtering fails.
  - wlfilter.cpp ready() and salvage() hold the received descriptors in a local std::vector<int>; when filter.requests or events throws Closed, the vector is destroyed without closing them. Also: src/appjail/wlproxy.py has the same leak (PR34:9)
- **Major** `tests/bench/bench.py:472` `PR34:31`: Stop the latency benchmark when the peer disconnects.
  - bench.sync_roundtrips loops on s.recv(4096) and appends without checking for b"", so a proxy that exits makes it spin forever.
- **Major** `tests/compositors/proxy.py:282` `PR36:39`: Keep the unfiltered control from invalidating the proxy trial.
  - The recorded survey flow still runs probe.functional on the full socket (the control) before the proxy sockets, and records passed for both implementations (read tests/compositors/proxy.py).
- **Major** `tests/bench/bench.py:137` `PR34:28`: Vary and record the order of competing benchmarks.
  - bench runs direct, python and cpp in one fixed order against the same server.
- **Major** `tests/bench/bench.py:542` `PR34:32`: Put the filter readiness wait inside a bounded cleanup scope.
  - bench's proxy context manager reads the ready byte with os.read before the try/finally.
- **Major** `tests/compositors/proxy_report.py:36` `PR36:35`: Handle the string form of `attacks`.
  - proxy_report.row calls (py.get("attacks") or {}).items() and fails on the string "the compositor had ended".
- **Minor** `tests/survey/sigformat.py:74` `PR34:39`: Classify the same release that the survey selected.
  - sigformat.py takes the first release with a small signature asset, not the release signatures.survey chose.
- **Minor** `tests/survey/signatures.py:120` `PR34:42`: Check the attestation list before recording presence.
  - survey/signatures.py sets attested True for any 200 answer without reading the attestations list.
- **Minor** `native/wlfilter/wlfilter.cpp:687` `PR34:3`: Bind refusals can send descriptors from an incomplete upstream event.
  - Side::put moves held descriptors into the chunk of any non-empty data, including the error message queued by drop, so the app receives descriptors that the error does not define.
- **Minor** `tests/vm/provision.sh:55` `PR34:48`: Record the inputs consumed by provisioning.
  - provision.sh writes provision_stamp at the end, so a pin changed during provisioning is recorded as installed.
- **Minor** `tests/test_cmd_index.py:141` `PR8:14`: Record the selected commit for an unchanged catalog.
  - review_and_install returns "current" when the digest equals the installed one and does not record the new commit.
- **Minor** `tests/test_relay_stress.py:121` `PR30:42`: Check the original bytes at helper delivery, not just at the FIFO.
  - The agreement test decodes the line with replace and compares only acceptance, not the bytes the helper would receive.
- **Minor** `tests/vm/fetch.sh:19` `PR33:5`: Reject oversized files before replacing the host copy.
  - tests/vm/fetch.sh reads head -c $MAX (not MAX+1), so an oversized file is truncated and still passes the magic check.
- **Minor** `tests/vm/fetch.sh:36` `PR33:6`: A `GUESTDIR` that starts with `-` makes the remote `find` run actions.
  - The GUESTDIR check allows a leading dash and the value goes unquoted into the remote find.
- **Minor** `tests/test_cmd_index.py:374` `PR5:7`: An interrupted install can replace the rollback catalog.
  - indexstore.install copies current.json to previous.json whenever state names a current catalog; after an interruption at the state write, current.json already holds the new catalog.
- **Minor** `native/wlfilter/wlfilter.cpp:640` `PR34:2`: Set the upstream socket to nonblocking before `connect`, or a full compositor queue stalls the relay.
  - accept_one connects the upstream socket in blocking mode (line 640) and sets O_NONBLOCK afterwards (line 646). Also: src/appjail/wlproxy.py (PR34:8) and src/appjail/wayland.py (PR17:12) connect the same way
- **Minor** `tests/test_wlproxy_synth.py:52` `PR34:11`: A failed native build blocks the Python synthetic tests.
  - The impl fixture requests the session-scoped native fixture for both params, so a failed build errors the Python cases too.
- **Minor** `tests/test_wlproxy_synth.py:103` `PR34:12`: Give each descriptor a distinct identity in the order tests.
  - fds_of records os.fstat(fd).st_ino for both ends of each pipe; the two ends of a pipe share one inode, so a swapped pair is not detected.
- **Minor** `tests/test_wlproxy_synth.py:485` `PR34:13`: Verify that the flood reaches the proxy before testing hangup.
  - The flood and hangup commands are sent in one slow.send, so the synthetic server may clear the queue when it closes before anything is backed up.
- **Minor** `tests/test_wlproxy_synth.py:703` `PR34:16`: Preserve the events from the first wait in the socket parity test.
  - The parity test reads c.closed() after the first wait and uses c.last, which closed() has reset.
- **Minor** `tests/test_wlproxy.py:300` `PR34:17`: Keep every byte when splitting fuzz inputs.
  - The fuzz test slices data[i:i+randint(1,64)] but advances by 64, so bytes are dropped.
- **Minor** `tests/test_wlproxy.py:425` `PR34:18`: Wait for a complete sync response before parsing it.
  - test_wlproxy's sync helper parses frames from a partial stream whenever the length is a multiple of 4.
- **Minor** `tests/compositors/proxy_report.py:41` `PR34:35`: Check the proxied focus status before reading its verdict.
  - proxy_report.row reads py["focus"]["steals_focus"] when only focus_direct was checked, which raises KeyError for an untestable proxied focus.
- **Minor** `tests/compositors/proxy_report.py:48` `PR34:36`: Do not attribute every synthetic error to the compositor.
  - proxy_report.row prints "compositor broken even straight" for any status starting with error, including a proxy-stage error.
- **Minor** `tests/survey/sigformat.py:77` `PR34:40`: Inspect every eligible signature asset.
  - sigformat.py inspects assets[:2] of the matching signature assets.
- **Minor** `tests/survey/signatures.py:122` `PR34:43`: Preserve survey results when an attestation request fails.
  - The attestation lookup catches only HTTPError, so a URLError or timeout stops the script before the JSON is written.
- **Minor** `tests/vm/test-guests.sh:105` `PR34:49`: Pre-created guests can start provisioning before cloud-init finishes.
  - test-guests.sh waits for cloud-init only when the guest was freshly created in this run.
- **Minor** `tests/compositors/synth.py:74` `PR34:10`: Preserve the completed frame count when a worker fails.
  - synth.py appends None to frames when a worker fails, losing the completed count.
- **Minor** `tests/test_wlproxy_synth.py:517` `PR34:14`: The refused-client check can read after the proxy drops the error.
  - The latency check bounds each round trip, not the sum, against the proxy's two-second drain grace.
- **Minor** `tests/test_wlproxy_synth.py:617` `PR34:15`: Run all four malformed-client cases in the concurrent test.
  - In the concurrent test bad() runs only for i divisible by six, so kind = i % 4 is always 0 or 2.
- **Minor** `tests/bench/bench.py:353` `PR34:29`: Do not report a buffer attachment as a first frame.
  - FirstFrame prints "frame" on wl_surface.attach, before any commit.
- **Minor** `tests/bench/bench.py:459` `PR34:30`: Do not report proxy CPU for a client that exits early.
  - bench.client_cpu sleeps the interval and ignores the client's exit status.
- **Minor** `tests/bench/bench.py:667` `PR34:33`: Count returned descriptors before crediting a transfer.
  - fd_echoes asserts only that window echoes came back and credits the whole window without counting descriptors.
- **Minor** `tests/bench/bench.py:858` `PR34:34`: A `metadata` benchmark sample can include a full hash after a timed-out full run.
  - bench_window drops no check record between samples in metadata mode, so a sample after a timed-out full run can include a full hash (read the loop; the record is removed only by first_frame in full mode).
- **Minor** `tests/compositors/proxy.py:314` `PR34:38`: Include registry-reader agreement in the assessment outcome.
  - passed() in tests/compositors/proxy.py ignores wayland_info_agrees.
- **Minor** `tests/survey/signatures.py:36` `PR34:41`: Support authentication for the documented larger survey.
  - survey/signatures.py never reads GITHUB_TOKEN or sends Authorization.
- **Minor** `tests/test_treecheck.py:272` `PR34:47`: Ensure that the test changes the root mode.
  - The metadata test chmods the new directory to 0700, which is its mode under umask 077.
- **Minor** `tests/bench/bench.py:345` `PR35:12`: `FirstFrame` keeps destroyed surface IDs, so a reused ID can record a false first frame.
  - FirstFrame never removes destroyed surface ids, so a reused id is still treated as a surface.
- **Minor** `tests/vm/test-guests.sh:28` `PR35:14`: Reject duplicate guest names before preparing guests.
  - test-guests.sh collects guest names without rejecting duplicates.
- **Minor** `native/wlfilter/Makefile:12` `PR36:0`: Keep the native build output path intact.
  - native/wlfilter/Makefile uses $(OUT) as a target, so an OUT path containing a space is split.
- **Minor** `native/wlfilter/wlfilter.cpp:406` `PR36:1`: Keep a closed stderr pipe from terminating the proxy.
  - log_line writes to fd 2 with write() and the proxy does not ignore SIGPIPE, so a closed stderr pipe terminates it.
- **Minor** `native/wlfilter/wlfilter.cpp:675` `PR36:3`: Do not record an event mask that epoll rejected.
  - Proxy::watch ignores the result of epoll_ctl and stores the wanted mask in s.events regardless.
- **Minor** `native/wlfilter/wlfilter.cpp:766` `PR36:4`: Shutdown salvage does not enforce the queued descriptor budget.
  - salvage limits keep.held but not queued_fds, and Side::put moves held descriptors into the queue.
- **Minor** `native/wlfilter/wlfilter.cpp:777` `PR36:5`: Check the drain deadline before writing.
  - ready() flushes a draining side before any deadline check; the sweep runs separately in serve().
- **Minor** `native/wlfilter/wlfilter.cpp:852` `PR36:7`: Report readiness only after epoll setup succeeds.
  - The Proxy constructor does not check epoll_create1 or the spare socket, and main writes the ready byte after construction only.
- **Minor** `tests/test_wlproxy_synth.py:147` `PR36:14`: Close test-owned descriptors when an assertion fails.
  - The descriptor test closes its pipes after the assertions, not in a finally block. Also: The event and maximum-size tests in tests/test_wlproxy_synth.py
- **Minor** `tests/wlsynth.py:316` `PR36:23`: Stop dispatching requests as soon as `PAUSE` takes effect.
  - _read dispatches every message of the buffer and stops only on eof or closing, not when PAUSE sets a deadline.
- **Minor** `tests/wlsynth.py:449` `PR36:24`: Partial writes in `Peer.send` drop bytes from timed sockets.
  - Peer.send ignores the return value of sendmsg.
- **Minor** `tests/wlsynth.py:583` `PR36:25`: Clean up when the proxy fails to start.
  - The wlsynth proxy context manager reads the ready byte with os.read before any cleanup and raises from __enter__ without calling __exit__.
- **Minor** `tests/wlsynth.py:832` `PR36:26`: Release the window's memfd on failure paths.
  - Window.__init__ allocates the memfd and raises on a missing configure without closing it.
- **Minor** `tests/compositors/proxy.py:205` `PR36:38`: Do not report skipped focus trials as blocked requests.
  - focus() returns status ok with steals_focus false even when every step was untestable.
- **Minor** `tests/compositors/proxy.py:317` `PR36:40`: Keep unexecuted attack checks out of a positive verdict.
  - When the compositor has ended, attacks is a string; passed() skips it (isinstance dict) and can return True.
- **Minor** `tests/compositors/synth.py:107` `PR36:41`: Gate `gtk_surface1.release` on the negotiated version.
  - synth.py sends gtk_surface1 opcode 5 whenever gtk_shell1 exists, without checking the negotiated version.
- **Minor** `tests/test_appimage.py:17` `PR1:16`: Gate real extraction tests on `APPJAIL_INTEGRATION`.
  - HAVE_TOOLS gates the extraction tests on installed tools only, not on APPJAIL_INTEGRATION.
- **Minor** `tests/test_dbus.py:151` `PR1:38`: Keep this proxy failure test independent of Bubblewrap.
  - The proxy failure test monkeypatches PROXY to /bin/false but the proxy is still launched through bwrap.
- **Minor** `tests/test_e2e.py:43` `PR1:39`: Restore the AppJail environment when installation fails.
  - The installed fixture sets os.environ before cli.main and deletes the keys only after the yield, so a failed install leaks the paths. Also: tests/test_xwayland_e2e.py has the same fixture shape (PR1:48)
- **Minor** `tests/test_e2e.py:156` `PR1:40`: Restore the AppImage after the tamper test.
  - test_tampered_image_is_refused uses the shared installed fixture and the test file does not restore the AppImage.
- **Minor** `tests/test_portal.py:212` `PR1:42`: Assert that the opted-in call reached the portal.
  - The opted-in portal test asserts only that AccessDenied is absent, so ServiceUnknown passes.
- **Minor** `tests/test_portal.py:261` `PR1:43`: Stop only the GTK backend started for this fixture.
  - The portal fixture teardown runs pkill -u UID -f xdg-desktop-portal-gtk.
- **Minor** `tests/test_runner.py:825` `PR1:46`: The startup check can match the Bubblewrap wrapper before the app runs.
  - _alive matches `sleep MARKER$` with pgrep -f, and the bubblewrap wrapper's command line ends the same way, so it can match before the app runs.
- **Minor** `tests/test_update_e2e.py:63` `PR1:47`: Fail the end-to-end tests if `runner.prepare` repairs the install.
  - test_update_e2e calls runner.prepare without an extract callback that fails.
- **Minor** `tests/test_xwayland_e2e.py:51` `PR1:48`: Restore the environment if the ImageMagick fixture fails.
  - The ImageMagick fixture sets and deletes os.environ keys around the yield like the e2e fixture.
- **Minor** `tests/test_store.py:33` `PR16:9`: The mode assertion depends on the ambient umask.
  - test_make_private_gives_every_new_directory_mode_0700 expects 0o755 from mkdir(mode=0o755) which depends on the umask.
- **Minor** `tests/test_xwayland_e2e.py:86` `PR16:10`: Do not treat every lost X connection as the known segfault.
  - test_xwayland_e2e skips on any "X connection to :0 broken" in stderr, not only on the known segfault.
- **Minor** `tests/compositors/cinnamon_dbus.py:36` `PR18:5`: Include the screenshot filename in the GNOME arguments.
  - The org.gnome.Shell.Screenshot entry has signature bbs but only two arguments, and the filename is inserted only for a None entry.
- **Minor** `tests/test_camera_portal.py:48` `PR18:6`: A stale socket can make both camera portal tests skip silently.
  - The camera fixture binds pipewire-0 as a listening socket before the daemons start and then waits for is_socket(), which already holds.
- **Minor** `tests/a11y/run.sh:11` `PR30:33`: Check the selected Wayland socket before skipping startup.
  - tests/a11y/run.sh skips starting weston when any weston process exists, not when the wl-a11y socket exists.
- **Minor** `tests/hostview/matrix.py:181` `PR30:34`: Relative paths under a host-path working directory are dropped from variant B.
  - hostview/matrix.py parse_trace drops the directory of AT_FDCWD<dir> and records the bare relative name.
- **Minor** `tests/hostview/matrix.py:246` `PR30:35`: Retain the app's seccomp filter during measurements.
  - hostview/matrix.py never passes seccomp_fd to runtime_args.
- **Minor** `tests/test_limits.py:290` `PR30:38`: Fail the scope cleanup test when `systemctl` fails.
  - test_a_limit_leaves_no_scope_behind uses only the stdout of systemctl list-units and ignores its exit status.
- **Minor** `tests/test_open.py:73` `PR30:39`: Test query rejection with an existing file.
  - The query case uses file:///a?x=1, a path that also does not exist.
- **Minor** `tests/test_private_audio.py:214` `PR30:40`: Compare samples from the same recording interval.
  - The host reference recorder starts before the jail does, and the comparison uses whole recordings.
- **Minor** `tests/test_private_audio.py:214` `PR30:41`: Check that the reference recorder captured samples before skipping.
  - The tests call reference.wait(10) and ignore its status; peak() returns 0 for an empty WAV.
- **Minor** `tests/test_relay_stress.py:121` `PR30:43`: Check the supervisor's framing limit independently of the host limit.
  - For a link above MAX_LINK_BYTES the test sets sup = False without asking the supervisor.
- **Minor** `tests/test_relay_stress.py:229` `PR30:44`: Make the contenders attempt acquisition while the holder is active.
  - The serialisation test starts contenders with a gate pipe and a 0.5 s holder, so their attempts need not overlap the holder.
- **Minor** `tests/test_relay_stress.py:265` `PR30:46`: Compare delivered links with the exact links the workers generated.
  - The workers' links are checked by count and uniqueness (and "z" tails), not against the generated values.
- **Minor** `tests/test_relay_stress.py:938` `PR30:50`: The flood test never observes task-limit exhaustion.
  - The flood test asserts only the final delivery, not that any helper launch failed.
- **Minor** `tests/test_relay.py:182` `PR30:52`: The early-link test relies on timing, not on the marker.
  - The early-link test queues a link right after thread.start() and relies on the relay's one-second settle, not on a marker.
- **Minor** `tests/test_gui_smoke.py:376` `PR31:5`: Wait for Xvfb readiness instead of sleeping.
  - The Xvfb fixture sleeps one second and does not poll for readiness.
- **Minor** `tests/test_cli_update.py:207` `PR33:3`: Assert the installed version in the archived-update test.
  - test_an_archived_repository_is_noted_and_does_not_block checks the notice and exit status, not that the release was installed.
- **Minor** `tests/test_private_audio.py:421` `PR33:4`: The settled check can pass on a transient two-node graph.
  - settled() accepts the first dump that still holds both app nodes (mine <= seen), which the test's own comment says can be a transient state.
- **Minor** `tests/test_private_audio.py:262` `PR17:15`: Require a readable graph before asserting that no camera is visible.
  - node_names returns [] when pw-dump output cannot be parsed, so the no-camera assertion can pass without a graph.
- **Minor** `tests/compositors/clipboard.py:190` `PR17:117`: Report restricted-socket errors instead of testing the full socket.
  - clipboard.py suppresses OSError and RunError around the restricted socket and then runs the directions against whatever app remains.
- **Minor** `tests/compositors/probe.py:100` `PR17:118`: Preserve binary output types when a subprocess fails.
  - probe.run returns a CompletedProcess with a string stderr on failure even when the caller asked for binary output.
- **Minor** `tests/compositors/shared_connection.py:92` `PR17:119`: Service errors are recorded as blocked calls.
  - shared_connection.py records every GLib.Error as reached False, including an error reply from the service.
- **Minor** `tests/compositors/shared_connection.py:127` `PR17:120`: Report bus-discovery failures instead of successful empty measurements.
  - shared_connection.py sets status ok with the names probe.owned_by returned, and owned_by returns an empty list when the busctl output cannot be parsed.
- **Minor** `tests/vm/docs.sh:7` `PR17:121`: Serve the copied site over HTTP for host viewing.
  - docs.sh still tells the reader to open site/index.html directly and zensical.toml keeps the default directory URLs.
- **Minor** `tests/container/run.sh:25` `PR25:7`: Non-root callers can fail `run.sh check` on a copied worktree.
  - tests/container/run.sh mounts /work as a tmpfs with mode=1777 and no owner option, under --userns=keep-id.
- **Minor** `tests/test_private_audio.py:390` `PR18:7`: An unplug probe that fails can pass the audio-graph checks.
  - in_jail's CompletedProcess is not checked and node_names returns [] for empty output.
- **Minor** `tests/compositors/focus_steal.py:124` `PR18:15`: Keep untestable focus trials inconclusive.
  - focus_steal.py sets status ok and steals_focus from the steps that ran, which is false when every step was untestable.
- **Minor** `tests/test_wlproxy_synth.py:453` `PR36:42`: The stalled-memory check can miss a peak that has already drained.
  - The stalled-memory test samples VmRSS once after sender.join(60), not the peak (VmHWM).
- **Minor** `tests/test_cli_update.py:60` `PR1:18`: Compare saved permissions with the pre-update permissions.
  - test_cli_update compares m.permissions with the manifest just loaded and checks only network, gpu and audio, not directory grants.
- **Minor** `tests/test_seccomp.py:35` `PR13:0`: The coverage test cannot detect a removed `clone` rule.
  - test_every_call_flatpak_blocks_is_denied adds clone, clone3, ioctl and personality to the denied set as literal names.
- **Minor** `tests/test_devel.py:170` `PR30:36`: Devel tracing assertions ignore host Yama restrictions.
  - The devel tests assert traceme == 0 unconditionally, without looking at Yama ptrace_scope.
- **Minor** `tests/test_private_audio.py:359` `PR17:16`: The module docstring says tunnels stop following defaults after connection.
  - audiojail.py's docstring still says the tunnels follow the defaults only at connection time, while test_private_audio checks that a later default change adds a link. Also: docs/decisions/desktop/audio-graph.md should be compared with the docstring
- **Trivial** `tests/test_runner.py:817` `PR34:45`: Use a distinct socket in the proxy test double.
  - The proxy test double in test_runner.py yields the upstream socket itself, and the tests assert that same path.
- **Trivial** `tests/test_termfilter_native.py:146` `PR34:46`: Check that the filter drains input after a failed write.
  - The terminal-gone test feeds 100001 bytes, which is only about two read chunks, and asserts the return code.
- **Trivial** `tests/test_wlproxy_synth.py:603` `PR36:16`: Run all four bad-client cases under concurrent load.
  - Same code as PR34:15.
- **Trivial** `tests/test_attest.py:170` `PR1:17`: Set a dummy host token before testing credential isolation.
  - The credential-isolation test does not set a sentinel GITHUB_TOKEN.
- **Trivial** `tests/test_github.py:115` `PR1:19`: Test redirect refusal at the transport boundary.
  - The redirect test replaces _urllib_fetch, so the real transport is not exercised.
- **Trivial** `tests/test_tools.py:54` `PR1:20`: Test a same-size download with the wrong digest.
  - test_mismatching_download_keeps_nothing uses a body of another size (evil*10), which fails the size check before the hash.
- **Trivial** `tests/test_gui_smoke.py:240` `PR14:3`: Keep hit preparation in the source-to-form test.
  - test_gui_smoke patches app.apps.search_hits (line 801), which bypasses the hit cleaning in apps.py.
- **Trivial** `tests/test_gui_smoke.py:630` `PR31:6`: Observe the older search callback before asserting freshness.
  - The stale-search test sleeps and polls for the second result only; it does not record that the older callback was delivered.
- **Trivial** `tests/test_fetcher_url.py:118` `PR4:26`: Make the response omit `Content-Length` in this test.
  - test_download_any_cap_without_content_length only sets HTTP/1.0; Handler still sends Content-Length.
- **Trivial** `tests/test_manifest.py:90` `PR4:27`: Use URL fixtures for the URL rejection cases.
  - The URL source rejection cases are parametrised through make(), which also sets asset_pattern.
- **Trivial** `tests/test_pngclean.py:94` `PR17:13`: Keep the header square to test the decompressed-length check.
  - test_image_data_that_is_not_what_the_header_promises_is_refused rewrites IHDR to 32 by 33, which is refused as non-square before the data length is checked.
- **Trivial** `tests/test_fetcher_url.py:327` `PR24:13`: Test handler wiring through both consumers.
  - test_the_openers_of_check_and_download_use_the_pinned_handlers only calls pinned_handlers.
- **Trivial** `tests/test_claude_hook.py:105` `PR32:13`: Add multi-line and attached-option cases to the policy tables.
  - tests/test_claude_hook.py has no case with an attached or abbreviated option such as sed -ew, --expr=, gh api -XPOST or sort --out=.

