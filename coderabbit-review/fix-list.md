# Fix list: the findings still relevant at HEAD, in priority order

Generated from `findings-prioritized.json` by `fix-list.jq`; the data come from `priority.jq` and `curation.json`. Only class A (121 findings, each confirmed by reading HEAD) is listed.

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

## P1: 0 findings

Breaks a security or integrity guarantee, or loses or corrupts state.



## P2: 13 findings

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

### commit hygiene (4)

- **Minor** `.githooks/forbidden-patterns:10` `PR17:47`: Reject home paths that start with nonletters.
  - forbidden-patterns still requires a letter after /home/ and /Users/, so /home/12345/x passes both the hook and CI.
- **Minor** `.github/scripts/commit_hygiene.py:29` `PR17:19`: Do not exempt personal addresses that contain `noreply`.
  - Both the hook (grep -viF noreply) and commit_hygiene.problems (noreply anywhere in the address) accept a personal address that merely contains noreply.
- **Minor** `.githooks/commit-msg:12` `PR17:17`: The commit-msg hook misses forbidden text on `#` lines that CI rejects.
  - .githooks/commit-msg runs grep -v '^#' on the message before both checks, so a # line kept by -F or --cleanup=verbatim is not checked, while CI sees the whole message.
- **Minor** `.github/scripts/commit_hygiene.py:38` `PR17:20`: Commit bodies containing U+0001 bypass the hygiene check.
  - commit_hygiene.main splits git log output on the \x01 byte, which a commit body may contain.

### state, races and rollback (review-summary notes) (2)

- **Trivial** (review-summary note) `PR16:12`: bump_tools treats a remote branch found by ls-remote as an existing proposal.
  - bump_tools treats a remote branch found by ls-remote as an existing proposal.
- **Trivial** (review-summary note) `PR25:9`: tests/container/run.sh serve mounts the repository read-write, as CLAUDE.md records.
  - tests/container/run.sh serve mounts the repository read-write, as CLAUDE.md records.

## P3: 9 findings

Documents that promise more than the code, and tests that can pass vacuously.

### documentation (1)

- **Minor** `docs/decisions/project/commit-hygiene.md:11` `PR17:48`: The e-mail rule admits any address that contains "noreply".
  - The hook and commit_hygiene still accept any address that contains noreply (see PR17:17 and PR17:19). Also: docs/decisions/project/commit-hygiene.md

### tests and test tooling (8)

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

## P4: 99 findings

Test, tooling and development-documentation hygiene.

### documentation (3)

- **Minor** `docs/develop/a11y-evidence.md:70` `PR30:6`: Keep the listener active for the raw-bus comparison.
  - tests/a11y/run.sh waits for the keystroke listener to exit before the raw-bus run (section 3), so the raw column has no registered listener.
- **Minor** `docs/develop/a11y-evidence.md:120` `PR30:7`: Test the deregistration broadcast before reporting its removal.
  - The section 4 drop list in tests/a11y/run.sh has EventListenerRegistered but not EventListenerDeregistered.
- **Minor** `docs/develop/testing.md:33` `PR17:79`: Explain recovery from a failed image verification.
  - tests/vm/create.sh and testing.md say nothing about removing a cached image after a failed download or checksum.

### state, races and rollback (review-summary notes) (2)

- **Minor** (review-summary note) `PR35:18`: create.sh downloads straight to the cache path and verifies only when the file is absent.
  - create.sh downloads straight to the cache path and verifies only when the file is absent.
- **Minor** (review-summary note) `PR35:19`: tests/vm/test-guests.sh uses the per-guest test.started marker as proof of ownership and cleanup resolves the 
  - tests/vm/test-guests.sh uses the per-guest test.started marker as proof of ownership and cleanup resolves the guest and PID again; duplicate guest names are not rejected either (PR35:14).

### tests and test tooling (94)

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
- **Minor** `tests/vm/provision.sh:55` `PR34:48`: Record the inputs consumed by provisioning.
  - provision.sh writes provision_stamp at the end, so a pin changed during provisioning is recorded as installed.
- **Minor** `tests/test_relay_stress.py:121` `PR30:42`: Check the original bytes at helper delivery, not just at the FIFO.
  - The agreement test decodes the line with replace and compares only acceptance, not the bytes the helper would receive.
