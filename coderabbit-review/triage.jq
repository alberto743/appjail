def sv: .severity // "-";
def els: if .elsewhere then "\n  - Also check: \(.elsewhere)" else "" end;
def n(g; s): [g[] | select(.severity == s)] | length;
def m(a; v): [a[] | select(.basis == "manual" and .verdict == v)] | length;
def loc: if .file then "`\(.file)\(if .line then ":\(.line)" else "" end)`" else "(review summary, no file)" end;
def t: (if (.title // "") != "" then .title else (.detail // .justification // "" | .[0:110]) end | gsub("\n"; " ") | .[0:140]);
def also: if (.also_check | length) > 0 then " Also quoted in: " + ([.also_check[] | split(":")[1] // "" | split(",")[0:2][]] | unique | .[0:4] | map("`\(.)`") | join(", ")) + "." else "" end;
. as $all
| "# CodeRabbit evidence triaged against HEAD ecea55a\n\nGenerated from `findings-triaged.json` by `triage.jq`. Classes:\n\n"
+ "- **A, still relevant**: the problem is in the HEAD code; each one was confirmed by reading it.\n"
+ "- **B, may apply elsewhere**: the reported instance is fixed, but I read the same claim or code elsewhere in HEAD and it still has the problem (\"Also check\" names where). A finding whose own instance is still present stays in A, with the related places in its \"Also check\" line.\n"
+ "- **C, no longer relevant**: fixed, removed, or about text that no longer exists.\n"
+ "- **U, unverified**: not yet read against HEAD; nothing is claimed about them.\n\n"
+ "`basis` is `manual` (I read the HEAD code, see `curation.json`) or `unverified`.\n\n"
+ "## Counts\n\n| Class | Major | Minor | Trivial | Other | Total |\n|---|---|---|---|---|---|\n"
+ ([$all | group_by(.class)[] | . as $g | "| \($g[0].class) | \(n($g; "Major")) | \(n($g; "Minor")) | \(n($g; "Trivial")) | \(n($g; null)) | \($g | length) |"] | join("\n"))
+ "\n\nChecked by hand: \([$all[] | select(.basis == "manual")] | length) findings (\(m($all; "relevant")) confirmed relevant, \(m($all; "pattern_persists")) pattern persists, \(m($all; "no_longer_relevant")) no longer relevant).\n\n"
+ "## A. Confirmed by reading HEAD\n\n"
+ ([$all[] | select(.class=="A_still_relevant" and .basis=="manual")] | sort_by(-.score) | map("- **\(sv)** \(loc) (\(.uid), \(.tag)): \(t)\n  - \(.note)\(els)\(also)") | join("\n"))
+ "\n\n## B. May apply elsewhere\n\n"
+ ([$all[] | select(.class=="B_may_apply_elsewhere")] | sort_by(-.score) | map("- **\(sv)** \(loc) (\(.uid), \(.tag), \(.verdict)): \(t)\n  - \(.note // .why | rtrimstr("."))\(els)\(also)") | join("\n"))
+ "\n\n## C. No longer relevant\n\n"
+ ([$all[] | select(.class=="C_no_longer_relevant")] | sort_by(.tag) | map("- \(sv) \(loc) (\(.uid), \(.tag)): \(t)\n  - \(.note // .why | rtrimstr("."))") | join("\n"))
+ "\n\n## U. Unverified (not yet read against HEAD)\n\n"
+ ([$all[] | select(.class=="U_unverified")] | sort_by(.tag, .uid) | map("- \(sv) \(loc) (\(.uid), \(.tag)): \(t)") | join("\n"))
+ "\n"
