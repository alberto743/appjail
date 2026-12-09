# CodeRabbit evidence triaged against HEAD ecea55a

Generated from `findings-triaged.json` by `triage.jq`. Classes:

- **A, still relevant**: the problem is in the HEAD code. `relevant` = confirmed (the code was reported at HEAD, is unchanged since the reviewed tag, or I read it); `likely_relevant` = the lines moved but the quoted names still exist.
- **B, may apply elsewhere**: the reported instance is gone or changed, but the same kind of problem is probably still there, or the code identifiers it quotes also occur in other files of HEAD (listed as `also_check`, a hint from a name search).
- **C, no longer relevant**: fixed, removed, or about text that no longer exists.
- **D, unclear**: not testable mechanically (mostly review-summary notes without a file) and not checked by hand.

`basis` says how the verdict was reached: `manual` (I read the HEAD code, see `curation.json`) or `mechanical` (line and identifier comparison). An unchanged line proves the finding was not fixed, not that CodeRabbit was right.

## Counts

| Class | Major | Minor | Trivial | Other | Total |
|---|---|---|---|---|---|
| A_still_relevant | 96 | 345 | 15 | 1 | 457 |
| B_may_apply_elsewhere | 3 | 5 | 0 | 0 | 8 |
| C_no_longer_relevant | 9 | 8 | 0 | 0 | 17 |
| D_unclear | 6 | 49 | 22 | 2 | 79 |

Checked by hand: 31 findings (7 confirmed relevant, 2 pattern persists, 22 no longer relevant).

## A. Confirmed by reading HEAD

- **Major** `src/appjail/cmd_index.py:23` (PR5:2, v0.2.1): Quote the catalog URL in the printed `appjail add` command.
  - cmd_index.add_hint prints `appjail add --url <target>` with the catalog's text unquoted; a catalog is untrusted and a terminal user may paste the line.
- **Major** `.claude/hooks/host_exec_guard.py:294` (PR32:10, v0.7.2): An unexpected exception in the hook lets a denied command run.
  - main() has no try/except: an unexpected exception exits non-zero without a deny decision, and a non-blocking hook error lets the command run. Also quoted in: `src/appjail/catalog.py`, `src/appjail/cmd_desktop.py`, `src/appjail/seccomp.py`.
- **Major** `.claude/hooks/host_exec_guard.py:26` (PR32:0, v0.7.2): Deny a second positional operand for `uniq`. Without that check, `uniq` can write files outside the scratch directory.
  - uniq is in READ_ONLY and host_exec_guard.py has no uniq operand check (only sort, printf, find, rg, tree): `uniq in ~/.bashrc` is not stopped.
- **Major** `src/appjail/cmd_portals.py:26` (PR3:2, v0.1.2): Allow grant cleanup after app removal.
  - cmd_portals still aborts with `unknown app` when the manifest is gone, so grants of a removed app cannot be revoked. Also quoted in: `src/appjail/cli.py`, `src/appjail/cmd_apps.py`.
- **Major** (review summary, no file) (PR5:8, v0.2.1): An accepted catalog publisher can supply a URL that passes the HTTPS checks but has meaning to a shell. Search
  - Same defect as PR5:2: cmd_index.add_hint prints the catalog URL unquoted.
- **Minor** `docs/reference/files.md:59` (PR30:16, v0.7.0): `AT_SPI_BUS_ADDRESS` is accepted in `[env]`, but the reference says it is reserved.
  - AT_SPI_BUS_ADDRESS is set by runtimejail but is not in grants.ENV_REFUSED. Also quoted in: `docs/reference/policy.md`, `src/appjail/grants.py`, `tests/test_env.py`.
- **Minor** (review summary, no file) (PR5:9, v0.2.1): If rollback is interrupted after replacing current.json but before replacing previous.json, both files contain
  - indexstore.rollback writes current.json, then previous.json, without a journal: an interruption between them leaves both files holding the older catalog.

