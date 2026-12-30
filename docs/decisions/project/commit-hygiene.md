# Commit messages checked for personal data

*Decision on [the project](index.md).*

**Context.** Everything pushed to the public repository is world-readable, commit messages included. Commits made from
web sessions once carried a trailer linking the session; they were removed from the history and force-pushed, the one
exception to never rewriting pushed history.

**Decision.** A `commit-msg` hook (`.githooks/`, enabled once per clone with `git config core.hooksPath .githooks`) and
a CI job check every commit message against `.githooks/forbidden-patterns`: session links, home and temporary paths,
e-mail addresses. Both let through the `noreply` mailbox of any domain and GitHub's `…@users.noreply.github.com`; the CI
job also lets through the sign-off line of Dependabot. Both read the lines starting with `#` too. After an editor the
hook leaves out what git wrote there and removes again: the comments at the end of the message, which name files, and
the lines of the diff of `git commit -v`. With `commit.cleanup` set to `verbatim` or `whitespace` it reads those too. It
cannot see `--cleanup=verbatim` given on the command line, which keeps the comments, nor tell a diff pasted below a
scissors line from git's own; the CI job reads both. The CI log is public and outlives a commit that is taken back, so
the job names the commit and the kind of problem, not the text it found. The project's tool settings turn session links
off.

**Consequences.** GitHub keeps old commits reachable by hash until its support purges them.
