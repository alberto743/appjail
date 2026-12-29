# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The pin-rewriting part of .github/scripts/bump_tools.py (no network)."""

import hashlib
import importlib.util
import io
import re
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bump_tools", ROOT / ".github/scripts/bump_tools.py")
bump = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bump)

TEXT = (ROOT / "src/appjail/tools.py").read_text()
SHA = "ab" * 32


def test_pinned_versions_are_found():
    for name in bump.SPECS:
        assert re.fullmatch(r"\d+\.\d+\.\d+", bump.pinned_version(TEXT, name))


def test_dwarfs_rewrite_changes_only_its_pin():
    old = bump.pinned_version(TEXT, "dwarfs")
    out = bump.rewrite(TEXT, "dwarfs", "9.9.9", 1234, SHA)
    assert bump.pinned_version(out, "dwarfs") == "9.9.9"
    assert "mhx/dwarfs v9.9.9" in out and old not in out.split('"gh"')[0]
    assert f'1234, "{SHA}"' in out
    assert bump.pinned_version(out, "gh") == bump.pinned_version(TEXT, "gh")
    assert out.split('"gh": Tool(')[1] == TEXT.split('"gh": Tool(')[1]  # gh entry untouched
    compile(out, "tools.py", "exec")


def test_gh_rewrite_moves_tarball_and_executable_pins():
    out = bump.rewrite(TEXT, "gh", "9.9.9", 1234, SHA, 5678, "cd" * 32)
    assert bump.pinned_version(out, "gh") == "9.9.9"
    assert "gh_9.9.9_linux_amd64/bin/gh" in out and "GitHub CLI v9.9.9" in out
    assert f'1234, "{SHA}"' in out and "exe_size=5678" in out and f'exe_sha256="{"cd" * 32}"' in out
    assert bump.pinned_version(out, "dwarfs") == bump.pinned_version(TEXT, "dwarfs")
    compile(out, "tools.py", "exec")


def test_rewrite_to_the_same_values_is_a_no_op():
    out = bump.rewrite(TEXT, "dwarfs", bump.pinned_version(TEXT, "dwarfs"), 1, SHA)
    assert bump.pinned_version(out, "dwarfs") == bump.pinned_version(TEXT, "dwarfs")


def test_version_order_is_numeric():
    assert bump.version_key("0.15.10") > bump.version_key("0.15.9")
    assert bump.version_key("2.102.0") > bump.version_key("2.99.9")


def test_measure_hashes_the_member_without_extracting(tmp_path):
    payload = b"#!fake executable\n" * 10
    arc = tmp_path / "a.tar.gz"
    with tarfile.open(arc, "w:gz") as tar:
        info = tarfile.TarInfo("gh_1.0.0_linux_amd64/bin/gh")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    size, sha, exe_size, exe_sha = bump.measure(arc, "gh_1.0.0_linux_amd64/bin/gh")
    assert size == arc.stat().st_size and sha == hashlib.sha256(arc.read_bytes()).hexdigest()
    assert exe_size == len(payload) and exe_sha == hashlib.sha256(payload).hexdigest()
    assert [p.name for p in tmp_path.iterdir()] == ["a.tar.gz"]


def test_measure_refuses_a_non_regular_member(tmp_path):
    arc = tmp_path / "a.tar.gz"
    with tarfile.open(arc, "w:gz") as tar:
        info = tarfile.TarInfo("m")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)
    with pytest.raises(SystemExit):
        bump.measure(arc, "m")


BOT = "bot@users.noreply.github.com"


def _fake_run(monkeypatch, pr_status, delete_status=0, prs="[]", branch="", tip=BOT):
    """branch: the commit of the branch on origin, if there is one; tip: who made it."""
    calls = []

    def run(*cmd, capture=False, check=True):
        calls.append(cmd)
        if cmd[:2] == ("git", "push") and cmd[-1].startswith(":"):
            return bump.subprocess.CompletedProcess(cmd, delete_status, "", "")
        out = {("gh", "pr", "list"): prs, ("git", "rev-parse", "HEAD"): "0123abc\n", ("git", "config", "user.email"): BOT + "\n",
               ("git", "ls-remote", "--heads"): f"{branch}\trefs/heads/x\n" if branch else "",
               ("git", "log", "-1"): f"{tip}\n{tip}\n"}.get(cmd[:3], "")
        return bump.subprocess.CompletedProcess(cmd, pr_status if cmd[:3] == ("gh", "pr", "create") else 0, out, "")
    monkeypatch.setattr(bump, "run", run)
    return calls