## A. Highest-ranked other findings (score order, top 60)

| # | Sev | Where | Finding | Status | Tag |
|---|---|---|---|---|---|
| 1 | Major | `src/appjail/runner.py:115` | The re-extraction branch records a snapshot taken after the hash, so a changed AppImage can be accepted without a hash check. | open_at_head | HEAD |
| 2 | Major | `src/appjail/wlproxy.py:509` | Close received descriptors when filtering fails. | open_at_head | HEAD |
| 3 | Major | `.claude/hooks/host_exec_guard.py:430` | Resolve write destinations before collapsing parent components. | open_at_head | HEAD |
| 4 | Major | `.claude/hooks/host_exec_guard.py:872` | Check substitutions in the directory where Bash runs them. | open_at_head | HEAD |
| 5 | Major | `.claude/hooks/host_exec_guard.py:678` | Ask when the `awk` program is not known. | open_at_head | HEAD |
| 6 | Major | `.claude/hooks/host_exec_guard.py:432` | Check actual glob destinations before allowing writes. | open_at_head | HEAD |
| 7 | Major | `.claude/hooks/host_exec_guard.py:748` | Apply protected-descendant checks to recursive copies. | open_at_head | HEAD |
| 8 | Major | `.claude/hooks/host_exec_guard.py:921` | Relative script names resolve from the project root, not the Bash directory. | open_at_head | HEAD |
| 9 | Major | `src/appjail/appimage.py:125` | Reject a symlinked extraction root before `check_tree` walks it. | open_code_unchanged | v0.1.0 |
| 10 | Major | `src/appjail/portal.py:48` | Legacy app names keep their old portal identity, so a new name can inherit its grants. | open_code_unchanged | v0.3.0 |
| 11 | Major | `.claude/hooks/host_exec_guard.py:223` | Replace the per-tool denylist for the `READ_ONLY` utilities with exact option allowlists. | open_code_unchanged | v0.7.2 |
| 12 | Major | `.claude/hooks/host_exec_guard.py:217` | Check the arguments that Bash will supply to restricted tools. | open_code_unchanged | v0.7.2 |
| 13 | Major | `.claude/hooks/host_exec_guard.py:250` | Option matching in the git denylist misses attached values and long-option abbreviations, so those forms still run programs. | open_code_unchanged | v0.7.2 |
| 14 | Major | `src/appjail/dbusproxy.py:151` | Owner lookup errors make the launch check fail open. | open_code_unchanged | v0.5.0 |
| 15 | Major | `src/appjail/audiomode.py:54` | Parse the Unix socket table without strict text decoding. | open_code_unchanged | v0.5.0 |
| 16 | Major | `src/appjail/dbusproxy.py:163` | Owned names that also appear in `dbus_filter` skip the shared-owner check. | open_code_unchanged | v0.5.0 |
| 17 | Major | `src/appjail/permargs.py:101` | `perms --deny mic` saves a pulse-mode app without disclosing that capture stays available. | open_code_unchanged | v0.5.0 |
| 18 | Major | `SECURITY.md:15` | The documented vulnerability reporting route is disabled. | open_code_unchanged | v0.5.0 |
| 19 | Major | `src/appjail/fetcher.py:90` | Validate the decoded host before following a redirect. | open_code_unchanged | v0.5.0 |
| 20 | Major | `src/appjail/install.py:147` | Verify the image after taking the metadata that will be cached. | open_at_head | HEAD |
| 21 | Major | `docs/develop/wayland-proxy-design.md:88` | The design allows one upstream connection for several clients. | open_at_head | HEAD |
| 22 | Major | `src/appjail/appimage.py:75` | The metadata check can miss changes made through a shared mapping after a full check. | open_at_head | HEAD |
| 23 | Major | `src/appjail/runner.py:90` | A failed `verify` leaves a record that lets later starts skip the pin check. | open_at_head | HEAD |
| 24 | Major | `src/appjail/updater.py:31` | Give distinct digestless assets separate quarantine clocks. | open_code_unchanged | v0.1.0 |
| 25 | Major | `src/appjail/cmd_apps.py:157` | Prevent permission edits and updates from overwriting each other. | open_code_unchanged | v0.1.0 |
| 26 | Major | `src/appjail/history.py:55` | Keep unrelated manifest edits out of AppJail's history commits. | open_code_unchanged | v0.1.0 |
| 27 | Major | `src/appjail/cmd_portals.py:28` | Revoking one app's grants can revoke grants of an app with a colliding name. | open_code_unchanged | v0.1.2 |
| 28 | Major | `src/appjail/indexstore.py:193` | Preserve the displaced catalog until rollback commits. | open_code_unchanged | v0.2.1 |
| 29 | Major | `src/appjail/gui/worker.py:30` | Preserve foreground commands when the window closes. | open_code_unchanged | v0.3.0 |
| 30 | Major | `src/appjail/indexstore.py:24` | Migrate existing sources before reserving `appjail-db`. | open_code_unchanged | v0.3.0 |
| 31 | Major | `tests/test_runner_jail.py:130` | Restrict cleanup to directories that this fixture created. | open_code_unchanged | v0.6.0 |
| 32 | Major | `src/appjail/cmd_open.py:22` | Preserve the selected file when resolving symlinks. | open_code_unchanged | v0.2.0 |
| 33 | Major | `src/appjail/fetcher.py:152` | Do not treat a changed strong ETag as current based only on samples. | open_code_unchanged | v0.2.0 |
| 34 | Major | `src/appjail/fetcher.py:157` | Scope `304` responses to the resource that supplied the validator. | open_code_unchanged | v0.2.0 |
| 35 | Major | `src/appjail/fetcher.py:174` | Bind all fingerprint samples to one HTTP representation. | open_code_unchanged | v0.2.0 |
| 36 | Major | `src/appjail/indexstore.py:100` | Serialize registry read-modify-write operations. | open_code_unchanged | v0.2.0 |
| 37 | Major | `src/appjail/manifest.py:163` | Upgrading makes existing app manifests unloadable. | open_code_unchanged | v0.2.0 |
| 38 | Major | `src/appjail/updater.py:129` | A concurrent URL update can install bytes that do not match the pinned digest. | open_code_unchanged | v0.2.0 |
| 39 | Major | `native/wlfilter/wlfilter.cpp:791` | Close received descriptors if filtering fails. | open_at_head | HEAD |
| 40 | Major | `src/appjail/wlproxy.py:416` | A full compositor backlog can stall the whole proxy loop. | open_at_head | HEAD |
| 41 | Major | `tests/test_wlproxy.py:445` | Bound the readiness wait and clean up on startup failure. | open_at_head | HEAD |
| 42 | Major | `src/appjail/treecheck.py:44` | Bound the timestamp-guard wait. | open_at_head | HEAD |
| 43 | Major | `tests/bench/bench.py:472` | Stop the latency benchmark when the peer disconnects. | open_at_head | HEAD |
| 44 | Major | `tests/compositors/proxy.py:282` | Keep the unfiltered control from invalidating the proxy trial. | open_at_head | HEAD |
| 45 | Major | `tests/bench/bench.py:137` | Vary and record the order of competing benchmarks. | open_at_head | HEAD |
| 46 | Major | `tests/bench/bench.py:542` | Put the filter readiness wait inside a bounded cleanup scope. | open_at_head | HEAD |
| 47 | Major | `docs/develop/wayland-proxy-design.md:79` | Account for descriptors attached to dropped bytes. | open_at_head | HEAD |
| 48 | Major | `tests/wlsynth.py:313` | Contain synthetic decode failures to the affected connection. | open_at_head | HEAD |
| 49 | Minor | `src/appjail/wlproxy.py:198` | Reject a reused object ID before `_track` changes the recorded type. | open_at_head | HEAD |
| 50 | Major | `tests/compositors/proxy_report.py:36` | Handle the string form of `attacks`. | open_at_head | HEAD |
| 51 | Major | `tests/wlsynth.py:194` | Wake the selector for pauses that have already expired. | open_at_head | HEAD |
| 52 | Major | `src/appjail/jail.py:122` | Handle launcher death before the watchdog opens the FIFO. | open_code_unchanged | v0.1.0 |
| 53 | Major | `src/appjail/cmd_update.py:64` | Allow a digestless candidate to prove tier 1 after download. | open_code_unchanged | v0.1.0 |
| 54 | Major | `tests/test_reuse.py:20` | Add license metadata for `.coderabbit.yaml` before enabling this check. | open_code_unchanged | v0.1.0 |
| 55 | Minor | `src/appjail/cmd_apps.py:101` | Attempt permission-store cleanup separately from document cleanup. | open_code_unchanged | v0.3.0 |
| 56 | Major | `src/appjail/gui/app.py:103` | Limit the output processed in each poll. | open_code_unchanged | v0.3.0 |
| 57 | Major | `src/appjail/gui/apps.py:37` | Handle invalid UTF-8 as an unreadable manifest. | open_code_unchanged | v0.3.0 |
| 58 | Major | `src/appjail/gui/worker.py:41` | Keep the output reader alive after the GUI closes. | open_code_unchanged | v0.3.0 |
| 59 | Major | `src/appjail/linger.py:31` | Keep unreaped processes in the lifetime check. | open_code_unchanged | v0.3.4 |
| 60 | Major | `src/appjail/jail.py:274` | Keep timeout monitoring active until output capture finishes. | open_code_unchanged | v0.4.0 |