- **Minor** `tests/vm/fetch.sh:19` `PR33:5`: Reject oversized files before replacing the host copy.
  - tests/vm/fetch.sh reads head -c $MAX (not MAX+1), so an oversized file is truncated and still passes the magic check.
- **Minor** `tests/vm/fetch.sh:36` `PR33:6`: A `GUESTDIR` that starts with `-` makes the remote `find` run actions.
  - The GUESTDIR check allows a leading dash and the value goes unquoted into the remote find.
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

## Found elsewhere while fixing: 2

- `E1` (open, like `PR17:1`) `src/appjail/linger.py` SUPERVISOR: stat(): The linger supervisor reads /proc/PID/stat in text mode and catches only OSError; a process name that is not UTF-8 raises UnicodeDecodeError and ends the supervisor. tests/test_rules.py lists it in PROC_TEXT_KNOWN.
- `E2` (fixed, like `PR37:5`) `.claude/hooks/host_exec_guard.py` tokenizer: a backslash-newline outside quotes: Bash removes a backslash-newline before splitting words; the guard ends the command there, so the next line is read as a command of its own and denied ('-e' does not run on the host). Fails closed (a denial, never an allow), so it costs usability only. To fix in the next guard patch. Fixed: a backslash-newline is removed before words are split.

## Closed: 297 findings

| Status | Count |
|---|---|
| fixed | 282 |
| limit | 7 |
| wontfix | 8 |

