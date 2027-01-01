# CI and releases

All workflows are in `.github/workflows/`, run on GitHub's `ubuntu-latest` runners (Ubuntu 26.04 since November 2026),
pin every action to a full commit hash with the version as a comment, and keep `permissions: contents: read` unless a
job needs more. CI runs on Ubuntu only; Debian and Fedora are verified in their guests before a push
([testing](testing.md)).

| Workflow | When | What |
|---|---|---|
| `ci.yml` | pushes to `main` and pull requests | the full suite with `APPJAIL_INTEGRATION=1` (the `guest-setup` action, shared with `e2e.yml`, relaxes `kernel.apparmor_restrict_unprivileged_userns` where present, installs `tests/vm/packages.txt` minus the kernel, and prints the versions under test; tests needing missing hardware skip); `package`: the packaging test and the pinned build tooling; `hygiene`: every commit message checked by `.github/scripts/commit_hygiene.py` (the only e-mail addresses let through are `noreply@…`, GitHub's `…@users.noreply.github.com` and Dependabot's own `Signed-off-by` line) |
| `reuse.yml` | pushes to `main` and pull requests | REUSE compliance |
| `docs.yml` | pull requests and `main`: build; `v*` tags and by hand: deploy | this site, built strictly and published to GitHub Pages |
| `e2e.yml` | by hand and weekly | every opt-in suite, with `GITHUB_TOKEN` for the API limit |
| `ci-gate.yml` | called by the release workflows | succeeds only if `ci.yml` passed on that commit on `main` |
| `release.yml` | a `vX.Y.Z` tag, after the gate | builds once (`build-dist.yml`: the pinned tooling, `--no-isolation`, an sdist named after the tag, `twine check`), creates the GitHub release with the sdist and the notes; `contents: write` in that job only |
| `pypi.yml` | a `vX.Y.Z` tag, after the gate | builds the same way and publishes with PyPI trusted publishing (no stored token) |
| `check-platforms.yml` | monthly and by hand | `.github/scripts/check_platforms.py` compares the targeted Debian, Ubuntu LTS and Fedora (each from `tests/vm/guest.sh`; the runner label names no release) with endoflife.date and opens an issue for a newer release; it only reports, and a release that has an issue, open or closed, is not reported again |
| `bump-tools.yml` | weekly and by hand | `.github/scripts/bump_tools.py` opens a pull request for each new stable release of `cli/cli` and `mhx/dwarfs`, moving the pins in `tools.py` (size and hash measured on the runner and checked against GitHub's digest; the download is never run or unpacked). A release whose pull request was closed is not proposed again; a branch that a failed run left without a pull request is replaced, unless its last commit is not of this job. A tool that fails does not stop the other, and the run then fails |

## Making a release

1. Everything is merged to `main` and `ci.yml` is green there. Every change since the last release has had its
   [independent review](../decisions/project/code-review.md), and its stopping rule is met. For a minor release, the
   [mutation run](testing.md#the-mutation-run) and the recurring checks of [the open work](../decisions/deferred.md)
   are done.
2. Write the highlights in a file: a subject line (`appjail X.Y.Z`), an empty line, then Markdown that says what is new,
   what behaves differently and what users must do.
3. Tag the commit with that text and push the tag (a suffix in the version makes a pre-release). The version comes from
   the tag (`hatch-vcs`). `--cleanup=whitespace` keeps the Markdown headings, which git would drop as comments:

    ```sh
    git tag -a --cleanup=whitespace -F FILE vX.Y.Z
    git push origin vX.Y.Z
    ```

4. `release.yml`, `pypi.yml` and `docs.yml` run after the gate: the GitHub release, PyPI, and this site.

The build tools are pinned by version and hash in `.github/requirements-build.txt`, the documentation tools in
`.github/requirements-docs.txt`; both are installed with `--require-hashes --only-binary=:all:`. Release notes are made
by `.github/scripts/release_notes.py`: the text of the annotated tag first, then the commits since the previous tag,
grouped by the files they touch (Security, Interface, Logic, Documentation, Tests, Other). Merge commits and commits
that touch only working records (`.claude/`) are not listed, and commits that came through a pull request are left to
GitHub's generated notes, categorized by `.github/release.yml` ([why](../decisions/project/release-notes.md)). The
scripts are tested offline (`tests/test_release_notes.py`, `tests/test_bump_tools.py`, `tests/test_check_platforms.py`,
`tests/test_commit_hygiene.py`).

## Pull requests from automation

- **Dependabot** proposes new versions of the actions and of the pinned Python tooling (build, docs and the ruff of
  `.github/requirements-ruff.txt`) weekly. Review a pin like a new dependency.
- **bump-tools** pull requests move a pinned binary: check the release notes and run the opt-in tool and attestation
  tests in the guest before merging. A pull request opened with the workflow token does not start CI: close and reopen
  it. The workflow needs the repository setting that lets GitHub Actions create pull requests.

After a push, read the results with `gh run list` and `gh run view`. A red CI on `main` is a bug to fix.

Why these choices: [Decisions: project](../decisions/project/index.md).