The remaining A findings are in `findings-triaged.json` (filter `class == "A_still_relevant"`).

## B. May apply elsewhere

- **Minor** `src/appjail/cmd_index.py:55` (PR1:26, v0.1.0, pattern_persists): An index update can install over a baseline the user did not review.
  - No pin any more, but indexstore.install is a read-modify-write of state.json with no lock: a rollback between the preview and the install is not detected Also quoted in: `tests/test_index_e2e.py`.
- **Minor** `src/appjail/cmd_index.py:55` (PR1:27, v0.1.0, pattern_persists): Concurrent index updates can leave the pin on a pruned snapshot.
  - No prune loop any more, but indexstore.install/rollback take no lock, so two concurrent index updates can interleave state.json and previous.json Also quoted in: `tests/test_index_e2e.py`.
- **Major** `src/appjail/portal.py:42` (PR1:36, v0.1.0, no_longer_relevant): Distinct app names can map to the same portal application ID, which lets one app receive another app's document grants.
  - portal.app_id escapes '_' and '-' injectively Also quoted in: `docs/develop/source-tour.md`, `src/appjail/runner.py`, `src/appjail/runtimejail.py`, `tests/test_cmd_portals.py`.
- **Major** `src/appjail/cmd_add.py:218` (PR4:4, v0.2.0, no_longer_relevant): Keep a fresh install from replacing or deleting another install.
  - store.app_lock serialises the per-app transaction Also quoted in: `docs/develop/architecture.md`, `docs/develop/source-tour.md`.
