# Fix list: the findings still relevant at HEAD, in priority order

Generated from `findings-prioritized.json` by `fix-list.jq`; the data come from `priority.jq` and `curation.json`. Only class A (0 findings, each confirmed by reading HEAD) is listed.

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



## P2: 0 findings

Defects in shipped code that do not cross a security boundary, and the commit-hygiene checks.



## P3: 0 findings

Documents that promise more than the code, and tests that can pass vacuously.



## P4: 0 findings

Test, tooling and development-documentation hygiene.



## Found elsewhere while fixing: 2

- `E1` (open, like `PR17:1`) `src/appjail/linger.py` SUPERVISOR: stat(): The linger supervisor reads /proc/PID/stat in text mode and catches only OSError; a process name that is not UTF-8 raises UnicodeDecodeError and ends the supervisor. tests/test_rules.py lists it in PROC_TEXT_KNOWN.
- `E2` (fixed, like `PR37:5`) `.claude/hooks/host_exec_guard.py` tokenizer: a backslash-newline outside quotes: Bash removes a backslash-newline before splitting words; the guard ends the command there, so the next line is read as a command of its own and denied ('-e' does not run on the host). Fails closed (a denial, never an allow), so it costs usability only. To fix in the next guard patch. Fixed: a backslash-newline is removed before words are split.

## Closed: 418 findings

