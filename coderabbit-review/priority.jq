# Adds `area`, `theme` and `priority` (P1 to P4) to every finding of class A in findings-triaged.json.
# Usage: jq -f priority.jq findings-triaged.json > findings-prioritized.json
# The rules are written out in fix-list.jq's header; the manual overrides are at the end.

def area:
  if .file == null then "summary"
  elif (.file | test("^\\.claude")) then "claude-hook"
  elif (.file | test("^\\.githooks|^\\.github")) then "ci-hooks"
  elif (.file | test("^src/appjail/gui")) then "src-gui"
  elif (.file | test("^src/")) then "src"
  elif (.file | test("^native|^tests/(compositors|survey|bench|hostview|a11y|vm|container)")) then "tools"
  elif (.file | test("^tests/")) then "tests"
  elif (.file | test("^docs/(understand|reference|decisions)|^README|^SECURITY|^CLAUDE|^DESIGN")) then "docs-spec"
  elif (.file | test("^docs/|\\.md$")) then "docs-other"
  else "other" end;

def theme:
  if .file == null then "state, races and rollback (review-summary notes)"
  elif (.file | test("^\\.claude")) then "Claude Code host guard"
  elif (.file | test("^\\.githooks|^\\.github/scripts/(commit_hygiene)")) then "commit hygiene"
  elif (.file | test("^\\.github")) then "CI and release tooling"
  elif (.file | test("gui/")) then "GUI"
  elif (.file | test("src/appjail/(cmd_update|cmd_updateimage|updater|install|cmd_add|cmd_addimage|appimage|treecheck|runner|store)")) then "install, update and integrity"
  elif (.file | test("src/appjail/(index|cmd_index|catalog|indexstore)")) then "catalog and index"
  elif (.file | test("src/appjail/(jail|runtimejail|grants|manifest|valid|seccomp|dbusproxy|wlproxy|wayland|relay|audio|fetcher|attest|github)")) then "jail, grants and proxies"
  elif (.file | test("src/appjail/")) then "commands and desktop integration"
  elif (.file | test("^tests/")) then "tests and test tooling"
  elif (.file | test("^native")) then "tests and test tooling"
  else "documentation" end;

def base:
  area as $a
  | if $a == "claude-hook" or $a == "src" then
      (if .severity == "Major" or .category == "Security & Privacy" or .category == "Data Integrity & Integration" then "P1" else "P2" end)
    elif $a == "src-gui" or $a == "ci-hooks" then "P2"
    elif $a == "summary" then
      (if .category == "Security & Privacy" or .category == "Data Integrity & Integration" then "P1" else "P2" end)
    elif $a == "docs-spec" then "P3"
    elif $a == "tests" then (if .severity == "Major" then "P3" else "P4" end)
    else "P4" end;

# test-guest tooling is never above P4; the review-summary notes carry no file or useful category, so the ones that break a
# security or integrity guarantee (a revoked grant restored, grants left behind, state left half written) are P1 by hand
def override: {"PR35:18": "P4", "PR35:19": "P4", "PR35:14": "P4",
  "PR1:59": "P1", "PR1:60": "P1", "PR8:17": "P1", "PR8:16": "P1", "PR3:6": "P1", "PR35:16": "P1", "PR1:58": "P1", "PR18:10": "P1",
  "PR30:53": "P1", "PR18:11": "P1", "PR24:14": "P1", "PR4:29": "P1", "PR18:12": "P1"};

map(if .class == "A_still_relevant"
    then . as $f | .area = area | .theme = theme
         | .priority = (override[$f.uid] // base)
    else . end)