- **Minor** `docs/reference/policy.md:54` (PR18:0, v0.6.0, no_longer_relevant): Refuse `JAVA_TOOL_OPTIONS` like the other loader hooks.
  - JAVA_TOOL_OPTIONS is in grants.ENV_REFUSED_HOOKS and docs/reference/policy.md Also quoted in: `src/appjail/grants.py`, `tests/policy_tables.py`, `tests/test_env.py`.
- **Major** `src/appjail/manifest.py:204` (PR1:13, v0.1.0, no_longer_relevant): Reject writable parents of protected startup files.
  - grants.py walks PERSIST_HOME_FILES and refuses a writable directory that holds one (e.g. ~/.config/git) Also quoted in: `docs/reference/policy.md`, `src/appjail/grants.py`.
- **Minor** `docs/compositor-assessment/ASSESSMENT.md:378` (PR17:101, v0.5.0, no_longer_relevant): Describe the current unknown-interface rule.
  - The unknown-interface wording is no longer in ASSESSMENT.md Also quoted in: `src/appjail/wayland.py`, `tests/test_wayland.py`.
- **Minor** `src/appjail/indexsync.py:201` (PR1:35, v0.1.0, no_longer_relevant): Make interrupted snapshot publication recoverable.
  - the file no longer exists at HEAD Also quoted in: `src/appjail/cli.py`, `src/appjail/cmd_index.py`, `tests/test_index_e2e.py`.

