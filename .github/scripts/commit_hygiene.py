#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Fail if a commit message carries a session link, a local path or a personal e-mail.

The same rule as .githooks/commit-msg, for CI: `commit_hygiene.py [REV-RANGE]`
checks every commit reachable from the range (default: HEAD).
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATTERNS = ROOT / ".githooks" / "forbidden-patterns"
MAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# The mailbox `noreply` itself, or GitHub's addresses for users who hide theirs; not any address with the word in it.
NOREPLY = re.compile(r"noreply@[A-Za-z0-9.-]+|[^@]+@users\.noreply\.github\.com", re.IGNORECASE)
# Dependabot's own sign-off carries GitHub's public support address; nothing else is exempt.
BOT_TRAILER = re.compile(r"^Signed-off-by: dependabot\[bot\] <support@github\.com>[ \t]*$", re.MULTILINE)


def load_patterns(path=PATTERNS):
    lines = path.read_text().splitlines()
    return [re.compile(line, re.IGNORECASE | re.MULTILINE) for line in lines if line and not line.startswith("#")]


def problems(message, patterns):
    """What is wrong with one commit message, as short strings; empty if nothing."""
    found = [m.group(0) for p in patterns for m in [p.search(message)] if m]
    found += [mail for mail in MAIL.findall(BOT_TRAILER.sub("", message)) if not NOREPLY.fullmatch(mail)]
    return found


def kinds(message, patterns):
    """What `problems` found, without repeating it: the CI log is public and is not removed with the commit."""
    found = problems(message, patterns)
    mails = sum(1 for text in found if MAIL.fullmatch(text))
    return ([f"{mails} e-mail address(es)"] if mails else []) + (["a session link or a local path"] if len(found) > mails else [])


def main(argv):
    rev = argv[1] if len(argv) > 1 else "HEAD"
    # -z ends each commit with a NUL, the one byte a message cannot hold
    log = subprocess.run(["git", "log", "-z", "--format=%H%n%B", rev], check=True, capture_output=True, text=True,
                         errors="replace").stdout
    patterns = load_patterns()
    bad = 0
    for record in log.split("\0"):
        sha, _, message = record.partition("\n")
        if not sha:
            continue
        found = kinds(message, patterns)
        if found:
            bad += 1
            print(f"{sha[:12]}: {', '.join(found)}")
    if bad:
        print("to see the text: git log -1 --format=%B COMMIT", file=sys.stderr)
        print(f"{bad} commit message(s) carry a session link, a local path or a personal e-mail", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
