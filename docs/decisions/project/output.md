# One output vocabulary, errors on stderr

*Decision on [the project](index.md).*

**Context.** `list` once printed every field of an app on one line, and the commands used four different label styles,
which made output hard to scan.

**Decision.** Every command prints through one small vocabulary (labeled values, tables, bullets, notes, warnings,
errors) and every line passes through the text cleaner first. Errors go to standard error; results and warnings go to
standard output, so a warning stays next to the step that caused it; a pipe or script gets the warnings with the
results, and one that needs the results alone uses `--json`. `list`
prints each app with its fields as bullets (`--table` for one row per app), and the permissions moved to `list -l`.
Color only on a terminal, only on the warning and error prefixes, and never with `NO_COLOR` or a dumb terminal.
`--json` exists on the three read-only listing commands only (`list`, `search`, `index status`).

**Rejected.** A formatting library (standard-library rule); `--json` on commands that change something (their output is
a conversation with prompts, and scripts have `--yes` where it is allowed); color everywhere (it breaks pipes and
logs).

**Consequences.** Scripts that matched the old text had to change. The window shows the same text in its output pane.