## C. No longer relevant

- Major `src/appjail/jail.py:209` (PR1:11, v0.1.0): Bound stdout and stderr from untrusted extraction.
  - jail.run bounds the captured output (max_output)
- Major `src/appjail/cmd_add.py:218` (PR1:3, v0.1.0): Serialize the complete per-app update transaction.
  - store.app_lock serialises the per-app transaction
- Minor (review summary, no file) (PR1:57, v0.1.0): Distinct valid installation names can map to the same portal application ID. When both apps have portals enabl
  - portal.app_id escapes _ and - injectively, so distinct names give distinct IDs (same as PR1:36)
- Minor `src/appjail/cmd_index.py:15` (PR1:24, v0.1.0): Read search results and commit information from one snapshot.
  - The pinned-snapshot index model (indexsync, PINNED) no longer exists
- Minor `tests/vm/test.sh:10` (PR1:50, v0.1.0): Preserve pytest argument boundaries across SSH.
  - tests/vm/test.sh quotes each argument
- Minor (review summary, no file) (PR3:5, v0.1.2): Distinct installed names can normalize to the same portal ID. AppJail checks install uniqueness by local name,
  - portal.app_id escapes _ and - injectively, so distinct names give distinct IDs (same as PR1:36)
- Major `src/appjail/indexstore.py:180` (PR4:25, v0.2.0): A failed install can leave a source without a current catalog file.
  - indexstore.install replaces files atomically and never moves current.json
- Major `src/appjail/indexstore.py:203` (PR5:6, v0.2.1): Keep registered source directories outside the sweep.
  - indexstore.sweep now removes only .*.tmp files, no source directories
- Minor (review summary, no file) (PR5:10, v0.2.1): Every index update sweeps the shared index root before fetching, even when only one source was selected. Clean
  - indexstore.sweep removes only .*.tmp files, never a source directory
- Minor `README.md:46` (PR7:5, v0.2.2): Limit the `passt` requirement to isolated networking.
  - The README no longer states the passt requirement this way; the requirement is in docs/reference/permissions.md
- Major (review summary, no file) (PR8:15, v0.3.0): The new encoding separates current app names but does not separate old and new portal identities. A new ID can
  - The ID encoding at HEAD is injective; the old-to-new identity transition concerns installs made before v0.3.0 only
- Minor `src/appjail/valid.py:14` (PR15:1, v0.3.7): Validation accepts Unicode digits that the X geometry parser rejects.
  - DISPLAY_SIZE_RE uses [0-9] classes
- Major `src/appjail/console.py:80` (PR16:6, v0.4.0): Serialized JSON output is truncated at 2000 characters.
  - console.json prints with max_len=None
- Major `src/appjail/audiomode.py:80` (PR17:2, v0.5.0): Refuse direct Pulse access when the server cannot be identified.
  - audiomode.usable_pulse refuses when the serving program cannot be identified
- Major `docs/understand/desktop/network.md:24` (PR17:96, v0.5.0): The network page overstates isolation for host addresses on other interfaces.
  - network.md and permissions.md now say the LAN stays reachable and loopback and the host's own addresses do not
