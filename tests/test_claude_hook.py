# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The Claude Code hook that keeps execution on the host to an allowlist (.claude/hooks/host_exec_guard.py).

Three outcomes: allowed (nothing printed), ask (a prompt to the developer) and denied. Most commands here are real
ones from past sessions, with the paths made generic."""

import importlib.util
import io
import json
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("host_exec_guard", ROOT / ".claude" / "hooks" / "host_exec_guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

PROJECT = "/work/appjail"
CLEAN = {"tests/vm/test.sh", "tests/vm/ssh.sh", "tests/vm/sync.sh", "tests/vm/start.sh", "tests/vm/down.sh",
         "tests/container/run.sh"}
SP = "/tmp/claude-UID/s/1/scratchpad"


def verdict(command):
    """None (allowed), or ("ask" | "deny", reason)."""
    return guard.check(command, PROJECT, lambda path: path in CLEAN)


ALLOWED = [
    "# it's a note about <<EOF\ncat <<'EOF'\nbody\nEOF\nls",
    "cat <<EOF # note\nbody\nEOF",
    "echo ''# x; ls",  # the quotes began a word: `#` goes on with it
    "git status",
    "git log --oneline -5 -- src/appjail/gui/app.py",
    "git log --oneline \\\n  -5 -- src",  # a backslash-newline continues the command
    "echo \"$(echo 'a\\\nb')\"",  # in single quotes inside a substitution a backslash-newline is text
    "cat <<EOF\n<(rm -rf ~) >(rm -rf ~)\nEOF",  # a heredoc body has no process substitution: this is text
    "echo $(true)#x \\\nrm -rf /outside",  # after a substitution a `#` goes on with the word: rm is echoed
    "ls # it's a note",  # a quote in a comment is text
    "O=--oneline; git log \"$O\" -1",  # an expansion the hook reads, to an option it allows
    "git -C /work/appjail diff --stat",
    "git config core.hooksPath",
    "git config --get user.name",
    "git add src/x.py && git commit -q -F - <<'EOF'\ngui: a message with $(rm -rf ~) and `id` in it\n\nbody\nEOF\ngit log -1",
    "tests/vm/test.sh -q",
    "./tests/vm/ssh.sh 'cd ~/appjail && python3 -m pytest -q'",
    "GUEST=ubuntu tests/vm/test.sh",
    "PARALLEL=0 tests/vm/test.sh",
    "$CLAUDE_PROJECT_DIR/tests/container/run.sh check",
    "/work/appjail/tests/vm/start.sh",
    f"tests/vm/ssh.sh 'cat > ~/appjail/tests/t.py' < {SP}/t.py",
    "tests/vm/test.sh 2>&1 | tail -6",
    "ls $(git rev-parse --show-toplevel)",
    "grep -rn 'geometry' src/ | head -50; sed -n 1,40p tests/vm/sync.sh",
    "sed -n 's/a/b/gp' file",
    "cat .gitignore | head -30",
    "find docs -name '*.md' -newer x",
    "gh run list --limit 5",
    "gh run view 123 --log-failed",
    "gh api repos/o/r/actions/runs",
    "gh pr close 15",
    "gh pr reopen 15",
    "tests/vm/ssh.sh true >/dev/null 2>&1 && echo UP || echo DOWN",
    "for f in a b; do tests/vm/ssh.sh true; done",
    "if test -f x; then cat x; fi",
    "{ ls; echo; }",
    "ls # a note",
    f"echo hi > {SP}/out.txt",
    # waiting, grouping, wrappers: what the guest workflows are made of
    "for i in $(seq 1 40); do tests/vm/ssh.sh true 2>/dev/null && break; sleep 3; done; tests/vm/ssh.sh 'sudo true' | tail -2",
    "until gh run view 46270354736 --json status --jq .status | grep -q completed; do sleep 30; done",
    "until GUEST=ubuntu tests/vm/ssh.sh true 2>/dev/null; do sleep 5; done; GUEST=ubuntu tests/vm/test.sh -q | tail -15",
    "(tests/vm/ssh.sh true 2>/dev/null && echo up) || (tests/vm/start.sh && echo started)",
    f"(GUEST=fedora tests/vm/start.sh; GUEST=fedora tests/vm/test.sh -q -p no:cacheprovider) > {SP}/fedora.log 2>&1; tail -3 {SP}/fedora.log",
    ("while true; do s=$(gh run view 1 --json status --jq .status 2>&1 || true); "
     "case \"$s\" in completed*) echo \"CI: $s\"; break;; esac; sleep 30; done"),
    "case $x in a|b) ls;; (c) cat x;; *) echo none;; esac",
    "case $x in\n  a) ls ;;\nesac",
    "for g in ubuntu fedora; do echo \"== $g\"; GUEST=$g timeout 30 tests/vm/ssh.sh 'fc-list' 2>&1 | head -3; done",
    "timeout -k 5 60 tests/vm/test.sh",
    "time tests/vm/test.sh",
    "export GUEST=debian-compositors && tests/vm/ssh.sh true && tests/vm/sync.sh",
    "unset GUEST",
    "GITHUB_TOKEN= GH_TOKEN= gh run view 46206421377 --log 2>&1 | grep -E 'FAILED' | head -n 20",
    "tests/vm/down.sh; GUEST=ubuntu tests/vm/down.sh; pgrep -a qemu-system || echo 'no qemu running'",
    "[[ -f x && -d y ]] && echo both",
    "echo $((1 + 2))",
    "cd /work/appjail && git status && cd docs && ls",
    "awk 'length > 120 {print FILENAME\": \"FNR}' docs/a.md docs/b.md",
    "grep -oE 'def [a-z_]+' f | awk '{print $2}' | sort -u",
    "sed -n '3740,3800p' | awk -F: -v n=2 '$1 == \"a\" || $2 > n {print $1}'",
    # the scratchpad is the agent's own
    f"mkdir -p {SP}/shots && tests/vm/ssh.sh 'tar -C /tmp/shots -cf - a.png' > {SP}/a.tar",
    f"SP={SP}; mkdir -p $SP/shots && cp $SP/a.png $SP/shots/b.png && rm $SP/a.png",
    f"S={SP} && rm -rf \"$S/shots\"",
    f"cp -r {SP}/a {SP}/b; mv {SP}/b {SP}/c; touch {SP}/d; rm -rf {SP}/c",
    f"tests/vm/ssh.sh 'cat x' | tee {SP}/x.txt",
    f"cd {SP} && mkdir out && cp a.png out/ && rm -r out",
    f"tar cf {SP}/x.tar -C {SP} a b && tar tf {SP}/x.tar",
    f"(cd {SP} && rm -f a); ls",
    f"cd {SP} && cp a b && rm a",
    f"cd /work/appjail && S={SP} && tests/vm/ssh.sh 'cat x' > $S/a.png; ls -l $S/a.png",
    f"git commit -q -am msg && SP={SP} && tests/vm/ssh.sh true && rm -rf $SP/shots && mkdir $SP/shots",
    "tests/vm/ssh.sh 'cd ~/appjail && python3 - <<\"EOF\"\nprint(1)\nEOF' | tail -3",
    "gh auth status 2>&1 | head",
    "case x in (x) echo matched;; esac",
    "case x in\n (a|b) ls;;\n *) echo none;;\nesac",
    "sed -n -e 1,3p file | head",
    "sed -n -- 1,3p file",
    f"S={SP}; echo x > \"$S/a\"; echo '$S' > /dev/null; echo \\$S >/dev/null",
    f"cd {SP} && (true; true) && rm a",  # the chain goes on past a group
    "sed --line-length=10 -n 1p file",
    "sed --quiet --expression=1p file",
    f"cp {SP}/a {SP}/dir/",
    f"cp -t {SP}/dir {SP}/a {SP}/b",
    f"rm -r {SP}/x/y",
    f"rm -rf {SP}/s1/scratchpad/x; rm -r /tmp/claude-UID/s/1/scratchpad",
    # what the review of the guard showed it refused or asked about wrongly
    "grep -F '()' README.md",  # quoted parentheses are an argument, not a group
    "grep -n 'a|b' x; echo \\( \\)",
    "cd tests/vm &&\n./ssh.sh true",  # a line ending in && goes on
    f"cd {SP} && (touch marker)",  # the group starts where the cd left it
    "cd tests && printf '%s\\n' \"$(vm/test.sh)\"",  # the substitution runs after the cd
    "date -Iseconds",
    "sort -t, -k2 file",
    "uniq -c file",
    "uniq -f 2 file",
    f"uniq in.txt {SP}/out.txt",
    "tree -L 2 docs",
    "rg --pretty x",
    "gh api -i repos/o/r -q .name",
    "git log --oneline --output-indicator-new=+ -1",
    "git format-patch --stdout -1",
    f"S={SP}; find \"$S\" -name '*.png'",
]

# A write in the repository passes, as with the Edit tool: git shows it and brings the file back.
ALLOWED += [
    "echo x > src/appjail/cli.py",
    "cat x > measure.py",
    "echo x | tee out",
    f"cp {SP}/add-light.png docs/assets/screenshots/add-light.png",
    f"S={SP}; cp $S/add-light.png docs/assets/screenshots/add-light.png",
    "cp --target-directory=docs/assets x.png",
    "mkdir docs/new",
    "touch docs/x",
    "tar --create -f x.tar a",
    "cp x docs/",
    "S=; cp \"$S\" docs/",
    "cd tests/vm && S=../../.git/config && cp \"$S\" ./",  # writes tests/vm/config
    "sed -i -e s/a/b/ docs/a.md",
    f"S={SP}; mkdir -p '$S'",  # a single-quoted $S is a directory of that name, here
    f"S={SP}; mkdir -p \\$S",
    "sed -i --expression=s/a/b/ docs/a.md",
    "sed -es/a/b/ -i docs/a.md",
    "sed -i.bak s/a/b/ docs/a.md",
    "sed -i s/a/b/ file",
    "sed -i -e s/a/b/ docs/a.md docs/b.md",
    "sed -i.bak 's/a/b/' src/x.py && tests/vm/test.sh -q",
    "n=0; echo $((n+1))",
    "echo $(( seen + 1 ))",
    "uniq in.txt out.txt",  # the second operand is written
    f"cd {PROJECT}; sed -i s/a/b/ docs/a.md; tests/vm/sync.sh",  # a cd to a directory that is there does not fail
    f"cd {PROJECT}; tests/vm/test.sh",
    "awk '/a|b/ {print \"x > y | z\"; getline; next} $1 > 2 && ($2 ~ /c|d/)' f",
    "cat > p.awk <<'E'\n/a|b/ { print \"system | x > y\"; next }\n{ print }\nE\nawk -f p.awk f > docs/a.md",
    f"cd {PROJECT}\nfor f in docs/a.md docs/b.md; do cat x > {SP}/o; done; tests/vm/ssh.sh true",
    "while IFS= read -r l; do echo \"$l\"; done < file",
    "sed --sandbox -i '403{N;s/w /e/;d}' src/x.py",  # sed itself refuses e, r and w there
    f"sed --sandbox -i -f {SP}/a.sed src/x.py",
    "git push origin main", "git push -q https://github.com/o/r.git main:refs/heads/review", "git push -qu origin work",
    "git commit -m '-n is an option' -q", "git commit -qam note", "git clean -nd", "git clean --dry-run",
    "git switch -q -c work", "git checkout -q -b work main", "git checkout main", "git branch -vv", "git stash pop -q",
    "git reset -q", "git reset --soft HEAD~1", "git restore --staged docs/x.md", "git rm docs/x.md", "git mv docs/a docs/b",
    "git apply --check vm/x.patch", "git apply --cached x.patch", "git remote -v", "git worktree list", "git tag --contains HEAD",
    "git restore --staged .", "git restore -S tests/", "git restore -q --staged -- .",
]

ASKED = [
    # what git cannot bring back, or what others see
    "git push --force origin main", "git push -f", "git push -qf origin x", "git push --force-with-l origin x", "git push origin +main",
    "git push origin :old", "git push --delete origin old", "git push --tags", "git push origin v1.2.3",
    "git push origin main:refs/tags/v1.2.3", "git push --mirror",
    "git clean -fdx", "git clean -fd docs", "git reset --hard HEAD~3", "git stash drop -q", "git stash clear", "git branch -D x",
    "git branch -f work main", "git reflog expire --expire=now --all", "git gc --prune=now", "git update-ref -d refs/heads/x",
    "git worktree remove --force x", "git remote set-url origin x", "git apply x.patch", "git restore docs/x.md",
    "git checkout -- docs/x.md", "git switch --discard-changes main", "git -C . push -f",
    "cp x vm/debian/run/disk.qcow2", "echo x > vm/note", "sed -i s/a/b/ vm/x", "cp x v*/debian/run/disk.qcow2",
    "git rm -f README.md", "git rm -qrf docs", "git mv -f docs/a docs/b",
    "cd docs extra; echo x > ../outside",  # bash stays where it was
    "awk '{ print /\"/; system(\"date\") }' f",
    # what is expanded at a moment the hook does not track: the variable may hold another value by then
    f'T=.claude/settings.json; cat < "$(rm "$T"; printf /dev/null)"; T={SP}/n.txt',
    f'T=.claude/settings.json; case "$(rm "$T")" in a) ls ;; esac; T={SP}/n.txt',
    f'T=.claude/settings.json; cat <<< "$(rm "$T")"; T={SP}/n.txt',
    f'T={SP}/n.txt; ls "$(T=.claude/settings.json; cat <<EOF\n$(rm "$T")\nEOF\n)"',
    "git log \"$UNKNOWN\" -1",  # it may expand to an option
    "E=; uniq in $E out",  # bash drops the empty word: out may be the second operand
    "tar tf \"$UNKNOWN\"",  # it may name an archive on another host
    "tests/vm/new.sh",  # not tracked, or changed since HEAD
    "GUEST=ubuntu tests/vm/new.sh",
    "timeout 5 tests/vm/new.sh",
    "tests/vm/ssh.sh 'cd ~/appjail/src/appjail/gui && tar cf - drawn.zip' | tar xf - -C src/appjail/gui",
    f"tar xf {SP}/x.tar -C {SP}",
    "echo a#b; rm -rf x",
    "{ ls; rm x; }",
    "mv a.md b.md",
    "awk '{print > \"x\"}' f",
    "awk 'BEGIN{system(\"id\")}'",
    "awk '{print | \"sh\"}' f",
    "awk -f prog f",  # not there
    "cat > p.awk <<'E'\n{ system(\"id\") }\nE\nawk -f p.awk f",
    "cat > p.awk <<'E'\n{ print $1 > \"x\" }\nE\nawk -fp.awk f",
    "awk '\"id\" | getline x' f",
    "rm -rf $X/x",  # a variable the hook cannot read
    f"rm {SP}/{{a,b}}",
    f"cp x {SP}/a --reflink=always",
    f"tests/vm/ssh.sh true; (cd {SP}; true) | cat; rm a",  # relative to the repository: asks
    f"cd {SP} || true; rm a",  # the cd may have failed
    f"true && cd {SP}; rm a",  # and may not have run
    f"if true; then cd {SP}; fi; rm a",
    f"for d in a; do cd {SP}; done; rm a",
    f"false && S={SP}; rm $S/a",
    f"S={SP}; while true; do rm $S/a; S=/etc; done",
    "cd; rm a",
    # what a `cd` that may have failed leaves behind: the next command runs where the hook cannot tell
    f"cd {SP} && true; echo x > a.txt",
    f"cd {SP} && true; tests/vm/test.sh",
    f"REPLY={SP}; read; rm $REPLY/a",
    "tar --create a",
    "rm -r docs",
    f"cd {SP} && (true; true); printf '' > .claude/hooks/host_exec_guard.py",  # the group does not end the doubt
    f"cd {SP} && cd .&& printf ok; printf '' > .claude/hooks/host_exec_guard.py",  # the first cd may have failed
    f"S='{SP}/f .git/config'; echo x | tee $S",  # an unquoted variable splits into two files
    # outward-facing or in-place: a person decides
    "gh pr create --fill",
    "gh pr merge 15",
    "gh pr close 15 --delete-branch",
    "gh pr close 15 --comment x",
    "gh pr close feature-branch",
    "gh pr close",
    "gh api -X DELETE repos/o/r",
    "gh api repos/o/r/issues -f title=x",
    f"true && S={SP}; rm $S/a",  # the assignment may have been skipped
    f"cd /work/appjail && S={SP}; rm $S/a",
    f"S={SP}; true && S=/etc; rm $S/a",
    f"cd {SP}; rm a",  # the cd may have failed: the rm would then run in the repository
    f"cd {SP} && true || true; rm a",
    f"(cd {SP}; rm a)",
    f"cd {SP} && true; rm a",
    "rm -rf /tmp/claude-UID/s",  # the scratchpads of the other sessions
    "mv /tmp/claude-UID/s/1/scratchpad/a /tmp/claude-UID/s",
    # arguments the hook cannot read before bash expands them, for a tool with options that write or run
    "find . -${PWD:+delete}",
    "find . -name *.md",  # a bare pattern can match a file named like an option
    "sort *",
    "awk \"$P\" f",
    "awk \"$(cat prog)\" f",
    f"rm {SP}/*",  # a pattern may match a link that leads out of the scratchpad
    "gh api -XDELETE repos/o/r",
    "gh api -fkey=value repos/o/r",
    "gh api -iXPOST repos/o/r",
    "gh api -XPOST repos/o/r",
    "git format-patch -1",
    "git bundle create x.bundle HEAD",
]

DENIED = [
    # git as a way around the protected files and the commit check
    "git rm -r .claude", "git mv .githooks x", "git checkout HEAD~1 -- .claude", "git restore -s HEAD~1 .githooks/commit-msg",
    "git checkout -- .", "git restore .", "git restore --staged --worktree .", "git commit --no-verify -m x", "git commit -nm x",
    "git commit --no-ver -m x", "git restore --staged --wor .claude/settings.json", "git restore -SW .claude/settings.json",
    "rm -r *",
    "sed -f a.sed docs/a.md", "IFS=x git status", "sed --sandbox -i s/a/b/ .claude/settings.json",
    # each directory an extraction writes to, however it is given
    f"tar xf x.tar -C .claude settings.json -C {SP} other",
    f"tar xf x.tar --directory=.claude settings.json --directory={SP} other",
    f"tar xf x.tar -C {SP} a -C ../../.. b",
    "tar xf x.tar -C.claude",
    "tar xfC x.tar .claude",
    "tar -xfC x.tar .claude",
    "tar xf x.tar --one-top-level=.claude",
    # a deny wins over the ask for a word the hook cannot read
    'find "$UNKNOWN" -delete',
    "find \"$UNKNOWN\" -exec python3 -V ';'",
    'sort "$UNKNOWN" -o /etc/x',
    # `#` goes on with a word that an escape or a joined line began: what follows runs
    "echo foo\\ #; python3 -V",
    "echo foo\\\n#; python3 -V",
    "echo \\;#; python3 -V",
    # a heredoc that a comment only mentions: the lines after it run
    "# <<EOF\npython3 -V\nEOF",
    "ls # <<EOF\npython3 -V\nEOF",
    "# it's\necho ' <<EOF '\npython3 -V\nEOF",
    "ls # it's\necho ' <<EOF '\npython3 -V\nEOF",
    "python3 -c 1",
    "python3 tests/policy_tables.py --write",
    "bash -c ls",
    "sh tests/vm/test.sh",
    "/usr/bin/id",
    "./other.sh",
    "make",
    "ls $(id)",
    "ls `whoami`",
    "diff <(id) x",
    "echo a#b; python3 x",
    "{ ls; python3 x; }",
    "git -c core.pager='sh -c id' log",
    "git config alias.x '!id'",
    "git config --unset core.hooksPath",
    "git rebase -x 'make' main",
    "git submodule foreach id",
    "git fetch --upload-pack=id origin",
    "gh auth status --show-token",
    "gh auth status --show-token=true",
    "gh auth status -at",
    "gh auth token",
    # a recursive operation or a pattern reaches protected paths
    "sed -- 'e id' README.md",
    "sed --line-length 10 -- 'e id' README.md",
    "sed --line-l 10 -- 'e id' README.md",
    "sed --bogus p file",
    "sed --s p file",  # ambiguous: --separate, --silent, --sandbox
    "sed -i .claude/settings.json -e s/old/new/",
    "S=/test.sh; cp \"$S\" tests/vm/",
    "'$CLAUDE_PROJECT_DIR/tests/vm/test.sh'",
    "\\$CLAUDE_PROJECT_DIR/tests/vm/test.sh",
    "sed -n -- 'w out' README.md",
    "case x in x) printf ok;; esac > .claude/hooks/host_exec_guard.py",
    "{ ls; } > .git/config",
    f"S={SP}; echo x > '$S/../.git/config'",  # the single-quoted $S is text: this is .git/config
    "tee .g[i]t/config",
    "rm .cl*/hooks/host_exec_guard.py",
    "tee tests/vm/[s]sh.sh",
    "rm -r t*",
    f"cp {SP}/test.sh tests/vm/",
    f"cp {SP}/test.sh tests/vm",  # a directory, which the hook does not look at
    f"cp -t tests/vm {SP}/test.sh",
    f"cp {SP}/run.sh {SP}/b tests/container",
    "rm -r tests",
    "rm -rf .",
    "rm -r tests/vm",
    "rm tests/vm/*",
    "rm -rf tests/*",
    "mv tests old-tests",
    "cp x tests/vm/*",
    "tar --create --file=/etc/x a",
    "tar -c --append -f .claude/x a",
    "sed -i --expression=s/a/b/ .claude/settings.json",
    "sed -es/a/b/ -i .git/config",
    "sed -i.sh s/a/b/ tests/vm/x",  # the backup would be a repository script
    "sed -i.b/x s/a/b/ f",
    "gh alias set x '!id'",
    "gh extension exec x",
    "find . -exec id \\;",
    "find . -delete",
    "sed -i s/a/b/ .claude/settings.json",
    "sed -i s/a/b/ /etc/hosts",
    "sed -i -f prog file",
    "sed -i 's/a/id/e' file",
    "sed 's/a/id/e' file",
    "sed -n '1w out' file",
    "sed -n '-ew out' file",  # the script attached to its option
    "sed -n --expr='w out' file",  # and to an abbreviated one
    "ls\nsed -n 'w out' file",  # on the second line
    "rg --pre id x",
    "sort -o out file",
    "cat x >> tests/vm/test.sh",
    "cat x > .claude/hooks/host_exec_guard.py",
    "echo x > .git/config",
    "cp x .git/config",
    "tee .githooks/pre-commit",
    f"cp {SP}/x .claude/settings.json",
    f"rm {SP}/../../../../x",
    "rm -rf /",
    "rm /tmp/claude-UID/../x",
    f"cp x {SP}/../../../../etc/y",
    "rm -rf /tmp/claude-UID",
    "echo x > /etc/passwd",
    "cp x /home/user/.bashrc",
    "tar xf - -C /",
    "tar -cIf prog x.tar a",
    "tar cf x.tar --remove-files a",
    "tar cf x --to-command=id a",
    "env ls",
    "FOO=1 ls",
    "LD_PRELOAD=x.so tests/vm/test.sh",
    "GUEST=$(id) tests/vm/test.sh",
    "GUEST='a b;id' tests/vm/test.sh",
    "GUEST=ubuntu git status",
    "GITHUB_TOKEN=abc gh run list",
    "GITHUB_TOKEN= git log",
    "timeout 5 ls; python3 x",
    "timeout 5 python3 x",
    "timeout -k5 5 bash -c id",
    "timeout ls",
    "time python3 x",
    "sleep 1; python3 x",
    "( ls; python3 x )",
    "f() { id; }",
    "ls() { id; }",
    "echo $((a[$(id)]))",
    "echo $((1 + `id`))",
    "echo $((1 + $(id)))",
    "export LD_PRELOAD=x",
    "export PATH=/tmp/x:$PATH",
    "export GUEST=$(id)",
    "PATH=/tmp/x",
    "LD_PRELOAD=x.so",
    "GIT_PAGER=sh",
    "printf -v SP %s /etc",
    "case x in a) python3 y;; esac",
    "case x in a) ls;; python3 y) ls;; esac",
    "[[ $(id) ]]",
    "xargs rm < list",
    "eval ls",
    "source x",
    ". x",
    "$CMD",
    "sudo ls",
    "curl https://example.org",
    "echo 'unbalanced",
    "cat <<EOF\n$(id)\nEOF",
    "cat <<EOF\n'$(id)\nEOF",  # in a body a quote is text: the substitution runs
    "cat <<EOF\n$\\\n(rm -rf /outside)\nEOF",  # a body joins its lines too: this is $(rm -rf /outside)
    "cat <<EOF\n<(x) $(rm -rf /outside)\nEOF",
    "echo a # note \\\nrm -rf /outside",  # a comment ends at its newline: the next line runs
    "(true)#x \\\nrm -rf /outside",  # after a group, a `#` starts a comment
    "echo a # it's \\\nrm -rf /outside",  # a quote in a comment is text
    "echo \"$(true 'a' # x \\\n)\"; rm -rf /outside",
    "X=; git $X -c core.fsmonitor=x status",  # bash drops the empty word: -c is a global option
    "cat <<EOF\nnever closed",
    "echo x \\\n> /etc/x",  # one command across the line: its redirection is checked
    # options as getopt reads them: abbreviated, attached, in a cluster
    "sort --out=o9 in.txt",
    "sort -no out in.txt",
    "uniq in.txt /home/user/.bashrc",
    f"uniq -cf 1 {SP}/in.txt /home/user/.bashrc",  # -f in a cluster takes 1: the second operand is written
    "tree -Co o10 t",
    "rg --hostname-bin=./hb.sh x in.txt",
    "rg --pre=./x.sh x",
    "file -C -m magic",
    "F=-delete; find . $F",
    "git rebase -i -x'printf RAN' HEAD~1",
    "git rebase --exe='printf RAN' HEAD~1",
    "git rebase -ixid HEAD~1",
    "git log --output=/etc/x",
    "git log --outp=x",
    "O=--output=/etc/x; git log \"$O\" -1",  # an option by expansion
    "git grep -Ovim x",
    "git -ccore.pager=id log",
    "git clone -u id url",
    "git send-email x.patch",
    "git fetch --upload-p=id origin",
    "tar cf x.tar --to-com=id a",
    "tar xf x.tar --directory=/etc",
    "tar xf x.tar --dir /etc",
    "tar tf host:x.tar",
    "A=host:x.tar; tar tf \"$A\"",
    f"cp -a {SP}/vm tests/",  # a recursive copy merges into tests/vm
    f"cp -r {SP}/x tests",
    "cd tests && \"$(vm/other.sh)\"",  # an untracked script named by a substitution's output: a command by expansion
]


@pytest.fixture(autouse=True)
def _uid(monkeypatch):
    monkeypatch.setattr(guard.os, "getuid", lambda: "UID")
    monkeypatch.setattr(guard.os.path, "isdir", lambda path: path == PROJECT)  # the made-up project is there


@pytest.mark.parametrize("command", ALLOWED)
def test_allowed(command):
    assert verdict(command) is None, command


@pytest.mark.parametrize("command", ASKED)
def test_asked(command):
    result = verdict(command)
    assert result and result[0] == "ask", (command, result)


@pytest.mark.parametrize("command", DENIED)
def test_denied(command):
    result = verdict(command)
    assert result and result[0] == "deny", (command, result)


def test_a_script_ask_names_what_to_compare():
    decision, reason = verdict("tests/vm/new.sh")
    assert decision == "ask" and "git diff HEAD -- tests/vm/new.sh" in reason and "sha256" in reason


def test_a_deny_wins_over_an_ask():
    assert verdict("cp x docs/y; python3 x")[0] == "deny"
    assert verdict("python3 x; cp x docs/y")[0] == "deny"


def test_a_substitution_does_not_change_the_directory_of_the_command_around_it():
    # the cd is in a substitution: the later rm still runs in the repository
    assert verdict(f"x=$(cd {SP} && true); rm a")[0] == "ask"


def test_the_repository_scripts_are_read_with_two_git_calls(monkeypatch):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd[3])
        out = b"tests/vm/a.sh\0tests/vm/b.sh\0" if cmd[3] == "ls-files" else b"tests/vm/b.sh\0"
        return type("R", (), {"returncode": 0, "stdout": out})()

    monkeypatch.setattr(guard.subprocess, "run", run)
    tracked = guard.tracked_unmodified("/work/appjail")
    assert tracked("tests/vm/a.sh") and not tracked("tests/vm/b.sh") and not tracked("tests/vm/c.sh")
    assert calls == ["ls-files", "diff"]  # `git diff` compares content: a new timestamp alone is no change


def test_git_that_cannot_start_is_not_a_clean_script(monkeypatch):
    def run(cmd, **kw):
        raise FileNotFoundError("git")

    monkeypatch.setattr(guard.subprocess, "run", run)
    assert not guard.tracked_unmodified("/work/appjail")("tests/vm/a.sh")
    assert guard.check("tests/vm/a.sh", PROJECT, guard.tracked_unmodified(PROJECT))[0] == "ask"


def test_relative_names_are_read_from_where_bash_starts():
    # Claude Code keeps a cd between calls: from docs/, tests/vm/test.sh is docs/tests/vm/test.sh
    assert guard.check("tests/vm/test.sh", PROJECT, lambda path: path in CLEAN, f"{PROJECT}/docs")[0] == "deny"
    assert guard.check("vm/test.sh", PROJECT, lambda path: path in CLEAN, f"{PROJECT}/tests") is None
    assert guard.check(f"echo x > {SP}/a", PROJECT, lambda path: True, SP) is None
    assert guard.check("echo x > a", PROJECT, lambda path: True, SP) is None  # relative to the scratchpad


def test_the_hook_fails_closed(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", PROJECT)

    def boom(*args):
        raise RecursionError("deep")

    monkeypatch.setattr(guard, "check", boom)
    for event in (json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}), "not json", "[]"):
        monkeypatch.setattr("sys.stdin", io.StringIO(event))
        assert guard.main() == 0
        assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_deep_nesting_is_denied_not_an_error(monkeypatch, capsys):
    monkeypatch.setattr(guard, "tracked_unmodified", lambda project: lambda path: True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", PROJECT)
    command = "echo " + "$(echo " * 2000 + "x" + ")" * 2000
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})))
    assert guard.main() == 0
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.fixture
def scratch(monkeypatch):
    """A session's temporary directory under a root that only this test uses: its name gives the user id."""
    with tempfile.TemporaryDirectory(prefix="claude-", dir="/tmp") as root:
        monkeypatch.setattr(guard.os, "getuid", lambda: Path(root).name.removeprefix("claude-"))
        path = Path(root, "s/1/scratchpad")
        path.mkdir(parents=True)
        yield path