- `PR34:6` `src/appjail/runner.py:115`: fixed, a193df9
- `PR34:9` `src/appjail/wlproxy.py:509`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR34:20` `.claude/hooks/host_exec_guard.py:430`: fixed, c6f5f92
- `PR34:22` `.claude/hooks/host_exec_guard.py:872`: fixed, c6f5f92
- `PR37:3` `.claude/hooks/host_exec_guard.py:678`: fixed, c6f5f92
- `PR34:21` `.claude/hooks/host_exec_guard.py:432`: fixed, c6f5f92
- `PR37:5` `.claude/hooks/host_exec_guard.py:748`: fixed, c6f5f92
- `PR37:9` `.claude/hooks/host_exec_guard.py:921`: fixed, c6f5f92
- `PR32:5` `.claude/hooks/host_exec_guard.py:223`: fixed, c6f5f92
- `PR32:6` `.claude/hooks/host_exec_guard.py:217`: fixed, c6f5f92
- `PR32:7` `.claude/hooks/host_exec_guard.py:250`: fixed, c6f5f92
- `PR17:6` `src/appjail/dbusproxy.py:151`: fixed, the commit 'Fail closed on D-Bus owner lookups and check owned names that are also confined'
- `PR17:1` `src/appjail/audiomode.py:54`: fixed, the commit 'Tell every Pulse-mode case and read /proc without strict decoding'
- `PR17:7` `src/appjail/dbusproxy.py:163`: fixed, the commit 'Fail closed on D-Bus owner lookups and check owned names that are also confined'
- `PR17:9` `src/appjail/permargs.py:101`: fixed, the commit 'Tell every Pulse-mode case and read /proc without strict decoding'
- `PR5:2` `src/appjail/cmd_index.py:23`: fixed, the commit 'Print the search add command quoted and whole'
- `PR32:8` `.claude/hooks/host_exec_guard.py:262`: fixed, c6f5f92
- `PR32:10` `.claude/hooks/host_exec_guard.py:294`: fixed, c6f5f92
- `PR32:0` `.claude/hooks/host_exec_guard.py:26`: fixed, c6f5f92
- `PR35:8` `src/appjail/install.py:147`: fixed, a193df9
- `PR35:6` `src/appjail/appimage.py:75`: limit, docs/decisions/isolation/tree-check.md
- `PR35:9` `src/appjail/runner.py:90`: fixed, a193df9
- `PR1:15` `src/appjail/updater.py:31`: fixed, 6a6f552
- `PR1:23` `src/appjail/cmd_apps.py:157`: fixed, the commit 'Save a reviewed manifest only if no other command changed it'
- `PR1:33` `src/appjail/history.py:55`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR5:5` `src/appjail/indexstore.py:193`: fixed, 1037795
- `PR8:10` `src/appjail/gui/worker.py:30`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR8:12` `src/appjail/indexstore.py:24`: fixed, 1037795
- `PR18:8` `tests/test_runner_jail.py:130`: fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR6:6` `src/appjail/cmd_open.py:22`: fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR4:21` `src/appjail/fetcher.py:152`: fixed, ee0f3b7
- `PR4:22` `src/appjail/fetcher.py:157`: limit, docs/understand/updates/url-and-file.md
- `PR4:23` `src/appjail/fetcher.py:174`: fixed, ee0f3b7
- `PR6:15` `src/appjail/indexstore.py:100`: fixed, 1037795
- `PR6:17` `src/appjail/manifest.py:163`: wontfix, docs/decisions/project/compatibility.md
- `PR1:4` `src/appjail/cmd_update.py:107`: fixed, 6a6f552
- `PR1:6` `src/appjail/cmd_update.py:123`: fixed, a193df9
- `PR36:6` `native/wlfilter/wlfilter.cpp:791`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR34:8` `src/appjail/wlproxy.py:416`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR35:11` `src/appjail/treecheck.py:44`: fixed, a193df9
- `PR36:33` `src/appjail/wlproxy.py:198`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR1:10` `src/appjail/jail.py:122`: fixed, the commit 'Stop a jail whose launcher died early, and supervise until output ends'
- `PR1:29` `src/appjail/cmd_update.py:64`: fixed, 6a6f552
- `PR8:1` `src/appjail/cmd_apps.py:101`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR8:6` `src/appjail/gui/app.py:103`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR8:7` `src/appjail/gui/apps.py:37`: fixed, the commit 'Keep the bytes of names and links that are not UTF-8'
- `PR8:11` `src/appjail/gui/worker.py:41`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR12:2` `src/appjail/linger.py:31`: fixed, the commit 'Keep the jail and the files of a running app until it ends'
- `PR16:7` `src/appjail/jail.py:274`: fixed, the commit 'Stop a jail whose launcher died early, and supervise until output ends'
- `PR18:4` `src/appjail/jail.py:31`: fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR30:25` `docs/understand/isolation/filesystem.md:58`: fixed, the commit 'Correct the documentation against the code'
- `PR30:29` `src/appjail/cmd_open.py:85`: fixed, the commit 'Keep the jail and the files of a running app until it ends'
- `PR30:51` `tests/test_relay.py:93`: fixed, the commit 'Fix the review of wave 4'
- `PR31:4` `src/appjail/gui/theme.py:248`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR33:1` `src/appjail/gui/drawn.py:44`: fixed, the commit 'Bound the members read from the drawn-image archive'
- `PR4:16` `src/appjail/cmd_updateimage.py:252`: fixed, 6a6f552
- `PR4:33` `src/appjail/indexstore.py:58`: fixed, 1037795
- `PR4:6` `src/appjail/cmd_addimage.py:68`: fixed, the commit 'Copy and read the very file that was checked'
- `PR17:8` `src/appjail/grants.py:161`: fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR17:10` `src/appjail/runner.py:249`: fixed, the commit 'Fall back or fail promptly when a helper cannot start'
- `PR17:12` `src/appjail/wayland.py:204`: fixed, the commit 'Fall back or fail promptly when a helper cannot start'
- `PR17:55` `docs/understand/acquisition/jailed-steps.md:71`: fixed, the commit 'Correct the documentation against the code'
- `PR17:56` `docs/understand/acquisition/manifest.md:43`: fixed, the commit 'Correct the documentation against the code'
- `PR17:91` `docs/reference/commands.md:45`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR17:106` `docs/decisions/desktop/portal-identity.md:24`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR17:113` `docs/decisions/updates/url-check.md:14`: fixed, the commit 'Correct the documentation against the code'
- `PR17:114` `docs/decisions/updates/url-check.md:15`: fixed, the commit 'Correct the documentation against the code'
- `PR24:3` `docs/decisions/acquisition/private-redirects.md:29`: fixed, the commit 'Correct the documentation against the code'
- `PR3:2` `src/appjail/cmd_portals.py:26`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR12:1` `src/appjail/grants.py:91`: fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR34:3` `native/wlfilter/wlfilter.cpp:687`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR34:25` `docs/decisions/isolation/tree-check.md:35`: fixed, a193df9
- `PR34:27` `src/appjail/treecheck.py:73`: limit, docs/decisions/isolation/tree-check.md
- `PR5:1` `src/appjail/catalog.py:129`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR8:4` `src/appjail/desktop.py:384`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR8:14` `tests/test_cmd_index.py:141`: fixed, 1037795
- `PR30:28` `src/appjail/cmd_open.py:47`: fixed, the commit 'Keep the bytes of names and links that are not UTF-8'
- `PR30:30` `src/appjail/relay.py:92`: fixed, the commit 'Keep the bytes of names and links that are not UTF-8'
- `PR4:15` `src/appjail/cmd_updateimage.py:107`: fixed, install.check_unchanged
- `PR17:5` `src/appjail/cmd_update.py:145`: fixed, 6a6f552
- `PR17:89` `docs/reference/catalog-format.md:40`: fixed, the commit 'Correct the documentation against the code'
- `PR5:7` `tests/test_cmd_index.py:374`: fixed, 1037795
- `PR18:3` `src/appjail/gui/dialogs.py:274`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR17:92` `docs/reference/commands.md:165`: fixed, the commit 'Correct the documentation against the code'
- `PR1:26` `src/appjail/cmd_index.py:55`: fixed, 1037795
- `PR1:27` `src/appjail/cmd_index.py:55`: fixed, 1037795
- `PR5:8` (review-summary note): fixed, the commit 'Print the search add command quoted and whole'
- `PR32:14` (review-summary note): limit, docs/develop/testing.md
- `PR32:15` (review-summary note): limit, docs/develop/testing.md
- `PR34:0` `docs/decisions/desktop/wayland-proxy.md:83`: fixed, the commit 'Correct the documentation against the code'
- `PR34:2` `native/wlfilter/wlfilter.cpp:640`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR34:5` `README.md:104`: fixed, the commit 'Correct the documentation against the code'
- `PR34:7` `src/appjail/wayland.py:473`: fixed, the commit 'Fall back or fail promptly when a helper cannot start'
- `PR34:1` `docs/understand/desktop/wayland.md:59`: fixed, the commit 'Correct the documentation against the code'
- `PR34:23` `.claude/hooks/host_exec_guard.py:900`: fixed, c6f5f92
- `PR34:24` `docs/compositor-assessment/proxy-ubuntu-26.04.json:369`: fixed, the commit 'Correct the documentation against the code'
- `PR35:1` `docs/develop/wayland-proxy-design.md:32`: fixed, the commit 'Correct the documentation against the code'
- `PR35:5` `docs/guide/compositors.md:32`: fixed, the commit 'Correct the documentation against the code'
- `PR35:7` `src/appjail/cmd_verify.py:29`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR36:0` `native/wlfilter/Makefile:12`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:1` `native/wlfilter/wlfilter.cpp:406`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:3` `native/wlfilter/wlfilter.cpp:675`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:4` `native/wlfilter/wlfilter.cpp:766`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:5` `native/wlfilter/wlfilter.cpp:777`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:7` `native/wlfilter/wlfilter.cpp:852`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:27` `docs/decisions/desktop/wayland-proxy.md:22`: fixed, the commit 'Correct the documentation against the code'
- `PR36:29` `docs/develop/wayland-proxy-design.md:112`: fixed, the commit 'Correct the documentation against the code'
- `PR36:30` `docs/guide/compositors.md:33`: fixed, the commit 'Correct the documentation against the code'
- `PR37:0` `.claude/hooks/host_exec_guard.py:303`: fixed, c6f5f92
- `PR37:1` `.claude/hooks/host_exec_guard.py:372`: fixed, c6f5f92
- `PR37:4` `.claude/hooks/host_exec_guard.py:699`: fixed, c6f5f92
- `PR37:7` `.claude/hooks/host_exec_guard.py:882`: fixed, c6f5f92
- `PR37:8` `.claude/hooks/host_exec_guard.py:906`: fixed, c6f5f92
- `PR37:12` `docs/develop/performance-evidence.md:126`: fixed, the commit 'Correct the documentation against the code'
- `PR1:9` `src/appjail/github.py:180`: fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR5:4` `src/appjail/cmd_index.py:146`: fixed, 1037795
- `PR8:3` `src/appjail/dbusproxy.py:73`: fixed, the commit 'Clean up what a failed start leaves, and launch without a camera unplugged meanwhile'
- `PR8:9` `src/appjail/gui/console.py:57`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR9:1` `src/appjail/gui/app.py:380`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR11:1` `src/appjail/gui/app.py:265`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR11:2` `src/appjail/gui/apps.py:43`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR14:1` `src/appjail/gui/apps.py:93`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR14:2` `src/appjail/gui/apps.py:94`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR30:2` `docs/decisions/desktop/a11y-bus.md:29`: fixed, the commit 'Correct the documentation against the code'
- `PR30:3` `docs/decisions/desktop/a11y-bus.md:36`: fixed, the commit 'Refuse the accessibility bus by name and its address in [env]'
- `PR30:4` `docs/decisions/desktop/url-handlers.md:96`: fixed, the commit 'Correct the documentation against the code'
- `PR30:5` `docs/decisions/isolation/host-view.md:27`: fixed, the commit 'Correct the documentation against the code'
- `PR30:8` `docs/develop/host-view-evidence.md:177`: fixed, the commit 'Correct the documentation against the code'
- `PR30:9` `docs/develop/url-handler-evidence.md:40`: fixed, the commit 'Correct the documentation against the code'
- `PR30:10` `docs/develop/url-handler-evidence.md:266`: fixed, the commit 'Correct the documentation against the code'
- `PR30:12` `docs/guide/menu-entry.md:37`: fixed, the commit 'Correct the documentation against the code'
- `PR30:13` `docs/guide/permissions.md:39`: fixed, the commit 'Correct the documentation against the code'
- `PR30:14` `docs/reference/commands.md:33`: fixed, the commit 'Correct the documentation against the code'
- `PR30:15` `docs/reference/commands.md:70`: fixed, the commit 'Close a terminal input also when both outputs are redirected'
- `PR30:17` `docs/reference/output.md:8`: fixed, the commit 'Correct the documentation against the code'
- `PR30:18` `docs/reference/permissions.md:25`: fixed, the commit 'Correct the documentation against the code'
- `PR30:19` `docs/understand/acquisition/untrusted-text.md:33`: fixed, the commit 'Close a terminal input also when both outputs are redirected'
- `PR30:20` `docs/understand/desktop/dbus.md:54`: fixed, the commit 'Refuse the accessibility bus by name and its address in [env]'
- `PR30:21` `docs/understand/desktop/dbus.md:77`: fixed, the commit 'Correct the documentation against the code'
- `PR30:22` `docs/understand/desktop/index.md:72`: fixed, the commit 'Correct the documentation against the code'
- `PR30:23` `docs/understand/desktop/menu-entries.md:35`: fixed, the commit 'Correct the documentation against the code'
- `PR30:24` `docs/understand/isolation/bubblewrap.md:77`: fixed, the commit 'Close a terminal input also when both outputs are redirected'
- `PR30:26` `docs/understand/isolation/resource-limits.md:35`: fixed, the commit 'Correct the documentation against the code'
- `PR30:27` `docs/understand/principles.md:64`: fixed, the commit 'Correct the documentation against the code'
- `PR30:31` `src/appjail/relay.py:177`: fixed, the commit 'Keep the jail and the files of a running app until it ends'
- `PR30:32` `src/appjail/store.py:181`: fixed, the commit 'Clean up what a failed start leaves, and launch without a camera unplugged meanwhile'
- `PR31:1` `src/appjail/gui/app.py:525`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:2` `src/appjail/gui/app.py:664`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:3` `src/appjail/gui/dialogs.py:375`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:5` `tests/test_gui_smoke.py:376`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR33:0` `src/appjail/desktop.py:345`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR33:2` `src/appjail/permargs.py:235`: fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR4:14` `src/appjail/cmd_updateimage.py:102`: fixed, 6a6f552
- `PR4:32` `src/appjail/index.py:49`: fixed, the commit 'Print the search add command quoted and whole'
- `PR4:2` `src/appjail/catalog.py:119`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR4:19` `src/appjail/desktop.py:210`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR4:24` `src/appjail/imagesrc.py:52`: fixed, the commit 'Copy and read the very file that was checked'
- `PR6:2` `src/appjail/catalog.py:51`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR6:12` `src/appjail/desktop.py:286`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR17:0` `src/appjail/audiojail.py:231`: fixed, the commit 'Fall back or fail promptly when a helper cannot start'
- `PR17:3` `src/appjail/audiomode.py:108`: fixed, the commit 'Tell every Pulse-mode case and read /proc without strict decoding'
- `PR17:4` `src/appjail/cmd_addimage.py:114`: fixed, the commit 'Name the intranet exception in the add summary'
- `PR17:11` `src/appjail/runtimejail.py:300`: fixed, the commit 'Clean up what a failed start leaves, and launch without a camera unplugged meanwhile'
- `PR17:21` `docs/guide/files.md:17`: fixed, the commit 'Correct the documentation against the code'
- `PR17:23` `docs/stylesheets/appjail.css:10`: fixed, the commit 'Correct the documentation against the code'
- `PR17:25` `docs/understand/acquisition/jailed-steps.md:39`: fixed, the commit 'Correct the documentation against the code'
- `PR17:26` `docs/understand/acquisition/manifest.md:48`: fixed, the commit 'Correct the documentation against the code'
- `PR17:28` `docs/understand/catalog/index.md:35`: fixed, the commit 'Correct the documentation against the code'
- `PR17:30` `docs/understand/desktop/audio.md:42`: fixed, the commit 'Correct the documentation against the code'
- `PR17:31` `docs/understand/desktop/index.md:30`: fixed, the commit 'Correct the documentation against the code'
- `PR17:32` `docs/understand/desktop/index.md:45`: fixed, the commit 'Correct the documentation against the code'
- `PR17:33` `docs/understand/desktop/index.md:50`: fixed, the commit 'Correct the documentation against the code'
- `PR17:34` `docs/understand/desktop/index.md:72`: fixed, the commit 'Correct the documentation against the code'
- `PR17:35` `docs/understand/desktop/portals.md:46`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR17:37` `docs/understand/isolation/index.md:65`: fixed, the commit 'Correct the documentation against the code'
- `PR17:42` `docs/understand/principles.md:70`: fixed, the commit 'Correct the documentation against the code'
- `PR17:44` `docs/understand/updates/blocks.md:8`: fixed, the commit 'Correct the documentation against the code'
- `PR17:45` `docs/understand/updates/blocks.md:15`: fixed, the commit 'Correct the documentation against the code'
- `PR17:46` `docs/understand/updates/url-and-file.md:29`: fixed, the commit 'Correct the documentation against the code'
- `PR17:52` `docs/understand/acquisition/index.md:63`: fixed, the commit 'Correct the documentation against the code'
- `PR17:54` `docs/understand/acquisition/jailed-steps.md:39`: fixed, the commit 'Correct the documentation against the code'
- `PR17:57` `docs/understand/acquisition/manifest.md:46`: fixed, the commit 'Correct the documentation against the code'
- `PR17:59` `docs/understand/desktop/portals.md:24`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR17:60` `docs/understand/isolation/filesystem.md:41`: fixed, the commit 'Correct the documentation against the code'
- `PR17:61` `README.md:55`: fixed, the commit 'Correct the documentation against the code'
- `PR17:64` `SECURITY.md:18`: fixed, the commit 'Correct the documentation against the code'
- `PR17:66` `src/appjail/audiojail.py:65`: fixed, the commit 'Fall back or fail promptly when a helper cannot start'
- `PR17:67` `src/appjail/audiomode.py:108`: fixed, the commit 'Tell every Pulse-mode case and read /proc without strict decoding'
- `PR17:68` `src/appjail/cmd_update.py:144`: fixed, 6a6f552
- `PR17:73` `docs/decisions/acquisition/private-redirects.md:7`: fixed, the commit 'Correct the documentation against the code'
- `PR17:74` `docs/decisions/desktop/audio-graph.md:25`: fixed, the commit 'Correct the documentation against the code'
- `PR17:77` `docs/develop/source-tour.md:67`: fixed, the commit 'Correct the documentation against the code'
- `PR17:82` `docs/guide/dbus.md:58`: fixed, the commit 'Correct the documentation against the code'
- `PR17:84` `docs/guide/installing.md:46`: fixed, the commit 'Correct the documentation against the code'
- `PR17:85` `docs/guide/menu-entry.md:14`: fixed, the commit 'Correct the documentation against the code'
- `PR17:87` `docs/guide/updates.md:13`: fixed, the commit 'Correct the documentation against the code'
- `PR17:90` `docs/reference/commands.md:5`: fixed, the commit 'Correct the documentation against the code'
- `PR17:97` `docs/understand/desktop/wayland.md:15`: fixed, the commit 'Correct the documentation against the code'
- `PR17:98` `docs/understand/isolation/index.md:28`: fixed, the commit 'Correct the documentation against the code'
- `PR17:100` `docs/understand/problem.md:60`: fixed, the commit 'Correct the documentation against the code'
- `PR17:103` `docs/decisions/catalog/strict-data.md:13`: fixed, the commit 'Correct the documentation against the code'
- `PR17:104` `docs/decisions/desktop/camera.md:10`: fixed, the commit 'Correct the documentation against the code'
- `PR17:107` `docs/decisions/isolation/default-grants.md:13`: fixed, the commit 'Correct the documentation against the code'
- `PR17:108` `docs/decisions/isolation/refused-paths.md:9`: fixed, the commit 'Correct the documentation against the code'
- `PR17:112` `docs/decisions/updates/quarantine.md:17`: fixed, the commit 'Correct the documentation against the code'
- `PR24:6` `docs/decisions/project/flatpak-comparison.md:23`: fixed, the commit 'Correct the documentation against the code'
- `PR24:11` `src/appjail/history.py:57`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR24:2` `CLAUDE.md:9`: fixed, the commit 'Correct the documentation against the code'
- `PR24:9` `docs/understand/acquisition/jailed-steps.md:84`: fixed, the commit 'Correct the documentation against the code'
- `PR24:10` `docs/understand/desktop/wayland.md:39`: fixed, the commit 'Correct the documentation against the code'
- `PR25:4` `docs/decisions/project/flatpak-comparison.md:26`: fixed, the commit 'Correct the documentation against the code'
- `PR25:6` `docs/develop/writing-docs.md:10`: fixed, the commit 'Correct the documentation against the code'
- `PR26:1` `src/appjail/cmd_updateimage.py:254`: fixed, 6a6f552
- `PR26:2` `src/appjail/fetcher.py:96`: fixed, ee0f3b7
- `PR26:4` `src/appjail/runner.py:59`: fixed, the commit 'Keep the bytes of names and links that are not UTF-8'
- `PR26:5` `src/appjail/runner.py:60`: fixed, the commit 'Keep the jail and the files of a running app until it ends'
- `PR1:12` `src/appjail/jail.py:215`: fixed, the commit 'Stop a jail whose launcher died early, and supervise until output ends'
- `PR1:34` `src/appjail/index.py:147`: fixed, the commit 'Print the search add command quoted and whole'
- `PR3:0` `README.md:62`: fixed, the commit 'Correct the documentation against the code'
- `PR5:3` `src/appjail/cmd_index.py:33`: fixed, the commit 'Print the search add command quoted and whole'
- `PR7:2` `DESIGN.md:104`: fixed, the commit 'Correct the documentation against the code'
- `PR8:5` `src/appjail/grants.py:151`: fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR11:0` `src/appjail/cmd_desktop.py:36`: fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR18:1` `docs/understand/desktop/wayland.md:39`: fixed, the commit 'Correct the documentation against the code'
- `PR30:16` `docs/reference/files.md:59`: fixed, the commit 'Refuse the accessibility bus by name and its address in [env]'
- `PR4:12` `src/appjail/cmd_update.py:107`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR4:18` `src/appjail/desktop.py:147`: wontfix, 
- `PR4:1` `README.md:172`: fixed, the commit 'Correct the documentation against the code'
- `PR4:3` `src/appjail/cmd_add.py:191`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR4:7` `src/appjail/cmd_apps.py:69`: fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR4:11` `src/appjail/cmd_open.py:49`: fixed, the commit 'Keep the bytes of names and links that are not UTF-8'
- `PR17:36` `docs/understand/isolation/filesystem.md:57`: fixed, the commit 'Correct the documentation against the code'
- `PR17:95` `docs/reference/output.md:16`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR17:105` `docs/decisions/desktop/menu-entries.md:12`: fixed, the commit 'Correct the documentation against the code'
- `PR26:0` `docs/understand/principles.md:64`: fixed, the commit 'Correct the documentation against the code'
- `PR1:7` `src/appjail/cmd_update.py:132`: fixed, 6a6f552
- `PR8:0` `README.md:100`: fixed, the commit 'Correct the documentation against the code'
- `PR10:1` `src/appjail/cmd_index.py:226`: fixed, the commit 'Print the search add command quoted and whole'
- `PR4:0` `README.md:104`: fixed, the commit 'Correct the documentation against the code'
- `PR17:62` `SECURITY.md:10`: fixed, the commit 'Correct the documentation against the code'
- `PR17:102` `docs/compositor-assessment/ASSESSMENT.md:431`: fixed, the commit 'Correct the documentation against the code'
- `PR17:109` `docs/decisions/project/gui.md:11`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR17:110` `docs/decisions/project/output.md:10`: fixed, the commit 'Correct the documentation against the code'
- `PR17:115` `docs/guide/gui.md:15`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR24:7` `docs/decisions/project/flatpak-comparison.md:31`: fixed, the commit 'Correct the documentation against the code'
- `PR7:5` `README.md:46`: fixed, the commit 'Correct the documentation against the code'
- `PR35:16` (review-summary note): fixed, runner.full_check
- `PR1:58` (review-summary note): fixed, the commit 'Save a reviewed manifest only if no other command changed it'
- `PR1:59` (review-summary note): limit, docs/understand/updates/history.md
- `PR1:60` (review-summary note): fixed, indexstore
- `PR3:6` (review-summary note): fixed, cmd_apps.revoke_portal_grants
- `PR5:9` (review-summary note): fixed, indexstore
- `PR8:16` (review-summary note): fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR8:17` (review-summary note): fixed, indexstore
- `PR8:18` (review-summary note): fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR8:19` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR8:20` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR12:3` (review-summary note): wontfix, 
- `PR14:4` (review-summary note): fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR15:2` (review-summary note): limit, docs/understand/desktop/xwayland.md
- `PR15:3` (review-summary note): wontfix, docs/decisions/project/compatibility.md
- `PR16:11` (review-summary note): fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR18:10` (review-summary note): fixed, the commit 'Save a reviewed manifest only if no other command changed it'
- `PR18:11` (review-summary note): fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR30:53` (review-summary note): fixed, the commit 'Check links again at launch, and give a new app no menu entry of an earlier one'
- `PR30:54` (review-summary note): fixed, the commit 'Keep the jail and the files of a running app until it ends'
- `PR4:29` (review-summary note): fixed, the commit 'Check links again at launch, and give a new app no menu entry of an earlier one'
- `PR17:123` (review-summary note): wontfix, docs/decisions/project/compatibility.md
- `PR24:15` (review-summary note): fixed, cmd_updateimage.start_quarantine
- `PR24:14` (review-summary note): fixed, the commit 'Keep the jail and the files of a running app until it ends'
- `PR18:16` `docs/decisions/isolation/refused-paths.md:14`: fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR17:51` `docs/understand/acquisition/evidence.md:78`: fixed, the commit 'Correct the documentation against the code'
- `PR32:12` `docs/develop/testing.md:93`: fixed, c6f5f92
- `PR17:111` `docs/decisions/project/related-projects.md:49`: fixed, the commit 'Correct the documentation against the code'
- `PR24:16` `docs/decisions/project/flatpak-comparison.md:31`: fixed, the commit 'Correct the documentation against the code'
- `PR35:20` (review-summary note): fixed, treecheck.snapshot
- `PR1:61` (review-summary note): fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR5:11` (review-summary note): fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR8:21` (review-summary note): fixed, indexstore
- `PR9:2` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR11:3` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR11:4` (review-summary note): fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR11:5` (review-summary note): fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR11:6` (review-summary note): fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR12:5` (review-summary note): fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR12:6` (review-summary note): wontfix, docs/decisions/project/compatibility.md
- `PR12:7` (review-summary note): fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR14:5` (review-summary note): fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR18:12` (review-summary note): fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR18:13` (review-summary note): fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR18:14` (review-summary note): wontfix, docs/decisions/project/compatibility.md
- `PR31:7` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:8` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR33:7` (review-summary note): fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR33:8` (review-summary note): wontfix, 
- `PR14:3` `tests/test_gui_smoke.py:240`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:6` `tests/test_gui_smoke.py:630`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'