- Minor `docs/guide/files.md:93` (PR17:83, v0.5.0): Make the udev example match its description.
  - The udev example is no longer in docs/guide/files.md
- Major `.claude/hooks/host_exec_guard.py:33` (PR32:1, v0.7.2): Split commands on merged punctuation tokens such as `;\n`, `&\n` and `&&\n`.
  - _tokens splits runs of punctuation with PUNCTUATION.findall

## D. Unclear (not checked)

- Minor `src/appjail/cmd_index.py:41` (PR1:25, v0.1.0): Use a private staging directory for each update.
- Major `src/appjail/cmd_update.py:102` (PR1:30, v0.1.0): Do not skip a recorded quarantine hash when the pending candidate changes.
- Minor `DESIGN.md:53` (PR1:52, v0.1.0): Step 5 says tier 1 is deferred, but `add` assigns tier 1.
- Minor `README.md:123` (PR1:56, v0.1.0): Make tier-4 hash protection conditional on consent.
- Minor (review summary, no file) (PR1:58, v0.1.0): An update writes the permissions from the manifest it loaded before the release lookup and confirmation. If th
- Minor (review summary, no file) (PR1:59, v0.1.0): The updater replaces the tree, image, markers, and manifest separately. If the process is forcibly terminated 
- Minor (review summary, no file) (PR1:60, v0.1.0): Catalogue install and rollback update the recorded commits before switching the tree used by search. A failure
- Trivial (review summary, no file) (PR1:61, v0.1.0): When an asset without a GitHub digest fails comparison against the recorded quarantine hash, the updater corre
- Minor `src/appjail/cmd_update.py:132` (PR1:7, v0.1.0): Start each candidate's quarantine when that candidate is first seen.
- Minor (review summary, no file) (PR3:6, v0.1.2): When revocation fails or stops partway through, removal can leave grants in the host portal and still delete t
- Minor `README.md:104` (PR4:0, v0.2.0): Make the install examples runnable.
- Minor (review summary, no file) (PR4:29, v0.2.0): A generated desktop handler binds the user's file consent to an app name, not to a particular installation. If
- Minor `CLAUDE.md:19` (PR5:0, v0.2.1): CLAUDE.md gives two push triggers for commits.
- Trivial (review summary, no file) (PR5:11, v0.2.1): The documented format break intentionally refuses bare owner/repo entries. Beyond refusing old input, head can
- Minor `CLAUDE.md:74` (PR7:0, v0.2.2): Pushes conflict between the project overview and the Git rule.
- Minor `DESIGN.md:209` (PR7:4, v0.2.2): The verification section says a modified extracted tree makes `run` refuse. It re-extracts.
- Minor `README.md:130` (PR7:6, v0.2.2): State the audio and GPU defaults here.
- Minor `README.md:211` (PR7:8, v0.2.2): Describe manifest history as best effort.
- Minor `README.md:100` (PR8:0, v0.3.0): Limit the ask-first guarantee to commands that prompt.
- Minor (review summary, no file) (PR8:16, v0.3.0): Removal now promises a clean slate for non-document portal decisions as well as document grants. A failed docu
- Minor (review summary, no file) (PR8:17, v0.3.0): The commit recorded in index status is not guaranteed to describe the catalog search is reading. An interrupti
- Minor (review summary, no file) (PR8:18, v0.3.0): The stronger directory policy correctly stops launches that would expose shared temporary directories, but it 
- Minor (review summary, no file) (PR8:19, v0.3.0): The GUI keeps the CLI's default-No confirmation, but its modal review only includes the last 40 output lines. 
- Minor (review summary, no file) (PR8:20, v0.3.0): Closing a confirmation dialog cancels safely, but closing the main window after consent can exit while a daemo
- Trivial (review summary, no file) (PR8:21, v0.3.0): A custom source named appjail-db was valid before the upgrade. The new registry reader rejects that entry as m
- Trivial (review summary, no file) (PR9:2, v0.3.1): The deferred menu-entry request is not tied to the Add command that owns it. The GUI saves the app-name snapsh
- Minor `src/appjail/cmd_index.py:226` (PR10:1, v0.3.2): Show the full revision in status.
- Trivial (review summary, no file) (PR11:3, v0.3.3): Continuing from an untouched editor can revoke an existing handler’s writable-file access. At the merge base, 
- Trivial (review summary, no file) (PR11:4, v0.3.3): An installed app’s refused MIME declarations can make its host-side editor extend beyond the screen. The new d
- Trivial (review summary, no file) (PR11:5, v0.3.3): The GUI uses display text as the MIME identifier it sends back to the CLI. The shared filter accepts MIME iden
- Trivial (review summary, no file) (PR11:6, v0.3.3): Launcher refresh now rereads the installed entry for data it discards after already capturing the MIME list an
- Minor (review summary, no file) (PR12:3, v0.3.4): The new host-side GTK cache refresh scans the effective XDG hicolor tree, not just icons Appjail wrote. The ne
- Minor (review summary, no file) (PR12:4, v0.3.4): A timeout or process-start failure in the new GTK refresh escapes after the desktop files have changed and pre
- Trivial (review summary, no file) (PR12:5, v0.3.4): An existing manifest with a newly refused home-relative write grant fails validation on load. This stops launc
- Trivial (review summary, no file) (PR12:6, v0.3.4): Saving linger makes that app's manifest unreadable to the merge-base version, which rejects unknown permission
- Trivial (review summary, no file) (PR12:7, v0.3.4): A malformed nonempty saved commit in either snapshot now blocks both update and rollback for that source, even
- Minor (review summary, no file) (PR14:4, v0.3.6): Keep the exact validated catalog source separate from its display text. The base GUI printed search results bu
- Trivial (review summary, no file) (PR14:5, v0.3.6): Make permission carryover explicit when a catalog hit replaces an Add draft, or reset the draft to defaults. T
- Trivial (review summary, no file) (PR14:6, v0.3.6): Keep catalog and portal reads off the Tk event thread. Opening Portals now waits for a permission-store scan b
- Minor (review summary, no file) (PR15:2, v0.3.7): AppJail can proceed with rootful launch without the window manager that is meant to provide focus and stacking
- Minor (review summary, no file) (PR15:3, v0.3.7): Switching back to Wayland or rootless Xwayland does not restore manifest compatibility with the merge base. Th
- Minor (review summary, no file) (PR16:11, v0.4.0): New D-Bus rules correctly prevent launch with a forbidden grant, but also strand otherwise valid installed man
- Trivial (review summary, no file) (PR16:12, v0.4.0): The new helper-pin bot treats a remote branch as proof that it already proposed the update. If a run stops aft
- Minor `docs/compositor-assessment/ASSESSMENT.md:431` (PR17:102, v0.5.0): Wait for SSH before waiting for cloud-init.
- Minor `docs/decisions/project/gui.md:11` (PR17:109, v0.5.0): Document the menu-entry confirmation default.
- Minor `docs/decisions/project/output.md:10` (PR17:110, v0.5.0): State that pipes also receive warnings.
- Minor `docs/decisions/project/related-projects.md:49` (PR17:111, v0.5.0): Re-check the feature comparisons for this release.
- Minor `docs/guide/gui.md:15` (PR17:115, v0.5.0): Document the limit on dialog review text.
- Minor (review summary, no file) (PR17:123, v0.5.0): A binary-only rollback cannot recover apps whose manifests now persist mic, camera, full_wayland, or a nondefa
- Minor `tests/test_private_audio.py:198` (PR17:14, v0.5.0): Check that the host tone was audible before failing the recording test.
- Minor `tests/test_private_audio.py:359` (PR17:16, v0.5.0): The module docstring says tunnels stop following defaults after connection.
- Minor `docs/understand/principles.md:11` (PR17:40, v0.5.0): Limit the execution rule to code outside the jail.
- Minor `SECURITY.md:10` (PR17:62, v0.5.0): Include later supported systems.
- Minor (review summary, no file) (PR18:10, v0.6.0): An environment-only edit saves a complete manifest derived from the permissions read before confirmation. If a
- Minor (review summary, no file) (PR18:11, v0.6.0): Fedora trust-store support binds the whole host /etc/pki tree, not just the CA trust data needed for TLS. On a
- Trivial (review summary, no file) (PR18:12, v0.6.0): The decision permits removable-media mounts, but the launch check accepts any qualifying resolved path under t
- Trivial (review summary, no file) (PR18:13, v0.6.0): Blocking the new Cinnamon names is intentional, but an existing manifest with a newly refused grant cannot be 
- Trivial (review summary, no file) (PR18:14, v0.6.0): Saving a nonempty environment table keeps the manifest at schema 1 but produces a key the merge-base reader re
- - `README.md` (PR18:17, v0.6.0): The README names only the Debian package for the GUI.
- Minor (review summary, no file) (PR18:9, v0.6.0): Reset promises an empty private home on the next launch, but deletion errors are ignored and completion is rep
- Minor (review summary, no file) (PR24:14, v0.6.1): The new run lock measures the launcher’s lifetime, not confirmed jail exit. On abrupt launcher death, the kern
- Minor (review summary, no file) (PR24:15, v0.6.1): The new pending.AppImage.part file is shared by all update attempts for an app, and cleanup can unlink it whil
- Minor `docs/decisions/project/flatpak-comparison.md:31` (PR24:16, v0.6.1): Qualify the owner-pinning guarantee.
- Minor `docs/decisions/desktop/camera.md:32` (PR24:5, v0.6.1): Reconcile the portal measurement with the earlier result.
- Minor `docs/decisions/project/flatpak-comparison.md:31` (PR24:7, v0.6.1): State when quarantine does not apply.
- Minor `docs/decisions/deferred.md:28` (PR25:2, v0.6.1): Correct the file-association status.
- Trivial (review summary, no file) (PR25:9, v0.6.1): The documented read-write exception for live preview lets Zensical see source edits and write generated output
- Minor (review summary, no file) (PR30:53, v0.7.0): When a scheme is revoked after cmd_open validates a URL but before runner loads the manifest for a fresh launc
- Minor (review summary, no file) (PR30:54, v0.7.0): When an old launch closes the last reader, another launch can replace the now-stale FIFO under the directory l
- - `src/appjail/gui/app.py` (PR30:56, v0.7.0): Exclude URL schemes from the file-type selection guard.
- Trivial (review summary, no file) (PR31:7, v0.7.1): The portal-grant read no longer blocks Tk, but its completion opens a blocking Portals dialog inside the share
- Trivial (review summary, no file) (PR31:8, v0.7.1): A newer search replaces the visible results but does not replace the work. Each request starts a separate work
- Major `.claude/hooks/host_exec_guard.py:300` (PR32:11, v0.7.2): Check unquoted heredoc bodies without shell quote rules.
- Major (review summary, no file) (PR32:14, v0.7.2): The documented review step is not enforced by the script gate. The hook accepts a tracked launcher that matche
- Major (review summary, no file) (PR32:15, v0.7.2): The guard checks the script in the project checkout before Bash executes the request, but does not bind that c
- Major `.claude/hooks/host_exec_guard.py:71` (PR32:2, v0.7.2): Do not recognize heredocs inside quoted arguments.
- Major `.claude/hooks/host_exec_guard.py:195` (PR32:3, v0.7.2): Reject standalone environment changes that affect later commands.
- Trivial (review summary, no file) (PR33:7, v0.7.3): The icon decision says a private-copy write failure must be a note, not an install or update failure. The firs
- Trivial (review summary, no file) (PR33:8, v0.7.3): An interruption after AppJail commits the new tree and manifest but before it removes the previous private ico