def test_a_link_before_dotdot_is_followed(scratch):
    # {scratch}/link/../x is {scratch}/x by its letters, but the system follows the link first
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "inner").mkdir()
        (scratch / "link").symlink_to(Path(tmp) / "inner")
        result = guard.check(f"echo x > {scratch}/link/../x", "/work/appjail", lambda path: True)
        assert result and result[0] == "deny"


@pytest.mark.parametrize(("args", "physical"), [
    (["-P", "d"], True), (["-L", "d"], False), (["-P", "-L", "d"], False), (["-L", "-P", "d"], True),
    (["-PL", "d"], False), (["-LP", "d"], True), (["--", "d"], False)])
def test_cd_follows_the_last_of_l_and_p(args, physical):
    seen = []

    class Ctx:
        def set_cwd(self, path, physical):
            seen.append((path, physical))

    guard._cd(args, Ctx())
    assert seen == [("d", physical)]


def test_a_failed_comparison_with_head_is_not_a_clean_script(monkeypatch):
    def run(cmd, **kw):
        ok = cmd[3] == "ls-files"
        return type("R", (), {"returncode": 0 if ok else 128, "stdout": b"tests/vm/a.sh\0" if ok else b""})()

    monkeypatch.setattr(guard.subprocess, "run", run)
    assert not guard.tracked_unmodified("/work/appjail")("tests/vm/a.sh")


