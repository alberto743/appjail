# Output

How appjail prints, for scripts and for reading.

- **Streams.** Results and warnings go to standard output, so a warning stays next to the step that caused it. Errors go
  to standard error, as `error: ...`; a plain `canceled` has no prefix. Warnings are `! warning: ...`.
- **Exit status.** 0 success, 1 error, refusal or cancellation (and for `update`, any app blocked, failed or not
  checked, but not one you declined), 2 usage error, 130 after Ctrl-C. Once an app has started, `run` and `open` return
  the app's own status; links handed to a running app give 0 once its relay has them.
- **JSON.** `list --json`, `search --json` and `index status --json` print one JSON document (ASCII only) and nothing
  else. `list --json` always includes the permissions; an unreadable manifest gives an object with `error`. No other
  command has `--json`: their output is a conversation with prompts.
- **Text.** Every line passes through the text cleaner, which removes terminal control sequences and invisible or
  bidirectional characters from untrusted text. Color is used only for the `warning:` and `error:` prefixes, only on a
  terminal, never with `NO_COLOR` or `TERM=dumb`. On a terminal, long lines wrap at its width with a hanging indent; in
  a pipe or a log each message stays on one line.
- **The app's own output.** On a terminal it is cleaned of control sequences too, unless the app has `raw_terminal`
  or runs with `run --raw` ([untrusted text](../understand/acquisition/untrusted-text.md)).
- **Confirmations.** Prompts default to No, except writing a menu entry in the terminal (`desktop NAME`), which defaults
  to Yes; in the window every prompt defaults to No. `remove`, `reset`, `perms`, `portals` and `desktop` accept `--yes`.
  These do not ask: `desktop --remove` and `--prune`, which only delete appjail's own entries; `index rollback`, which
  can be undone; `update --channel` and `--pattern`, which save what you typed (the update that follows
  still asks before it downloads or installs).