| Status | Count |
|---|---|
| fixed | 403 |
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
- `PR34:19` `tests/test_wlproxy.py:445`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR35:11` `src/appjail/treecheck.py:44`: fixed, a193df9
- `PR34:31` `tests/bench/bench.py:472`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR36:39` `tests/compositors/proxy.py:282`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:28` `tests/bench/bench.py:137`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:32` `tests/bench/bench.py:542`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR36:22` `tests/wlsynth.py:313`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR36:33` `src/appjail/wlproxy.py:198`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:35` `tests/compositors/proxy_report.py:36`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR36:43` `tests/wlsynth.py:194`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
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
- `PR30:37` `tests/test_limits.py:225`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:45` `tests/test_relay_stress.py:249`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:47` `tests/test_relay_stress.py:478`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:48` `tests/test_relay_stress.py:503`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:49` `tests/test_relay_stress.py:556`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:51` `tests/test_relay.py:93`: fixed, the commit 'Fix the review of wave 4'
- `PR31:4` `src/appjail/gui/theme.py:248`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR33:1` `src/appjail/gui/drawn.py:44`: fixed, the commit 'Bound the members read from the drawn-image archive'
- `PR4:16` `src/appjail/cmd_updateimage.py:252`: fixed, 6a6f552
- `PR4:33` `src/appjail/indexstore.py:58`: fixed, 1037795
- `PR4:6` `src/appjail/cmd_addimage.py:68`: fixed, the commit 'Copy and read the very file that was checked'
- `PR17:8` `src/appjail/grants.py:161`: fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR17:10` `src/appjail/runner.py:249`: fixed, the commit 'Fall back or fail promptly when a helper cannot start'
- `PR17:12` `src/appjail/wayland.py:204`: fixed, the commit 'Fall back or fail promptly when a helper cannot start'
- `PR17:47` `.githooks/forbidden-patterns:10`: fixed, the commit 'Commit hook: check "#" lines too, and accept only real no-reply addresses'
- `PR17:48` `docs/decisions/project/commit-hygiene.md:11`: fixed, the commit 'Commit hook: check "#" lines too, and accept only real no-reply addresses'
- `PR17:55` `docs/understand/acquisition/jailed-steps.md:71`: fixed, the commit 'Correct the documentation against the code'
- `PR17:56` `docs/understand/acquisition/manifest.md:43`: fixed, the commit 'Correct the documentation against the code'
- `PR17:91` `docs/reference/commands.md:45`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR17:106` `docs/decisions/desktop/portal-identity.md:24`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR17:113` `docs/decisions/updates/url-check.md:14`: fixed, the commit 'Correct the documentation against the code'
- `PR17:114` `docs/decisions/updates/url-check.md:15`: fixed, the commit 'Correct the documentation against the code'
- `PR24:3` `docs/decisions/acquisition/private-redirects.md:29`: fixed, the commit 'Correct the documentation against the code'
- `PR3:2` `src/appjail/cmd_portals.py:26`: fixed, the commit 'Clean up the portals of a removed app step by step, and let them be revoked later'
- `PR12:1` `src/appjail/grants.py:91`: fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR17:19` `.github/scripts/commit_hygiene.py:29`: fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR34:39` `tests/survey/sigformat.py:74`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:42` `tests/survey/signatures.py:120`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:3` `native/wlfilter/wlfilter.cpp:687`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR34:25` `docs/decisions/isolation/tree-check.md:35`: fixed, a193df9
- `PR34:27` `src/appjail/treecheck.py:73`: limit, docs/decisions/isolation/tree-check.md
- `PR34:48` `tests/vm/provision.sh:55`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR5:1` `src/appjail/catalog.py:129`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR8:4` `src/appjail/desktop.py:384`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR8:14` `tests/test_cmd_index.py:141`: fixed, 1037795
- `PR30:28` `src/appjail/cmd_open.py:47`: fixed, the commit 'Keep the bytes of names and links that are not UTF-8'
- `PR30:30` `src/appjail/relay.py:92`: fixed, the commit 'Keep the bytes of names and links that are not UTF-8'
- `PR30:42` `tests/test_relay_stress.py:121`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR33:5` `tests/vm/fetch.sh:19`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR33:6` `tests/vm/fetch.sh:36`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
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
- `PR34:11` `tests/test_wlproxy_synth.py:52`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:12` `tests/test_wlproxy_synth.py:103`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:13` `tests/test_wlproxy_synth.py:485`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:16` `tests/test_wlproxy_synth.py:703`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:17` `tests/test_wlproxy.py:300`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:18` `tests/test_wlproxy.py:425`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:35` `tests/compositors/proxy_report.py:41`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:36` `tests/compositors/proxy_report.py:48`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:40` `tests/survey/sigformat.py:77`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:43` `tests/survey/signatures.py:122`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:49` `tests/vm/test-guests.sh:105`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR34:1` `docs/understand/desktop/wayland.md:59`: fixed, the commit 'Correct the documentation against the code'
- `PR34:10` `tests/compositors/synth.py:74`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:14` `tests/test_wlproxy_synth.py:517`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:15` `tests/test_wlproxy_synth.py:617`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR34:23` `.claude/hooks/host_exec_guard.py:900`: fixed, c6f5f92
- `PR34:24` `docs/compositor-assessment/proxy-ubuntu-26.04.json:369`: fixed, the commit 'Correct the documentation against the code'
- `PR34:29` `tests/bench/bench.py:353`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:30` `tests/bench/bench.py:459`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:33` `tests/bench/bench.py:667`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:34` `tests/bench/bench.py:858`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:38` `tests/compositors/proxy.py:314`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:41` `tests/survey/signatures.py:36`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR34:47` `tests/test_treecheck.py:272`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR35:1` `docs/develop/wayland-proxy-design.md:32`: fixed, the commit 'Correct the documentation against the code'
- `PR35:5` `docs/guide/compositors.md:32`: fixed, the commit 'Correct the documentation against the code'
- `PR35:7` `src/appjail/cmd_verify.py:29`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR35:12` `tests/bench/bench.py:345`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR35:14` `tests/vm/test-guests.sh:28`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR36:0` `native/wlfilter/Makefile:12`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:1` `native/wlfilter/wlfilter.cpp:406`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:3` `native/wlfilter/wlfilter.cpp:675`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:4` `native/wlfilter/wlfilter.cpp:766`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:5` `native/wlfilter/wlfilter.cpp:777`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:7` `native/wlfilter/wlfilter.cpp:852`: fixed, the commit 'Close or refuse in the Wayland proxy what it cannot own'
- `PR36:14` `tests/test_wlproxy_synth.py:147`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR36:23` `tests/wlsynth.py:316`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR36:24` `tests/wlsynth.py:449`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR36:25` `tests/wlsynth.py:583`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR36:26` `tests/wlsynth.py:832`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR36:27` `docs/decisions/desktop/wayland-proxy.md:22`: fixed, the commit 'Correct the documentation against the code'
- `PR36:29` `docs/develop/wayland-proxy-design.md:112`: fixed, the commit 'Correct the documentation against the code'
- `PR36:30` `docs/guide/compositors.md:33`: fixed, the commit 'Correct the documentation against the code'
- `PR36:38` `tests/compositors/proxy.py:205`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR36:40` `tests/compositors/proxy.py:317`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR36:41` `tests/compositors/synth.py:107`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR37:0` `.claude/hooks/host_exec_guard.py:303`: fixed, c6f5f92
- `PR37:1` `.claude/hooks/host_exec_guard.py:372`: fixed, c6f5f92
- `PR37:4` `.claude/hooks/host_exec_guard.py:699`: fixed, c6f5f92
- `PR37:7` `.claude/hooks/host_exec_guard.py:882`: fixed, c6f5f92
- `PR37:8` `.claude/hooks/host_exec_guard.py:906`: fixed, c6f5f92
- `PR37:12` `docs/develop/performance-evidence.md:126`: fixed, the commit 'Correct the documentation against the code'
- `PR1:9` `src/appjail/github.py:180`: fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR1:16` `tests/test_appimage.py:17`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:38` `tests/test_dbus.py:151`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:39` `tests/test_e2e.py:43`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:40` `tests/test_e2e.py:156`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:42` `tests/test_portal.py:212`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:43` `tests/test_portal.py:261`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:46` `tests/test_runner.py:825`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:47` `tests/test_update_e2e.py:63`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:48` `tests/test_xwayland_e2e.py:51`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR5:4` `src/appjail/cmd_index.py:146`: fixed, 1037795
- `PR8:3` `src/appjail/dbusproxy.py:73`: fixed, the commit 'Clean up what a failed start leaves, and launch without a camera unplugged meanwhile'
- `PR8:9` `src/appjail/gui/console.py:57`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR9:1` `src/appjail/gui/app.py:380`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR11:1` `src/appjail/gui/app.py:265`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR11:2` `src/appjail/gui/apps.py:43`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR14:1` `src/appjail/gui/apps.py:93`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR14:2` `src/appjail/gui/apps.py:94`: fixed, the commit 'Refuse catalog text that is not valid, and keep sources whole'
- `PR16:0` `.github/scripts/bump_tools.py:165`: fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR16:1` `.github/scripts/bump_tools.py:196`: fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR16:9` `tests/test_store.py:33`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR16:10` `tests/test_xwayland_e2e.py:86`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR18:5` `tests/compositors/cinnamon_dbus.py:36`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR18:6` `tests/test_camera_portal.py:48`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR30:0` `.github/scripts/check_platforms.py:82`: fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR30:2` `docs/decisions/desktop/a11y-bus.md:29`: fixed, the commit 'Correct the documentation against the code'
- `PR30:3` `docs/decisions/desktop/a11y-bus.md:36`: fixed, the commit 'Refuse the accessibility bus by name and its address in [env]'
- `PR30:4` `docs/decisions/desktop/url-handlers.md:96`: fixed, the commit 'Correct the documentation against the code'
- `PR30:5` `docs/decisions/isolation/host-view.md:27`: fixed, the commit 'Correct the documentation against the code'
- `PR30:6` `docs/develop/a11y-evidence.md:70`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR30:7` `docs/develop/a11y-evidence.md:120`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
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
- `PR30:33` `tests/a11y/run.sh:11`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR30:34` `tests/hostview/matrix.py:181`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR30:35` `tests/hostview/matrix.py:246`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR30:38` `tests/test_limits.py:290`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:39` `tests/test_open.py:73`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR30:40` `tests/test_private_audio.py:214`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR30:41` `tests/test_private_audio.py:214`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR30:43` `tests/test_relay_stress.py:121`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:44` `tests/test_relay_stress.py:229`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:46` `tests/test_relay_stress.py:265`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:50` `tests/test_relay_stress.py:938`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR30:52` `tests/test_relay.py:182`: fixed, the commit 'Relay and limits tests: bounded, cleaned up, and only about their own processes'
- `PR31:1` `src/appjail/gui/app.py:525`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:2` `src/appjail/gui/app.py:664`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:3` `src/appjail/gui/dialogs.py:375`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:5` `tests/test_gui_smoke.py:376`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR33:0` `src/appjail/desktop.py:345`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR33:2` `src/appjail/permargs.py:235`: fixed, the commit 'Close the leftovers of the review in the shipped code'
- `PR33:3` `tests/test_cli_update.py:207`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR33:4` `tests/test_private_audio.py:421`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR4:14` `src/appjail/cmd_updateimage.py:102`: fixed, 6a6f552
- `PR4:31` `.github/workflows/build-dist.yml:29`: fixed, the commit 'Let the automation scripts recover from a failed run'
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
- `PR17:15` `tests/test_private_audio.py:262`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR17:17` `.githooks/commit-msg:12`: fixed, the commit 'Commit hook: check "#" lines too, and accept only real no-reply addresses'
- `PR17:18` `.github/scripts/bump_tools.py:198`: fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR17:20` `.github/scripts/commit_hygiene.py:38`: fixed, the commit 'Let the automation scripts recover from a failed run'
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
- `PR17:79` `docs/develop/testing.md:33`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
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
- `PR17:117` `tests/compositors/clipboard.py:190`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR17:118` `tests/compositors/probe.py:100`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR17:119` `tests/compositors/shared_connection.py:92`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR17:120` `tests/compositors/shared_connection.py:127`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR17:121` `tests/vm/docs.sh:7`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR24:0` `.github/scripts/check_platforms.py:78`: fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR24:1` `.github/scripts/check_platforms.py:115`: fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR24:6` `docs/decisions/project/flatpak-comparison.md:23`: fixed, the commit 'Correct the documentation against the code'
- `PR24:11` `src/appjail/history.py:57`: fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR24:2` `CLAUDE.md:9`: fixed, the commit 'Correct the documentation against the code'
- `PR24:9` `docs/understand/acquisition/jailed-steps.md:84`: fixed, the commit 'Correct the documentation against the code'
- `PR24:10` `docs/understand/desktop/wayland.md:39`: fixed, the commit 'Correct the documentation against the code'
- `PR25:4` `docs/decisions/project/flatpak-comparison.md:26`: fixed, the commit 'Correct the documentation against the code'
- `PR25:6` `docs/develop/writing-docs.md:10`: fixed, the commit 'Correct the documentation against the code'
- `PR25:7` `tests/container/run.sh:25`: fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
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
- `PR18:7` `tests/test_private_audio.py:390`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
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
- `PR35:18` (review-summary note): fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR35:19` (review-summary note): fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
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
- `PR18:15` `tests/compositors/focus_steal.py:124`: fixed, the commit 'Measuring tools: no verdict without a trial, no wait without an end'
- `PR18:16` `docs/decisions/isolation/refused-paths.md:14`: fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR36:42` `tests/test_wlproxy_synth.py:453`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR1:18` `tests/test_cli_update.py:60`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR13:0` `tests/test_seccomp.py:35`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR30:36` `tests/test_devel.py:170`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR17:51` `docs/understand/acquisition/evidence.md:78`: fixed, the commit 'Correct the documentation against the code'
- `PR32:12` `docs/develop/testing.md:93`: fixed, c6f5f92
- `PR17:16` `tests/test_private_audio.py:359`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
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
- `PR16:12` (review-summary note): fixed, the commit 'Let the automation scripts recover from a failed run'
- `PR18:12` (review-summary note): fixed, the commit 'Bind only the trust store, grant removable media only while mounted, resolve .. through links'
- `PR18:13` (review-summary note): fixed, the commit 'Keep a grant refused since it was saved removable'
- `PR18:14` (review-summary note): wontfix, docs/decisions/project/compatibility.md
- `PR31:7` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:8` (review-summary note): fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR33:7` (review-summary note): fixed, the commit 'Touch only appjail's own entries, icons and history, and go on after a failure'
- `PR33:8` (review-summary note): wontfix, 
- `PR25:9` (review-summary note): fixed, the commit 'Guest and container scripts: nothing unverified, truncated or not ours'
- `PR34:45` `tests/test_runner.py:817`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR34:46` `tests/test_termfilter_native.py:146`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR36:16` `tests/test_wlproxy_synth.py:603`: fixed, the commit 'Proxy tests: the synthetic peers fail alone, and the checks see what they claim'
- `PR1:17` `tests/test_attest.py:170`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:19` `tests/test_github.py:115`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR1:20` `tests/test_tools.py:54`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR14:3` `tests/test_gui_smoke.py:240`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR31:6` `tests/test_gui_smoke.py:630`: fixed, the commit 'Let the window finish its commands, and show and send what the user sees'
- `PR4:26` `tests/test_fetcher_url.py:118`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR4:27` `tests/test_manifest.py:90`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR17:13` `tests/test_pngclean.py:94`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR24:13` `tests/test_fetcher_url.py:327`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'
- `PR32:13` `tests/test_claude_hook.py:105`: fixed, the commit 'Tests: check the real effect, restore what they change, and fail instead of passing on nothing'

