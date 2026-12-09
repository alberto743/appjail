def sv: .severity // "-";
def n(g; s): [g[] | select(.severity == s)] | length;
def m(a; v): [a[] | select(.basis == "manual" and .verdict == v)] | length;
def loc: if .file then "`\(.file)\(if .line then ":\(.line)" else "" end)`" else "(review summary, no file)" end;
def t: (if (.title // "") != "" then .title else (.detail // .justification // "" | .[0:110]) end | gsub("\n"; " ") | .[0:140]);
def also: if (.also_check | length) > 0 then " Also quoted in: " + ([.also_check[] | split(":")[1] // "" | split(",")[0:2][]] | unique | .[0:4] | map("`\(.)`") | join(", ")) + "." else "" end;
. as $all
| "# CodeRabbit evidence triaged against HEAD ecea55a\n\nGenerated from `findings-triaged.json` by `triage.jq`. Classes:\n\n"
+ "- **A, still relevant**: the problem is in the HEAD code. `relevant` = confirmed (the code was reported at HEAD, is unchanged since the reviewed tag, or I read it); `likely_relevant` = the lines moved but the quoted names still exist.\n"
+ "- **B, may apply elsewhere**: the reported instance is gone or changed, but the same kind of problem is probably still there, or the code identifiers it quotes also occur in other files of HEAD (listed as `also_check`, a hint from a name search).\n"
+ "- **C, no longer relevant**: fixed, removed, or about text that no longer exists.\n"
+ "- **D, unclear**: not testable mechanically (mostly review-summary notes without a file) and not checked by hand.\n\n"
+ "`basis` says how the verdict was reached: `manual` (I read the HEAD code, see `curation.json`) or `mechanical` (line and identifier comparison). An unchanged line proves the finding was not fixed, not that CodeRabbit was right.\n\n"
+ "## Counts\n\n| Class | Major | Minor | Trivial | Other | Total |\n|---|---|---|---|---|---|\n"
+ ([$all | group_by(.class)[] | . as $g | "| \($g[0].class) | \(n($g; "Major")) | \(n($g; "Minor")) | \(n($g; "Trivial")) | \(n($g; null)) | \($g | length) |"] | join("\n"))
+ "\n\nChecked by hand: \([$all[] | select(.basis == "manual")] | length) findings (\(m($all; "relevant")) confirmed relevant, \(m($all; "pattern_persists")) pattern persists, \(m($all; "no_longer_relevant")) no longer relevant).\n\n"
+ "## A. Confirmed by reading HEAD\n\n"
+ ([$all[] | select(.class=="A_still_relevant" and .basis=="manual")] | sort_by(-.score) | map("- **\(sv)** \(loc) (\(.uid), \(.tag)): \(t)\n  - \(.note)\(also)") | join("\n"))
+ "\n\n## A. Highest-ranked other findings (score order, top 60)\n\n| # | Sev | Where | Finding | Status | Tag |\n|---|---|---|---|---|---|\n"
+ ([$all[] | select(.class=="A_still_relevant" and .basis=="mechanical")] | .[0:60] | to_entries | map("| \(.key+1) | \(.value|sv) | \(.value|loc) | \(.value|t|gsub("\\|";"/")) | \(.value.status) | \(.value.tag) |") | join("\n"))
+ "\n\nThe remaining A findings are in `findings-triaged.json` (filter `class == \"A_still_relevant\"`).\n\n## B. May apply elsewhere\n\n"
+ ([$all[] | select(.class=="B_may_apply_elsewhere")] | sort_by(-.score) | map("- **\(sv)** \(loc) (\(.uid), \(.tag), \(.verdict)): \(t)\n  - \(.note // .why | rtrimstr("."))\(also)") | join("\n"))
+ "\n\n## C. No longer relevant\n\n"
+ ([$all[] | select(.class=="C_no_longer_relevant")] | sort_by(.tag) | map("- \(sv) \(loc) (\(.uid), \(.tag)): \(t)\n  - \(.note // .why | rtrimstr("."))") | join("\n"))
+ "\n\n## D. Unclear (not checked)\n\n"
+ ([$all[] | select(.class=="D_unclear")] | sort_by(.tag, .uid) | map("- \(sv) \(loc) (\(.uid), \(.tag)): \(t)") | join("\n"))
+ "\n"
