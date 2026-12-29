# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The message check of .github/scripts/commit_hygiene.py (no git repository needed)."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("commit_hygiene", ROOT / ".github/scripts/commit_hygiene.py")
hygiene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hygiene)

PATTERNS = hygiene.load_patterns()
TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"


def test_an_ordinary_message_passes():
    message = f"audio: refuse module loading\n\nThe body names ~/.local/share/appjail.\n\n{TRAILER}\n"
    assert hygiene.problems(message, PATTERNS) == []


@pytest.mark.parametrize("line", [
    "Claude-Session: https://claude.ai/code/session_0123456789abcdef",
    "see https://claude.ai/chat/abc",
    "id session_01ABCDEFGHJK",
    "ran /home/someone/developments/appjail/tests",
    "ran /Users/someone/x",
    "wrote /tmp/claude-1000/x",
    "kept it in the scratchpad",
    "reach me at someone@example.org",
])
def test_a_leak_is_found(line):
    assert hygiene.problems(f"subject\n\n{line}\n\n{TRAILER}\n", PATTERNS)


def test_the_trailer_pattern_is_anchored_to_a_line():
    assert hygiene.problems("subject\n\nClaude-Session: x\n", PATTERNS) == ["Claude-Session:"]


def test_dependabots_signoff_passes_but_the_address_elsewhere_does_not():
    signoff = "Signed-off-by: dependabot[bot] <support@github.com>"
    assert hygiene.problems(f"ci: bump x\n\n{signoff}\n", PATTERNS) == []
    assert hygiene.problems(f"ci: bump x\n\nwrite to support@github.com\n\n{signoff}\n", PATTERNS)
    assert hygiene.problems("ci: bump x\n\nSigned-off-by: someone <support@github.com>\n", PATTERNS)


def test_an_address_that_only_contains_noreply_is_found():
    for mail in ("noreply.someone@example.org", "someone@noreply.example.org", "someone@users.noreply.github.com.example.org"):
        assert hygiene.problems(f"subject\n\n{mail}\n", PATTERNS) == [mail]
    assert hygiene.problems("subject\n\n1+someone@users.noreply.github.com noreply@github.com\n", PATTERNS) == []


def test_a_control_byte_in_a_body_hides_nothing(monkeypatch, capsys):
    log = "a" * 40 + "\nsubject\n\nx\x01\nsomeone@example.org\n\0" + "b" * 40 + "\nfine\n"
    monkeypatch.setattr(hygiene.subprocess, "run", lambda *a, **k: hygiene.subprocess.CompletedProcess(a, 0, log, ""))
    assert hygiene.main(["x"]) == 1
    out = capsys.readouterr()
    assert out.out == "a" * 12 + ": 1 e-mail address(es)\n"  # the log is public: what kind, not the text
    assert "someone" not in out.err
