def sv: .severity // "-";
def loc: if .file then "`\(.file)\(if .line then ":\(.line)" else "" end)`" else "(review-summary note)" end;
def t: (if (.title // "") != "" then .title else (.note // "" | .[0:110]) end | gsub("\n"; " ") | .[0:130]);
def nt: (.note // "" | gsub("\n"; " ") | if length > 230 then .[0:230] + "…" else . end);
def els: if .elsewhere then " Also: \(.elsewhere | .[0:160])" else "" end;
def entry: "- **\(sv)** \(loc) `\(.uid)`: \(t)\n  - \(nt)\(els)";
# Usage: jq -r --slurpfile fixed fixed.json --slurpfile found found-elsewhere.json -f fix-list.jq findings-prioritized.json > fix-list.md
# fixed.json maps a finding's uid to {status: fixed | limit | wontfix, ref: commit or page, note}; those are left out
# of the open list and counted at the end.
def closed: $fixed[0][.uid] != null;
def tier(p): [.[] | select(.class == "A_still_relevant" and .priority == p and (closed | not))];
def done: [.[] | select(.class == "A_still_relevant" and closed)];
def closed_section:
  done as $d
  | "## Closed: \($d | length) findings\n\n"
    + (if ($d | length) == 0 then "None yet."
       else "| Status | Count |\n|---|---|\n"
            + ([$d[] | $fixed[0][.uid].status] | group_by(.) | map("| \(.[0]) | \(length) |") | join("\n"))
            + "\n\n" + ([$d[] | "- `\(.uid)` \(loc): \($fixed[0][.uid].status), \($fixed[0][.uid].ref // "")"] | join("\n"))
       end);
def found_section:
  "## Found elsewhere while fixing: \($found[0] | length)\n\n"
  + ([$found[0][] | "- `\(.id)` (\(.status), like `\(.related)`) `\(.file)` \(.where): \(.note)"] | join("\n"));
def section(p; intro):
  tier(p) as $t
  | "## \(p): \($t | length) findings\n\n\(intro)\n\n"
    + ([$t | group_by(.theme)[] | sort_by(-.score) | "### \(.[0].theme) (\(length))\n\n" + (map(entry) | join("\n"))] | join("\n\n"));

"# Fix list: the findings still relevant at HEAD, in priority order\n\n"
+ "Generated from `findings-prioritized.json` by `fix-list.jq`; the data come from `priority.jq` and `curation.json`. Only class A (\(tier("P1") + tier("P2") + tier("P3") + tier("P4") | length) findings, each confirmed by reading HEAD) is listed.\n\n"
+ "## How a finding gets its priority\n\n"
+ "The priority is about the damage if the finding is left alone, not about CodeRabbit's wording. It follows the place of the problem and CodeRabbit's own severity and category, and a few review-summary notes (no file) are placed by hand.\n\n"
+ "| Priority | What it is | Rule |\n|---|---|---|\n"
+ "| **P1** | Shipped code or the Claude Code host guard that breaks a security or integrity guarantee, or loses or corrupts state | `src/` or `.claude/` with severity Major, or CodeRabbit category Security & Privacy or Data Integrity; plus review-summary notes about revoked grants restored, grants left behind, half-written state, a proxy or mount exposure |\n"
+ "| **P2** | Other defects in shipped code, the GUI, the hooks and the commit-hygiene checks | the rest of `src/`, `src/appjail/gui/`, `.githooks/`, `.github/`, the other review-summary notes |\n"
+ "| **P3** | Documentation that states more than the code does, and tests that can pass without testing | `docs/understand`, `docs/reference`, `docs/decisions`, README, SECURITY, CLAUDE; Major findings in `tests/` |\n"
+ "| **P4** | Test, tooling and development-documentation hygiene | other `tests/`, test tooling, compositor assessment, `docs/develop`, `docs/guide` |\n\n"
+ "Inside a priority the findings are grouped by area of the code and sorted by CodeRabbit's severity. Each entry has the note from `curation.json`, which says what the HEAD code does, and an \"Also:\" line where the same problem is in other places.\n\n"
+ "## Suggested order of work\n\n"
+ "1. **Host guard bypasses** (P1, `.claude/hooks/host_exec_guard.py`): the hard rule of CLAUDE.md depends on it. Fix by class, not one finding at a time: option abbreviations and attached options (`sed`, `sort`, `uniq`, `tree`, `rg`, `gh api`, `git -c`), the order of the substitution and `cd` checks, quoted parentheses, and path normalisation before `realpath`.\n"
+ "2. **Update and install integrity** (P1): the swap, its rollback, the check records and the quarantine state are written in separate steps (`install._swap_in`, `updater`, `treecheck`); group them in one change with a lock or a single record.\n"
+ "3. **Index store**: no lock anywhere in `indexstore.py` (`install`, `rollback`, `sweep`); one lock fixes about eight findings.\n"
+ "4. **Grants that outlive their owner**: portal revocation on `remove`, the `perms` rewrite that can restore a revoked grant, a scheme revoked between `open` and `run`, the handler consent bound to a name only.\n"
+ "5. **Manifest validation on load** (`manifest.py`, `grants.py`): strict validation makes it impossible to remove a grant that a newer version refuses; one change in the loader and the schema notes.\n"
+ "6. **Documentation that over-claims** (P3): the same few sentences recur (quarantine without its exceptions, host network, `network_host`, microphone in pulse mode, key files in a granted folder); fix them once in `principles.md` and the concept pages and the rest follow.\n"
+ "7. P2 and P4 as time allows; the test findings that leak environment variables or depend on the umask are one small helper each.\n\n"
+ section("P1"; "Breaks a security or integrity guarantee, or loses or corrupts state.") + "\n\n"
+ section("P2"; "Defects in shipped code that do not cross a security boundary, and the commit-hygiene checks.") + "\n\n"
+ section("P3"; "Documents that promise more than the code, and tests that can pass vacuously.") + "\n\n"
+ section("P4"; "Test, tooling and development-documentation hygiene.") + "\n\n"
+ found_section + "\n\n"
+ closed_section + "\n"