def test_a_refused_pull_request_deletes_the_pushed_branch(monkeypatch):
    """Otherwise the next run finds the branch and skips the release for good (seen when Actions could not open PRs)."""
    calls = _fake_run(monkeypatch, pr_status=1)
    with pytest.raises(SystemExit, match="branch was deleted.*Workflow permissions"):
        bump.open_pr("bump-gh-9.9.9", "tools: bump gh to 9.9.9", "body")
    # only as it was pushed: a commit somebody added meanwhile keeps the branch
    assert calls[-1] == ("git", "push", "--force-with-lease=refs/heads/bump-gh-9.9.9:0123abc", "origin", ":refs/heads/bump-gh-9.9.9")


def test_an_opened_pull_request_keeps_the_branch(monkeypatch):
    calls = _fake_run(monkeypatch, pr_status=0)
    bump.open_pr("bump-gh-9.9.9", "tools: bump gh to 9.9.9", "body")
    assert [c[:3] for c in calls] == [("gh", "pr", "create")]


def test_a_branch_that_could_not_be_deleted_is_told(monkeypatch):
    _fake_run(monkeypatch, pr_status=1, delete_status=1)
    with pytest.raises(SystemExit, match="could not be deleted"):
        bump.open_pr("bump-gh-9.9.9", "tools: bump gh to 9.9.9", "body")


def _release(monkeypatch, digest=None):
    asset = {"name": "gh_99.0.0_linux_amd64.tar.gz", "size": 1, "digest": digest,
             "browser_download_url": "https://github.com/cli/cli/releases/download/v99.0.0/gh_99.0.0_linux_amd64.tar.gz"}
    monkeypatch.setattr(bump, "latest_release", lambda _repo: ("99.0.0", {"assets": [asset], "html_url": "u"}))
    monkeypatch.setattr(bump, "TOOLS_PY", ROOT / "src/appjail/tools.py")


def test_a_release_with_a_pull_request_open_or_closed_is_left_alone(monkeypatch, capsys):
    _release(monkeypatch)
    calls = _fake_run(monkeypatch, pr_status=0, prs='[{"number": 7}]')
    bump.bump("gh")
    assert "already proposed" in capsys.readouterr().out and len(calls) == 1


def _bump_to_the_push(monkeypatch, tmp_path, **run):
    """bump() of a release that downloads and verifies; the commands it ran."""
    _release(monkeypatch, digest="sha256:" + SHA)
    pins = tmp_path / "tools.py"
    pins.write_text(TEXT)
    monkeypatch.setattr(bump, "TOOLS_PY", pins)
    monkeypatch.setattr(bump, "download", lambda *_a: None)
    monkeypatch.setattr(bump, "measure", lambda *_a: (1, SHA, 1, SHA))
    calls = _fake_run(monkeypatch, pr_status=0, **run)
    bump.bump("gh")
    return calls


def test_a_branch_without_a_pull_request_is_made_again(monkeypatch, tmp_path):
    """Left by a run that failed between the push and the pull request: it was skipped for good. It is replaced in one push,
    as it was seen: never deleted before the new one is ready."""
    calls = _bump_to_the_push(monkeypatch, tmp_path, branch="abc123")
    pushes = [c for c in calls if c[:2] == ("git", "push")]
    assert pushes == [("git", "push", "--force-with-lease=refs/heads/bump-gh-99.0.0:abc123", "origin", "bump-gh-99.0.0")]


def test_a_new_branch_is_pushed_only_where_there_is_none(monkeypatch, tmp_path):
    calls = _bump_to_the_push(monkeypatch, tmp_path)
    assert ("git", "push", "--force-with-lease=refs/heads/bump-gh-99.0.0:", "origin", "bump-gh-99.0.0") in calls


def test_a_branch_somebody_else_worked_on_is_left_alone(monkeypatch):
    _release(monkeypatch)
    calls = _fake_run(monkeypatch, pr_status=0, branch="abc123", tip="someone@users.noreply.github.com")
    with pytest.raises(SystemExit, match="not this job's"):
        bump.bump("gh")
    assert not any(c[:2] == ("git", "push") for c in calls)


def test_the_other_tool_is_tried_after_a_failure(monkeypatch, capsys):
    tried = []

    def fail(name):
        tried.append(name)
        if name == next(iter(bump.SPECS)):
            raise SystemExit("no digest")
    _fake_run(monkeypatch, pr_status=0)
    monkeypatch.setattr(bump, "bump", fail)
    monkeypatch.setattr(bump.os, "chdir", lambda _p: None)
    assert bump.main() == 1 and tried == list(bump.SPECS)
    assert "no digest" in capsys.readouterr().err