def test_an_untracked_script_that_is_a_fifo_is_not_opened():
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "tests" / "vm").mkdir(parents=True)
        guard.os.mkfifo(Path(tmp) / "tests" / "vm" / "x.sh")
        assert "sha256 unavailable" in guard._untracked("tests/vm/x.sh", tmp)


def test_a_link_in_the_temporary_directory_does_not_hide_a_protected_path(scratch):
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / ".claude").mkdir()
        (scratch / "link").symlink_to(Path(tmp) / ".claude")
        result = guard.check(f"echo x > {scratch}/link/settings.json", tmp, lambda path: True)
        assert result and result[0] == "deny"
        assert guard.check(f"echo x > {scratch}/plain.txt", tmp, lambda path: True) is None


def test_the_hook_denies_and_asks_through_its_output_and_lets_allowed_commands_through(monkeypatch, capsys):
    monkeypatch.setattr(guard, "tracked_unmodified", lambda project: lambda path: True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", PROJECT)
    for command, decision in (("python3 -c 1", "deny"), ("rm docs/y", "ask"), ("git status", None)):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})))
        assert guard.main() == 0
        out = capsys.readouterr().out
        if decision:
            output = json.loads(out)["hookSpecificOutput"]
            assert output["hookEventName"] == "PreToolUse" and output["permissionDecision"] == decision
            assert output["permissionDecisionReason"].startswith("host-exec-guard: ")
        else:
            assert out == ""


def test_settings_run_the_hook_and_block_reads_and_edits():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    hook = settings["hooks"]["PreToolUse"][0]
    assert hook["matcher"] == "Bash"
    assert "host_exec_guard.py" in hook["hooks"][0]["command"]
    perms = settings["permissions"]
    assert perms["blockReadsOutsideWorkingDirectories"] is True
    assert perms["disableBypassPermissionsMode"] == "disable"
    assert {"Edit(./.claude/**)", "Edit(./.git/**)", "Edit(./.githooks/**)"} <= set(perms["deny"])


def test_the_program_of_awk_is_read_from_its_file():
    with tempfile.TemporaryDirectory() as project:
        for text, decision in (("/a|b/ { print }\n", None), ('{ print | "sh" }\n', "ask")):
            Path(project, "p.awk").write_text(text)
            got = guard.check("awk -f p.awk f", project, lambda path: True)
            assert (got and got[0]) == decision, (text, got)
