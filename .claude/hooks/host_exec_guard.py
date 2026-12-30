# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""A Claude Code PreToolUse hook for Bash: on the host, only an allowlist runs (CLAUDE.md, Hard rules).

Three outcomes:

* allow (the hook prints nothing; the usual permission rules then apply): git (without the options that run other
  programs, or that lose or rewrite what others see), the repository's tracked and unmodified tests/vm/*.sh and
  tests/container/run.sh, read-only gh commands, read-only text utilities, `timeout`/`time` around any of these,
  grouping (subshells, braces, case), waiting (`sleep`), and file housekeeping (`mkdir`, `cp`, `touch`, `tee`, `sed -i`,
  a redirection) in the agent's temporary directory or, as with the Edit tool, in the repository;
* ask (a prompt to the developer, with the reason): what can lose work or is public (`git push --force`, `git clean`,
  `git reset --hard`, `gh` writes, removing a file of the repository, anything written under `vm/`), and what is
  plausible but not provable here: a repository script that is untracked or differs from HEAD, a target the hook does
  not know, an `awk` program that could run or write something;
* deny (whatever the permission mode): interpreters, shells, absolute paths, wrappers that run other programs, an
  environment set before a command, writes outside the repository and the temporary directory, writes to `.claude/`,
  `.git/`, `.githooks/` and the repository scripts.

Everything the hook cannot see through is not allowed: a path or a variable it cannot resolve, a pipeline or a
condition that might change where a later command runs. Options are read as the programs read them (an abbreviated
long option, a value attached to a short one, a cluster), and an argument of a tool with options that write or run is
read after expansion, or asks. Relative names are read from the directory Bash starts in, and a substitution from the
directory its command runs in. It fails closed: an error of its own denies. It is stdlib only and never runs the
command it checks.
"""

import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

READ_ONLY = {
    "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "find", "stat", "file", "diff", "cmp", "sort",
    "uniq", "cut", "tr", "echo", "printf", "pwd", "date", "realpath", "readlink", "dirname", "basename", "sha256sum",
    "sha512sum", "md5sum", "jq", "tree", "test", "[", "[[", "true", "false", "seq", "paste", "column", "comm", "nl",
    "od", "break", "continue", "exit", ":", "sleep", "wait", "pgrep", "ps", "which", "type", "uname", "df", "free",
    "nproc",
}
SCRIPTS = re.compile(r"tests/vm/[A-Za-z0-9_.-]+\.sh|tests/container/run\.sh")
# the only variables set before a repository script (GUEST=ubuntu tests/vm/test.sh), and the only ones exported
SCRIPT_ENV = {"GUEST", "PARALLEL"}
TOKEN_ENV = {"GITHUB_TOKEN", "GH_TOKEN"}  # emptied before gh, so that the keyring login answers
ENV_VALUE = re.compile(r"[A-Za-z0-9_.,:-]*|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\x00subst\x00[0-9]+\x00")
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=")
# variables that change how other programs run: never assigned, even on a line of their own
SENSITIVE = re.compile(r"LD_.*|GIT_.*|BASH.*|SSH_.*|XDG_.*|PYTHON.*|PATH|ENV|IFS|SHELLOPTS|PS[0-9]|PROMPT_COMMAND|"
                       r"CDPATH|HOME|GLOBIGNORE|TMPDIR|PAGER|EDITOR|VISUAL|TERM.*|CLAUDE.*|GH_.*|GITHUB_.*|LANG|LC_.*")
KEYWORDS = {"then", "else", "do", "!", "if", "elif", "while", "until", "{"}  # a command follows
OPENERS = {"if", "while", "until", "{"}  # a compound command: what runs inside is not certain
CLOSERS = {"fi", "done", "}"}
OPERATORS = {"&&", "||", ";", "|", "|&", "&", ";;", ";&", ";;&", "\n"}
PUNCTUATION = re.compile(r";;&|;;|;&|&>>|&>|>>|>&|>\||<<<|<<-|<<|<>|<&|&&|\|\||\|&|[();<>|&\n]")
REDIRECTS = {">", ">>", ">|", "&>", "&>>", ">&", "<", "<<", "<<-", "<<<", "<>", "<&"}
WRITES = {">", ">>", ">|", "&>", "&>>", "<>"}
SAFE_TARGETS = {"/dev/null", "/dev/stdout", "/dev/stderr"}
PROTECTED_DIRS = {".claude", ".git", ".githooks"}
# what a path pattern or a recursive operation must not reach: the directories, and the scripts in the repository
PROTECTED_ROOTS = (".claude", ".git", ".githooks", "tests/vm", "tests/container")
KEPT_DIR = "vm"  # the guests: not in git, so what is overwritten there is gone
SUBST = "\x00subst\x00"  # stands for a substitution's output: SUBST, its number, "\x00"
SUBST_AT = re.compile("\x00subst\x00([0-9]+)\x00")
VARIABLE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
CWD = "\x00cwd"  # the taint name of the working directory
LITERAL = "\x01"  # stands for a `$` that is text: single-quoted or escaped
# the other characters the shell reads specially, when quoted or escaped: a stand-in each, so that the tokenizer keeps
# them in the word and the checks can tell a quoted `*` or `(` (text) from a bare one (a pattern, an operator)
QUOTABLE = "*?[]{}~();<>|&"
STAND_IN = {c: chr(0x10 + n) for n, c in enumerate(QUOTABLE)}
RESTORE = str.maketrans({v: k for k, v in STAND_IN.items()} | {LITERAL: "$"})
GLOB = "*?["

# options and subcommands through which these tools run another program
GIT_GLOBAL_DENY = ("-c", "--config-env", "--exec-path", "--upload-pack", "--receive-pack")
GIT_DENY = {
    "submodule": {"foreach"}, "bisect": {"run"}, "rebase": {"-x", "--exec"}, "difftool": {"-x", "--extcmd", "-t", "--tool"},
    "grep": {"-O", "--open-files-in-pager"}, "clone": {"-u", "--upload-pack", "--template", "-c", "--config"},
    "init": {"--template"},
}
# long options that run a program or write a file, for every subcommand; git takes an unambiguous prefix of each
GIT_DENY_LONG = ("--upload-pack", "--receive-pack", "--exec", "--output")
GIT_DENY_COMMANDS = {"filter-branch", "filter-repo", "mergetool", "daemon", "instaweb", "credential", "archimport",
                     "send-email"}
GIT_WRITES = {"archive", "bundle", "format-patch"}  # write files where the hook does not look: ask
# What an ordinary command can lose for good, or publish: these ask. The long options, the short letters, and the short
# letters that take a value, by subcommand.
GIT_ASK = {
    "push": (("--force", "--force-with-lease", "--delete", "--mirror", "--prune", "--tags", "--follow-tags", "--all"), "fd", "o"),
    "reset": (("--hard", "--merge"), "", ""), "worktree": (("--force",), "f", ""), "gc": (("--prune",), "", ""),
    "branch": (("--force", "--delete"), "DMCdf", "u"), "update-ref": (("--stdin",), "d", "m"),
    "switch": (("--discard-changes", "--force", "--force-create"), "fC", "c"), "checkout": (("--force",), "fB", "b"),
    "rm": (("--force",), "f", ""), "mv": (("--force",), "f", ""),
}
GIT_ASK_VERBS = {"stash": {"drop", "clear"}, "reflog": {"expire", "delete"}, "remote": {"add", "set-url", "remove", "rm", "rename"}}
GIT_PATHS = {"rm", "mv", "checkout", "restore"}  # the subcommands that change the files their arguments name
RELEASE_TAG = re.compile(r"(^|[:/])v[0-9]")  # pushing one publishes a release
GIT_CONFIG_READ = {"--get", "--get-all", "--get-regexp", "--list", "-l", "--show-origin", "--show-scope", "get", "list"}
GIT_CONFIG_WRITE = {"--unset", "--unset-all", "--add", "--replace-all", "--rename-section", "--remove-section", "--edit",
                    "-e", "set", "unset", "edit", "rename-section", "remove-section"}
GH_READ = {
    "run": {"list", "view", "watch"}, "pr": {"list", "view", "checks", "diff", "status"}, "issue": {"list", "view"},
    "release": {"list", "view"}, "repo": {"view"}, "workflow": {"list", "view"}, "auth": {"status"},
}
GH_PR_RESTART = {"close", "reopen"}
# gh commands that print a token or run another program (alias, extension): denied; `auth status` is read-only
GH_DENY = {"auth", "extension", "alias", "config", "secret", "ssh-key", "gpg-key", "codespace"}
GH_API_WRITE = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")
FIND_DENY = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
# read-only tools with options that write a file or run a program: (long options, short letters, short letters that
# take a value). A long option matches any prefix of it that getopt would take; a short letter matches anywhere in a
# cluster (-Co) up to a letter that takes a value, as the rest of the cluster is that value (-t, -Iseconds).
OPTION_DENY = {
    "sort": (("--output", "--compress-program"), "o", "kStT"),
    "tree": (("--output",), "oR", "LPIHT"),  # -R with -H writes an HTML page into every directory
    "rg": (("--pre", "--hostname-bin"), "", ""),
    "file": (("--compile",), "C", "efFmP"),  # writes a compiled magic file
    "date": (("--set",), "s", "dfr|I"),  # after "|": a value that can only be attached (-Iseconds)
}
UNIQ_VALUED = ("--skip-fields", "--skip-chars", "--check-chars")
# the read-only tools whose arguments the checks above read: an argument the hook cannot resolve asks
CHECKED_ARGS = set(OPTION_DENY) | {"find", "uniq"}
SED_WRITE = re.compile(r"(^|[;{}\s!])\s*[0-9$,/]*\s*[ewWrR](\s|$)")
SED_SUBST = re.compile(r"s(.)(?:\\.|(?!\1).)*\1(?:\\.|(?!\1).)*\1([A-Za-z0-9]*)")
# awk: a program that runs, reads or writes something other than its input; `||` is a comparison
# read once the text of strings and of patterns is taken out
AWK_RISK = re.compile(r"\bsystem\b|\||ENVIRON|@|\b(print|printf)\b[^;}\n]*>")
AWK_TEXT = re.compile(r'"(?:[^"\\\n]|\\.)*"|(?<=[(~,!&|{};\n])(\s*)/(?:[^/\\\n]|\\.)+/')
AWK_MAX = 1 << 20  # of a program file, in bytes
SED_LONG = ("--quiet", "--silent", "--expression", "--file", "--in-place", "--line-length", "--regexp-extended",
            "--separate", "--unbuffered", "--null-data", "--zero-terminated", "--debug", "--posix", "--sandbox",
            "--follow-symlinks", "--binary", "--help", "--version")
AWK_OPTIONS ={"-F", "-v", "-b", "-n", "-P", "-r", "-c", "-O", "-s", "-S"}
# file housekeeping: the short options each command may carry (anything else asks); the targets are checked
FILE_OPTIONS = {
    "mkdir": re.compile(r"-[pv]+|--parents|--verbose"),
    "touch": re.compile(r"-[acm]+"),
    "rm": re.compile(r"-[rRfvdI]+|--recursive|--force|--verbose|--dir"),
    "cp": re.compile(r"-[rRaplnfvTuP]+|--recursive|--archive|--no-clobber|--force|--verbose|--preserve"),
    "mv": re.compile(r"-[nfvTu]+|--no-clobber|--force|--verbose"),
    "tee": re.compile(r"-[ai]+|--append"),
}
TAR_DENY = ("--remove-files", "--to-command", "--checkpoint-action", "--use-compress-program", "--rsh-command",
            "--info-script", "--new-volume-script", "--rmt-command")
TAR_EXACT = {"--checkpoint"}  # a safe option that is also a prefix of a denied one


class Denied(Exception):
    pass


class Context:
    """What the check knows while it reads a command: where relative paths point, which variables hold a literal."""

    def __init__(self, project, tracked, taint=(), start=None):
        self.project = project
        self.tracked = tracked
        self.start = start or project  # where Bash starts: Claude Code keeps a cd from one call to the next
        self.scratch = f"/tmp/claude-{os.getuid()}/"
        self.scratches = {self.scratch, os.path.realpath(self.scratch.rstrip("/")) + "/"}
        self.projects = {project, os.path.realpath(project)}
        self.asks = []
        self.taint = set(taint)  # names (and CWD) set where the hook cannot be sure: never taken as known
        self.new_taint = set()
        self.vars = {}
        self.cwd = None if CWD in self.taint else self.start
        self.substs = []  # the bodies of the substitutions, by number: checked where the command they are in runs
        self.bodies = []  # the heredocs of the command: the program of an `awk -f` is often one of them
        self.depth = 0  # open if/while/until/for/{ }: what runs inside is conditional or repeated
        self.certain = True  # the command in hand runs, once, in order
        self.cd_ok = False  # ... and a cd in hand is followed only by commands that need it to have worked
        self.chain_cwd = False  # the directory is the one a cd in this && chain set
        self.var_chain = False  # an assignment in hand follows a && link
        self.chain_vars = set()  # the variables set by && links of the chain going on
        self.stack = []

    def ask(self, reason):
        if reason not in self.asks:
            self.asks.append(reason)

    def fork(self):
        """A substitution or a heredoc body: a command of its own, whose changes do not leak out."""
        sub = Context(self.project, self.tracked, self.taint, self.start)
        sub.asks, sub.new_taint, sub.vars, sub.cwd = self.asks, self.new_taint, dict(self.vars), self.cwd
        sub.bodies = self.bodies
        return sub

    def set_var(self, name, value, certain):
        """A variable is known where it is set once, in order; after `&&` it is known only while the chain goes on
        (the link before may have failed, and what follows a `;` then runs without the assignment)."""
        chained = not certain and self.var_chain
        if not certain and not chained:
            self.new_taint.add(name)
        self.vars[name] = _expand(value, self) if ((certain or chained) and name not in self.taint) else None
        if chained:
            self.chain_vars.add(name)

    def set_cwd(self, path, physical=False):
        """A cd is believed only while the commands joined to it by && run, and only where it runs once, in order:
        it may have failed, and what follows a `;` or a `||` then runs where it was before. `cd` drops `name/..`
        without looking (as bash does by default); `cd -P` resolves the links first."""
        if path is not None and self.certain and CWD not in self.taint and (path.startswith("/") or self.cwd):
            joined = os.path.join(self.cwd or "/", path)
            new = os.path.realpath(joined) if physical else os.path.normpath(joined)
            if os.path.isdir(new) and any((new + "/").startswith(p.rstrip("/") + "/") for p in self.projects | self.scratches):
                self.cwd, self.chain_cwd = new, False  # it is there: this cd does not fail
                return
        if not self.cd_ok:
            self.new_taint.add(CWD)
        if (path is None or not self.cd_ok or CWD in self.taint
                or (not path.startswith("/") and self.cwd is None)):
            self.cwd, self.chain_cwd = None, False
        else:
            joined = path if path.startswith("/") else os.path.join(self.cwd, path)
            new = os.path.realpath(joined) if physical else os.path.normpath(joined)
            # a cd to where the command already runs changes nothing, but must not hide an earlier cd of the chain
            self.chain_cwd = self.chain_cwd or new != self.cwd
            self.cwd = new


def _unquoted(line, quote):
    """The quote still open at the end of `line` and the indexes of the characters outside quotes."""
    bare, i = set(), 0
    while i < len(line):
        c = line[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if quote is None and c in "'\"":
            quote = c
        elif quote == c:
            quote = None
        elif quote is None:
            bare.add(i)
        i += 1
    return quote, bare


def _heredocs(text):
    """Remove each heredoc body (data, not commands); an unquoted one expands, so its substitutions are checked."""
    if "<<" not in text:
        return text, [], []
    lines = text.split("\n")
    out, pending, expand, bodies = [], [], [], []
    i, quote = 0, None
    while i < len(lines):
        line = lines[i]
        out.append(line)
        if quote is None and line.lstrip(" \t").startswith("#") and not (i and lines[i - 1].endswith("\\")):
            i += 1  # a comment: a quote or a `<<` in it is text
            continue
        quote, bare = _unquoted(line, quote)
        for n in sorted(bare):  # another `#` may or may not start one: refused where it matters, not worked out
            if line[n] == "#" and (n == 0 or line[n - 1] in " \t;&|()<>`") and re.search(r"['\"]|<<", line[n:]):
                raise Denied("a comment with a quote or `<<` next to a heredoc: put it on a line of its own")
        for m in re.finditer(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2", line):
            if m.start() in bare:  # a `<<` inside a quoted string is text
                pending.append((m.group(3), m.group(1) == "-", not m.group(2)))
        i += 1
        while pending and i <= len(lines):
            word, strip, unquoted = pending.pop(0)
            body = []
            while i < len(lines) and (lines[i].lstrip("\t") if strip else lines[i]) != word:
                body.append(lines[i])
                i += 1
            if i >= len(lines):
                raise Denied(f"heredoc {word!r} is not closed")
            i += 1
            bodies.append("\n".join(body))
            if unquoted:
                expand.append("\n".join(body))
    return "\n".join(out), expand, bodies


def _join_lines(text):
    """The text with each backslash-newline outside single quotes removed, as bash does before it splits words: a
    command continued on the next line is one command. A comment ends at its newline, backslash or not; inside
    $(...) and `...` the quotes start afresh (a `'` there is a quote even within outer double quotes)."""
    out, i, quote = [], 0, None
    nest = []  # for each open substitution: the quote around it, its closer, and the parentheses open inside it
    start = True  # a word may start here: what an escape or a joined line leaves behind counts, not the character before
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'" and i + 1 < len(text):
            if text[i + 1] != "\n":
                out.append(text[i:i + 2])
                start = False
            i += 2
            continue
        # a `#` that starts a word starts a comment, which bash drops; after the `)` of a substitution it does not
        if quote is None and c == "#" and start:
            end = text.find("\n", i)
            i = len(text) if end < 0 else end  # dropped: a backslash in it escapes nothing, quotes in it are text
            continue
        if quote != "'" and text.startswith("$(", i):
            nest.append([quote, ")", 0])
            quote = None
            out.append("$(")
            start = True
            i += 2
            continue
        start = quote is None and c in " \t\n;&|(<>)"
        if c == "`" and quote != "'":
            if nest and nest[-1][1] == "`" and quote is None:
                quote = nest.pop()[0]
            else:
                nest.append([quote, "`", 0])
                quote = None
                start = True
        elif quote is None and nest and nest[-1][1] == ")" and c in "()":
            if c == "(":
                nest[-1][2] += 1
            elif nest[-1][2]:
                nest[-1][2] -= 1
            else:
                quote = nest.pop()[0]
                start = False  # `$(...)#` goes on with the word
        elif c == "'" and quote != '"':
            quote = None if quote == "'" else "'"
        elif c == '"' and quote != "'":
            quote = None if quote == '"' else '"'
        out.append(c)
        i += 1
    return "".join(out)


def _join_body(body):
    """An expanding heredoc body as bash reads it: each backslash-newline removed (quotes are text there), so a
    `$\\⏎(` is a substitution; an escaped backslash stays a pair."""
    out, i = [], 0
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            if body[i + 1] != "\n":
                out.append(body[i:i + 2])
            i += 2
            continue
        out.append(body[i])
        i += 1
    return "".join(out)


def _substitutions(text, check, ask, body=False):
    """Hand each $(...), `...`, <(...) and >(...) outside single quotes to `check`, which returns the placeholder
    that stands in its place. Returns the text with the placeholders. In a heredoc `body` quotes are text: bash expands
    a substitution there even after a `'`."""
    out, i, quote = [], 0, None
    while i < len(text):
        c = text[i]
        if quote == "'":
            out.append(c)
            quote = None if c == "'" else quote
            i += 1
            continue
        if c == "\\" and i + 1 < len(text):
            out.append(text[i:i + 2])
            i += 2
            continue
        if body:
            pass
        elif c == "'" and quote is None:
            quote = "'"
        elif c == '"':
            quote = None if quote == '"' else '"'
        if text.startswith("$((", i):
            end = text.find("))", i)
            inner = text[i + 3:end]
            if end < 0 or "$(" in inner or not re.fullmatch(r"[A-Za-z0-9_+*/% ()$<>=!&|?:,-]*", inner):
                raise Denied("arithmetic expansion with a substitution or a subscript is not checked")
            out.append("0")
            i = end + 2
            continue
        # <(...) and >(...) are process substitutions only in a command: a heredoc body has none
        if c in "$<>" and text.startswith("(", i + 1) and (c == "$" or (not body and quote is None)):
            depth, j = 1, i + 2
            while j < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            if depth:
                raise Denied("unbalanced command substitution")
            out.append(check(text[i + 2:j - 1]))
            i = j
            continue
        if c == "`":
            j = text.find("`", i + 1)
            if j < 0:
                raise Denied("unbalanced backticks")
            out.append(check(text[i + 1:j]))
            i = j + 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


class Word(str):
    """A word with characters the shell reads as text (quoted, or escaped): `raw` keeps those apart, as LITERAL for a
    `$` and a STAND_IN for the others. A Word is never an operator or a pattern."""
    raw = ""


def _raw(word):
    return getattr(word, "raw", word)


def _bare_glob(word):
    """Whether the word holds a pattern character that bash expands (not quoted, not escaped)."""
    return any(c in _raw(word) for c in GLOB)


def _mark_literal(text):
    """Stand LITERAL for each `$` that bash does not expand, and a STAND_IN for each other special character that
    is quoted or escaped, as the tokenizer drops the quotes that say so."""
    out, quote, i = [], None, 0
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt == "$":
                out.append(LITERAL)
            elif nxt in STAND_IN:  # in double quotes the backslash stays, and the character is text either way
                out.append(("\\" if quote else "") + STAND_IN[nxt])
            else:
                out.append(text[i:i + 2])
            i += 2
            continue
        if c == "'" and quote != '"':
            quote = None if quote == "'" else "'"
        elif c == '"' and quote != "'":
            quote = None if quote == '"' else '"'
        elif quote == "'" and c == "$":
            c = LITERAL
        elif quote and c in STAND_IN:
            c = STAND_IN[c]
        out.append(c)
        i += 1
    return "".join(out)


def _tokens(text):
    lexer = shlex.shlex(_mark_literal(text), posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""  # shlex would end a word at a '#' inside it; bash would not, and runs what follows
    try:
        tokens = list(lexer)
    except ValueError as e:
        raise Denied(f"cannot parse the command: {e}") from None
    out = []
    for tok in tokens:  # shlex joins neighboring punctuation: ")||" is ")" and "||"
        if tok and all(c in "();<>|&\n" for c in tok):
            out.extend(PUNCTUATION.findall(tok))
        elif tok != tok.translate(RESTORE):
            word = Word(tok.translate(RESTORE))
            word.raw = tok
            out.append(word)
        else:
            out.append(tok)
    return out


def _head(words):
    n = 0
    while n < len(words) and words[n] in KEYWORDS:
        n += 1
    return words[n:]


def _commands(tokens, ctx):
    """Split into simple commands, taking redirections out (each checked). Yields ("open",) and ("close",) around a
    group in parentheses, and ("cmd", words, before, after, targets) with the operators on each side and the files
    its redirections write; a case's patterns are not commands."""
    words, redirs, before = [], [], None
    cases, pattern = 0, False  # open case commands; a pattern comes next
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if words[:1] == ["[["] and "]]" not in words and tok in ("&&", "||", "(", ")"):
            words.append(tok)  # inside [[ ]] these combine tests; they do not end the command
            i += 1
            continue
        if isinstance(tok, Word):  # quoted or escaped: an argument, whatever it spells
            words.append(tok)
            i += 1
            continue
        if tok == "\n" and not words and not redirs and before in ("&&", "||", "|", "|&"):
            i += 1  # a line ending in && (or || or |) goes on to the next line
            continue
        if tok in OPERATORS or tok in ("(", ")"):
            head = _head(words)
            if tok == ")" and not words and i and tokens[i - 1] == "(":
                raise Denied("function definitions are not allowed")
            if tok == "(" and (pattern and not words or (head[:1] == ["case"] and head[-1] == "in")):
                i += 1  # the optional parenthesis before a case pattern
                continue
            if head[:1] == ["case"] and tok in (")", "|", "\n"):  # case WORD in [PATTERN)]
                cases += 1
                ctx.depth += 1
                pattern = tok != ")"
                words = []
                i += 1
                continue
            if pattern and tok in (")", "|"):  # a pattern, or one of several: one word
                if len(words) > 1:
                    raise Denied("a case pattern is one word")
                pattern = tok == "|"
                words = []
                i += 1
                continue
            if head[:1] == ["esac"]:
                if cases:
                    cases -= 1
                    ctx.depth = max(0, ctx.depth - 1)
                pattern = False
                if redirs:
                    yield ("cmd", [], before, tok, redirs)
                words, redirs = [], []
            elif words or redirs:
                if tok == "(" and head:  # a word before a parenthesis: bash reads a function definition
                    raise Denied("function definitions are not allowed")
                yield ("cmd", words, before, tok, redirs)
                words, redirs = [], []
            if tok == "(":
                yield ("open", before)
            elif tok == ")":
                yield ("close",)
            pattern = pattern or (cases > 0 and tok in (";;", ";&", ";;&"))
            before = tok
            words = []
        elif tok in REDIRECTS:
            target = tokens[i + 1] if i + 1 < len(tokens) else ""
            if tok in WRITES or (tok == ">&" and not target.isdigit() and target != "-"):
                redirs.append(target)  # checked with the command, once the chain it follows is settled
            if words and words[-1].isdigit():
                words.pop()  # the file descriptor of 2>&1
            i += 1
        else:
            words.append(tok)
        i += 1
    if _head(words)[:1] == ["esac"]:
        ctx.depth = max(0, ctx.depth - 1) if cases else ctx.depth
        if redirs:
            yield ("cmd", [], before, None, redirs)
    elif words or redirs:
        yield ("cmd", words, before, None, redirs)


def _expand(word, ctx):
    """The word with the variables it names replaced by their known literal values, or None when it holds
    anything else the hook cannot read: another expansion, a tilde, a brace (quoted ones are text)."""
    word = _raw(word)
    if SUBST in word or "`" in word or word.startswith("~"):
        return None
    unknown = []

    def value(m):
        name = m.group(1) or m.group(2)
        if name == "CLAUDE_PROJECT_DIR":
            return ctx.project
        known = None if name in ctx.taint else ctx.vars.get(name)
        if known is None or re.search(r"[\s*?\[{}$\x01]", known):  # one that splits or globs is several words
            unknown.append(name)
            return ""
        return known

    out = VARIABLE.sub(value, word)
    if unknown or "$" in out or SUBST in out or "{" in out or "}" in out:
        return None
    return out.translate(RESTORE)


def _classify(word, ctx, recursive=False):
    """Where a path points: scratch (the agent's temporary directory), repo, protected (a part of the repository the
    developer edits), outside, or unknown."""
    path = _expand(word, ctx)
    if path is None:
        return "unknown"
    if not path.startswith("/"):
        if ctx.cwd is None:
            return "unknown"
        path = os.path.join(ctx.cwd, path)
    if ".." in path.split("/") and any(c in path for c in GLOB):
        return "unknown"
    lexical = os.path.normpath(path)
    kinds = {_kind(lexical, ctx, recursive)}
    # the system resolves `link/..` through the link: resolve the path as written, not its lexical form
    real = os.path.realpath(path)
    if real != lexical:
        kinds.add(_kind(real, ctx, recursive))
    for kind in ("protected", "outside", "kept", "repo", "shared", "scratch"):
        if kind in kinds:
            if kind in ("scratch", "shared") and _bare_glob(word):
                return "unknown"  # a pattern may match a link that leads anywhere: not provable here
            return kind
    return "outside"


def _kind(path, ctx, recursive):
    for scratch in ctx.scratches:
        if (path + "/") == scratch:
            return "outside"  # the directory of every session
        if (path + "/").startswith(scratch):
            # s/ID/scratchpad is a session's own; what is above it is shared by the sessions of this user
            return "scratch" if len(path[len(scratch):].split("/")) >= 3 else "shared"
    for project in ctx.projects:
        if path == project or path.startswith(project + "/"):
            rel = os.path.relpath(path, project)
            if rel.split("/")[0] in PROTECTED_DIRS or SCRIPTS.fullmatch(rel):
                return "protected"
            if any(c in rel for c in "*?[") and _glob_reaches(rel, recursive):
                return "protected"  # a pattern that can match a protected path
            if recursive and (rel == "." or any(p == rel or p.startswith(rel + "/") for p in PROTECTED_ROOTS)):
                return "protected"  # a directory that holds protected paths
            if fnmatch.fnmatchcase(KEPT_DIR, rel.split("/")[0]):  # also of a pattern that can match it
                return "kept"
            return "repo"
    return "outside"


def _glob_reaches(rel, recursive):
    """Whether a pattern, read a component at a time, can name a protected root, something inside one (every
    script is), or, for a recursive operation, a directory above one."""
    parts = rel.split("/")
    for root in PROTECTED_ROOTS:
        names = root.split("/")
        if all(fnmatch.fnmatchcase(name, part) for name, part in zip(names, parts)) and (
                len(parts) >= len(names) or recursive):
            return True
    return False


def _writes(targets, ctx, verb, removing=False, recursive=False):
    """Check where `verb` puts or removes files. The scratch directory passes, and so does a write in the repository, as
    with the Edit tool: git shows it and brings the file back. Removing there asks, and so does the guests' directory.
    A recursive operation on a directory also reaches what is inside it."""
    for word in targets:
        kind = _classify(word, ctx, recursive)
        if kind == "shared" and removing:
            ctx.ask(f"{verb} {word!r}: a directory the sessions of this user share")
        if kind == "protected":
            raise Denied(f"{verb} {word!r}: .claude, .git, .githooks and the repository scripts are edited by the "
                         "developer, not by a command")
        if kind == "outside":
            raise Denied(f"{verb} {word!r}: outside the repository and the scratchpad")
        if kind == "kept" or kind == "repo" and removing:
            ctx.ask(f"{verb} {word!r} in the repository")
        elif kind == "unknown":
            ctx.ask(f"{verb} {word!r}: the hook cannot tell where that path points")


def _write_target(target, ctx):
    if target not in SAFE_TARGETS:
        _writes([target], ctx, "writing to")


def _check_env(env, kind):
    """The variables set before a command: GUEST before a repository script, an empty token before gh."""
    for name, value in env:
        if name in SCRIPT_ENV and kind == "script" and ENV_VALUE.fullmatch(value):
            continue
        if name in TOKEN_ENV and kind == "gh" and value == "":
            continue
        raise Denied(f"setting {name} before a command is not allowed (only GUEST= or PARALLEL= before a repository "
                     "script, an empty GITHUB_TOKEN= or GH_TOKEN= before gh)")


def _assign(name, value, ctx, certain):
    if SENSITIVE.fullmatch(name) and not (name in TOKEN_ENV and value == ""):
        raise Denied(f"assigning {name} changes how other programs run")
    ctx.set_var(name, value, certain)


def _check_words(words, ctx, env=(), wrapped=False):
    certain = ctx.certain
    for n, word in enumerate(words):
        if word.startswith("#"):  # a comment to the end of the line; the words after a ';' on it are still checked
            words = words[:n]
            break
    while words and words[0] in KEYWORDS:
        if words[0] in OPENERS:
            ctx.depth += 1
        certain = ctx.cd_ok = ctx.var_chain = False
        words = words[1:]
    if not words:
        return
    if words[0] in CLOSERS:
        ctx.depth = max(0, ctx.depth - 1)
        return
    if words[0] == "for":  # for NAME in WORDS: no command of its own
        ctx.depth += 1
        if len(words) > 1:
            ctx.var_chain = False
            _assign(words[1], "", ctx, False)
        return
    env = list(env)
    while not wrapped and words and ASSIGNMENT.match(words[0]):
        name, _, value = _raw(words[0]).partition("=")
        env.append((name, value))
        words = words[1:]
    if not words:  # a plain assignment
        for name, value in env:
            _assign(name, value, ctx, certain)
        return
    name, args = words[0], words[1:]
    if name == "time":
        return _check_words([a for a in args if a != "-p"], ctx, env, wrapped=True) if args else None
    if name == "timeout":
        return _timeout(args, ctx, env)
    script = _script(name, ctx)
    if not script and (SUBST in name or "$" in name):
        raise Denied("a command named by an expansion is not allowed")
    if script:
        _check_env(env, "script")
        if not ctx.tracked(script):
            ctx.ask(_untracked(script, ctx.project))
        return
    if name == "read":  # `IFS= read -r line`: for this command alone
        env = [e for e in env if e[0] != "IFS"]
    _check_env(env, "gh" if name == "gh" else None)
    if "/" in name:
        raise Denied(f"{name!r}: on the host only the repository's tests/vm/*.sh and tests/container/run.sh run by path")
    if name == "git":
        return _git(args, ctx)
    if name in ("gh", "sed"):
        return {"gh": _gh, "sed": _sed}[name](args, ctx)
    if name == "awk":
        return _awk(args, ctx)
    if name == "cd":
        return _cd(args, ctx)
    if name in ("export", "unset"):
        return _export(name, args, ctx, certain)
    if name == "read":
        ctx.var_chain = False
        names = [a for a in args if ASSIGNMENT.fullmatch(a + "=")]
        for a in names or ["REPLY"]:  # without a name, read fills REPLY
            _assign(a, "", ctx, False)
        return
    if name in FILE_OPTIONS:
        return _files(name, args, ctx)
    if name == "tar":
        return _tar(args, ctx)
    if name not in READ_ONLY:
        raise Denied(f"{name!r} does not run on the host: run it in the guest (tests/vm/ssh.sh) or the tooling container")
    if name == "printf" and any(a == "-v" for a in args):
        raise Denied("printf -v assigns a variable")
    if name in CHECKED_ARGS:
        _read_only_args(name, args, ctx)


def _long_match(arg, options, exact=()):
    """The option of `options` that a long argument names: the whole name, or a prefix getopt would take."""
    given = arg.partition("=")[0]
    if len(given) <= 2 or given in exact:
        return None
    return next((o for o in options if o.startswith(given)), None)


def _option_hit(args, longs, shorts, valued):
    """The first argument that names a denied option. The word after a short option that takes a value is that
    value, not an option."""
    required, _, optional = valued.partition("|")
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a == "--":
            return None
        if a.startswith("--"):
            if _long_match(a, longs):
                return a
        elif a.startswith("-") and len(a) > 1:
            for n, letter in enumerate(a[1:], 1):
                if letter in shorts:
                    return a
                if letter in required or letter in optional:
                    skip = letter in required and n == len(a) - 1  # -t x: the value is the next word
                    break
    return None


def _read_only_args(name, args, ctx):
    """The arguments of a read-only tool with options that write or run, as bash hands them over: an argument the
    hook cannot resolve (an expansion it does not know, a bare pattern that may match a file named like an option)
    asks (see _resolved); the others are checked all the same, since a deny wins over an ask."""
    values = _resolved(name, args, ctx)
    if name == "find" and FIND_DENY & set(values):
        raise Denied("find with an action that runs or writes")
    if name in OPTION_DENY and (hit := _option_hit(values, *OPTION_DENY[name])):
        raise Denied(f"{name} {hit}: an option that writes a file or runs a program")
    if name == "uniq":
        operands, i = [], 0
        while i < len(values):
            a = values[i]
            if a == "--":
                operands += values[i + 1:]
                break
            if a.startswith("-") and not a.startswith("--") and len(a) > 1:
                for n, letter in enumerate(a[1:], 1):  # a cluster (-cf 1): a value letter takes the rest, or the next word
                    if letter in "fsw":
                        i += n == len(a) - 1
                        break
            elif _long_match(a, UNIQ_VALUED) and "=" not in a:
                i += 1  # the value is the next word
            elif not a.startswith("-") or a == "-":
                operands.append(a)
            i += 1
        if len(operands) > 1 and operands[1] != "-":
            _writes([operands[1]], ctx, "uniq writes")


def _timeout(args, ctx, env):
    """timeout [OPTION] DURATION COMMAND...: the command is checked as if it stood alone."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in ("-k", "-s", "--kill-after", "--signal") else 1
    if i >= len(args) or not re.fullmatch(r"[0-9.]+[smhd]?", args[i]):
        raise Denied("timeout needs a literal duration")
    if i + 1 < len(args):
        _check_words(args[i + 1:], ctx, env, wrapped=True)


def _script(name, ctx):
    """The repository-relative path when `name` is one of the repository's scripts, else None. A relative name is
    read from where the command runs: where that is not known, the script asks."""
    if "/" not in name or LITERAL in _raw(name):  # a `$` that is text names a relative path, not the project
        return None
    for prefix in ("$CLAUDE_PROJECT_DIR/", "${CLAUDE_PROJECT_DIR}/"):
        if name.startswith(prefix):
            name = ctx.project + "/" + name[len(prefix):]
    if name.startswith("/") or ctx.cwd is not None:
        joined = name if name.startswith("/") else os.path.join(ctx.cwd, name)
        path = os.path.normpath(joined)
        if os.path.realpath(joined) != os.path.realpath(path):
            return None  # the kernel follows a link before `..`: the file run is not the one the name spells
        rel = os.path.relpath(path, ctx.project) if path.startswith(ctx.project + "/") else ""
    else:
        rel = os.path.normpath(name)
        if SCRIPTS.fullmatch(rel):
            ctx.ask(f"{name} is relative to a directory the hook cannot establish")
    return rel if SCRIPTS.fullmatch(rel) else None


def _untracked(script, project):
    """The ask for a script that is not tracked, differs from HEAD or could not be compared with it."""
    directory, _, name = script.rpartition("/")
    digest = "unavailable"
    try:
        # the file is found among the entries of its directory, never by a path built from the command
        for entry in os.scandir(os.path.join(project, "tests", "container" if "container" in directory else "vm")):
            if entry.name == name and entry.is_file(follow_symlinks=False):  # a FIFO would wait for a writer
                with open(entry.path, "rb") as f:
                    digest = hashlib.sha256(f.read(1 << 20)).hexdigest()[:16]
    except OSError:
        pass
    return (f"{script} is not tracked, differs from HEAD or could not be compared with it (sha256 {digest}): "
            f"read the file, and for a tracked one `git diff HEAD -- {script}`, before approving")


def _cd(args, ctx):
    pos = [a for a in args if a != "--" and not a.startswith("-") or a == "-"]
    target = _expand(pos[0], ctx) if pos else None
    physical = False
    for a in args:  # the last of -L and -P wins, clusters included (-PL is logical)
        if a == "--" or not a.startswith("-") or a == "-":
            break
        for letter in a[1:]:
            physical = True if letter == "P" else False if letter == "L" else physical
    ctx.set_cwd(None if target in (None, "-") or len(pos) > 1 else target, physical)  # bash refuses a second operand


def _export(name, args, ctx, certain):
    for a in args:
        var, eq, value = _raw(a).partition("=")
        if name == "unset" or not eq:
            ok = var in SCRIPT_ENV | TOKEN_ENV and not (name == "unset" and eq)
        else:
            ok = (var in SCRIPT_ENV and ENV_VALUE.fullmatch(value)) or (var in TOKEN_ENV and value == "")
        if not ok:
            raise Denied(f"{name} {a.split('=')[0]}: only GUEST and PARALLEL are exported, and the tokens emptied")
        if name == "export" and eq:
            ctx.set_var(var, value, certain)
        elif name == "unset":
            ctx.var_chain = False
            ctx.set_var(var, "", False)


def _awk(args, ctx):
    program, files, i = None, [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if not a.startswith("-"):
            break
        if a[:2] == "-f":
            files.append(a[2:] or (args[i + 1] if i + 1 < len(args) else ""))
            i += 1 if a[2:] else 2
            continue
        if a[:2] not in AWK_OPTIONS:
            ctx.ask(f"awk {a}: an option that loads or writes a file")
            return
        i += 2 if a in ("-F", "-v") else 1
    if files:
        program = _awk_files(files, ctx)
        if program is None:
            ctx.ask("awk -f: a program the hook cannot read")
            return
    elif i < len(args):
        program = _expand(args[i], ctx)  # the text awk runs: a variable or a substitution is read, or asks
        if program is None:
            ctx.ask(f"awk {_raw(args[i])!r}: a program the hook cannot read before bash expands it")
            return
    # system( as written too: a quote in a pattern the hook does not recognize would hide it as text
    if program and (re.search(r"\bsystem\s*\(", program) or AWK_RISK.search(AWK_TEXT.sub('""', "\n" + program).replace("||", ""))):
        ctx.ask("awk with a program that could run a command or write a file")


def _awk_files(files, ctx):
    """The text of the programs that awk reads from files: what is there now and, since a command often writes its
    program first, the heredocs of the command. None when there is neither."""
    texts = list(ctx.bodies)
    for word in files:
        path = _expand(word, ctx)
        if path is None or _classify(word, ctx) in ("outside", "unknown"):
            return None
        path = Path(ctx.cwd or ctx.project, path)
        if path.is_file() and path.stat().st_size <= AWK_MAX:
            texts.append(path.read_text(errors="replace"))
        elif path.exists() or not ctx.bodies:
            return None
    return "\n".join(texts)


def _vanishes(word, value):
    """Whether a word that is not empty as written expands to nothing: bash drops it when it is unquoted, which the
    hook cannot tell once the quotes are gone."""
    return value == "" and _raw(word) != ""


def _resolved(name, args, ctx):
    """The arguments as bash hands them to the program: each expanded where the hook can; one it cannot read (an
    unknown variable, a substitution, a bare pattern) asks, since it may become an option, and is checked as written."""
    out = []
    for a in args:
        value = _expand(a, ctx)
        if value is None or _bare_glob(a):
            ctx.ask(f"{name} {_raw(a)!r}: an argument the hook cannot read before bash expands it")
            value = str(a)
        elif _vanishes(a, value):  # unquoted, bash drops it and the next word moves up: checked as dropped
            ctx.ask(f"{name} {_raw(a)!r}: an expansion to nothing, which bash drops unless it is quoted")
            continue
        if value == a:
            out.append(a)  # nothing to expand: the word as it was, with what it says is quoted
            continue
        word = Word(value)
        word.raw = value.replace("$", LITERAL)  # already expanded: a `$` left is text
        out.append(word)
    return out


def _tar(args, ctx):
    args = _resolved("tar", args, ctx)
    if any(a.startswith("--") and _long_match(a, TAR_DENY, TAR_EXACT) for a in args):
        raise Denied("tar with an option that runs a program or deletes files")
    letters, archive, long_ops, dirs, odd = "", None, set(), [], []
    for n, a in enumerate(args):  # the option bundles: `xf`, `-xf`, `-C`; and the long options (any prefix)
        nxt = args[n + 1] if n + 1 < len(args) else None
        if a != "-C" and "C" in a and (n == 0 or re.match(r"-[A-Za-z]", a)):
            odd.append(a)  # `-Cdir`, `xfC`: a directory in a spelling that is not worked out
        if re.fullmatch(r"-[A-Za-z]+", a) or (n == 0 and re.fullmatch(r"[A-Za-z]+", a)):
            letters += a.lstrip("-")
            if "f" in a and nxt is not None:
                archive = nxt
            if a == "-C" and nxt is not None:
                dirs.append(nxt)
        elif a.startswith("--"):
            given, eq, value = a.partition("=")
            name = _long_match(given, ("--file", "--directory", "--extract", "--get", "--create", "--append",
                                       "--update", "--delete", "--concatenate", "--catenate", "--force-local"))
            long_ops.add(name or given)
            if name in ("--file", "--directory"):
                value = value if eq else nxt
                if name == "--file":
                    archive = value
                elif value is not None:
                    dirs.append(value)
    if set(letters) & {"I", "F"}:
        raise Denied("tar with an option that runs a program")
    if archive and ":" in archive.split("/")[0] and "--force-local" not in long_ops:
        raise Denied("tar with an archive on another host runs a remote shell")
    if "x" in letters or long_ops & {"--extract", "--get"}:
        if len(dirs) > 1 or odd or any(_long_match(a, ("--one-top-level",)) for a in args if a.startswith("--")):
            raise Denied("tar extracts into several directories, or one the hook does not read: give one `-C DIR`")
        into = dirs[0] if dirs else "."
        _writes([into], ctx, "extracting into")
        ctx.ask(f"tar extracts an archive into {into!r}: its members are what the guest sent")
    elif set(letters) & set("cruA") or long_ops & {"--create", "--append", "--update", "--delete", "--concatenate",
                                                      "--catenate"}:  # the archive is written
        if archive in (None, ""):
            ctx.ask("tar writes an archive to its default device")
        elif archive != "-":
            _writes([archive], ctx, "writing the archive")


def _files(name, args, ctx):
    allowed, operands, options, i = FILE_OPTIONS[name], [], [], 0
    target_dir = None
    while i < len(args):
        a = args[i]
        if a == "--":
            operands += args[i + 1:]
            break
        if name == "cp" and a in ("-t", "--target-directory") and i + 1 < len(args):
            target_dir = args[i + 1]
            i += 2
            continue
        if name == "cp" and a.startswith("--target-directory="):
            target_dir = a.split("=", 1)[1]
        elif a.startswith("-") and a != "-":
            options.append(a)
        else:
            operands.append(a)
        i += 1
    for a in options:
        if not (allowed.fullmatch(a) or (name == "cp" and a.startswith("--target-directory="))):
            ctx.ask(f"{name} {a}: an option the hook does not know")
    if name == "cp":  # the last operand is written; the others are read
        sources, dest = (operands, target_dir) if target_dir else (operands[:-1], operands[-1] if operands else None)
        targets = [dest] if dest else []
        into = _expand(dest, ctx) if dest else None
        if into is not None:  # the destination may be a directory (the hook does not look): each name in it is checked
            for s in sources:
                source = _expand(s, ctx)
                if source is None:
                    ctx.ask(f"cp {_raw(s)!r}: the hook cannot tell what name it would write")
                    continue
                child = Word(into.rstrip("/") + "/" + os.path.basename(source.rstrip("/")))
                child.raw = child.replace("$", LITERAL)  # already expanded: a `$` left is text
                targets.append(child)
    else:
        targets = operands
    # a recursive copy merges a directory into its destination: what is inside that is reached as well
    recursive = name == "mv" or (name in ("rm", "cp") and any(
        a in ("--recursive", "--archive") or (not a.startswith("--") and set(a) & set("rRa" if name == "cp" else "rR"))
        for a in options))
    _writes(targets, ctx, {"rm": "removing", "mv": "moving to or from"}.get(name, f"{name} writes"),
            removing=name in ("rm", "mv"), recursive=recursive)


def _git_denied(arg, options):
    """Whether a git argument names one of `options` as git parses it: a long option or a prefix of it, with or
    without `=value`; a short option alone, with its value attached (-x<cmd>), or in a cluster (-ix<cmd>)."""
    if arg.startswith("--"):
        return _long_match(arg, [o for o in options if o.startswith("--")]) is not None
    if arg.startswith("-") and len(arg) > 1:
        return any(o[1] in arg[1:] for o in options if len(o) == 2 and o[0] == "-")
    return arg in options  # a subcommand word: `submodule foreach`, `bisect run`


def _git(args, ctx):
    args = _resolved("git", args, ctx)
    i = 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        if (a in GIT_GLOBAL_DENY or a.startswith(tuple(o + "=" for o in GIT_GLOBAL_DENY if o.startswith("--")))
                or (a.startswith("-c") and not a.startswith("--"))):
            raise Denied(f"git {a} can run another program")
        i += 2 if a in ("-C", "--git-dir", "--work-tree", "--namespace") else 1
    if i >= len(args):
        return
    sub, rest = args[i], args[i + 1:]
    if sub in GIT_DENY_COMMANDS:
        raise Denied(f"git {sub} runs other programs")
    if sub in GIT_DENY and any(_git_denied(r, GIT_DENY[sub]) for r in rest):
        raise Denied(f"git {sub} with an option that runs a program")
    if sub == "config" and (GIT_CONFIG_WRITE & set(rest) or (
            not GIT_CONFIG_READ & set(rest) and len([r for r in rest if not r.startswith("-")]) != 1)):
        raise Denied("git config may only read here: a setting can make git run a program")
    if any(r.startswith("--") and _long_match(r, GIT_DENY_LONG) for r in rest):
        raise Denied("git with an option that runs a program or writes a file")
    if sub in GIT_WRITES and not (sub == "format-patch" and "--stdout" in rest):
        ctx.ask(f"git {sub} writes files where the hook does not look")
    _git_loses(sub, rest, ctx)


def _git_loses(sub, rest, ctx):
    """Ask before what git cannot bring back or what everybody sees; deny a way around the protected files and the commit
    check. An ordinary push is allowed."""
    words = [r for r in rest if not r.startswith("-")]
    if sub == "commit" and _option_hit(rest, ("--no-verify",), "n", "mFcCt"):
        raise Denied("git commit without its hook, which looks for personal data")
    # unstaging, spelled out: with any other option (git takes shortened ones) it may write the files too
    options = {r for r in rest if r.startswith("-")}
    index_only = sub == "restore" and options & {"--staged", "-S"} and options <= {"--staged", "-S", "--quiet", "-q", "--"}
    if sub in GIT_PATHS and not index_only and any(_classify(w, ctx, recursive=True) == "protected" for w in words):
        raise Denied(f"git {sub}: .claude, .git, .githooks and the repository scripts are edited by the developer")
    hit = _option_hit(rest, *GIT_ASK[sub]) if sub in GIT_ASK else None
    hit = hit or next((w for w in words[:1] if w in GIT_ASK_VERBS.get(sub, ())), None)
    if sub == "push":
        hit = hit or next((w for w in words if w[:1] in ("+", ":") or RELEASE_TAG.search(w)), None)
    if sub == "clean" and not _option_hit(rest, ("--dry-run",), "n", "e"):
        hit = "without -n"
    if sub == "apply" and not any(r in ("--check", "--stat", "--numstat", "--summary", "--cached") for r in rest):
        hit = "changes the files that the patch names"
    if sub == "restore" and not index_only:
        hit = "over changes that are not committed"
    if sub == "checkout" and not hit and not {"-b", "--orphan"} & set(rest) and ("--" in rest or any(
            os.path.lexists(os.path.join(ctx.cwd or ctx.project, w)) for w in words)):
        hit = "over changes that are not committed"
    if hit:
        ctx.ask(f"git {sub} {hit}: it can lose work, or change what is published")


def _gh(args, ctx):
    status = args[:2] == ["auth", "status"] and not any(  # the flag by meaning: --show-token=true, -at
        a == "--show-token" or a.startswith("--show-token=") or (a.startswith("-") and not a.startswith("--") and "t" in a[1:])
        for a in args)
    if args and args[0] in GH_DENY and not status:
        raise Denied(f"gh {args[0]} can print a token or run another program")
    if len(args) >= 2 and args[1] in GH_READ.get(args[0], ()):
        return
    if len(args) == 3 and args[0] == "pr" and args[1] in GH_PR_RESTART and args[2].isdigit():
        return
    if args and args[0] == "api" and not any(
            a in GH_API_WRITE or a.startswith(tuple(w + "=" for w in GH_API_WRITE if w.startswith("--")))
            # a short flag takes its value attached (-XPOST) and joins a cluster (-iXPOST)
            or (a.startswith("-") and not a.startswith("--") and _option_hit([a], (), "XfF", "pHqt"))
            for a in args[1:]):
        return
    ctx.ask("gh " + " ".join(args[:2]) + ": it changes something on GitHub, which is public and hard to undo")


def _sed(args, ctx):
    scripts, operands, suffixes, in_place, explicit, i = [], [], [], False, False, 0
    sandbox = from_file = False  # with --sandbox sed itself refuses to run a command or to open another file
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            operands += args[i:]
            break
        if a.startswith("--"):
            given, eq, value = a.partition("=")
            matches = [o for o in SED_LONG if o == given or o.startswith(given)]  # getopt takes a unique prefix
            if given in SED_LONG:
                matches = [given]
            if len(matches) != 1:
                raise Denied(f"sed {given}: an option the hook does not know")
            name = matches[0]
            if name == "--sandbox":
                sandbox = True
            if name in ("--expression", "--file", "--line-length"):  # these take a value, attached or the next word
                if not eq and i < len(args):
                    value, i = args[i], i + 1
                if name == "--file":
                    from_file = explicit = True
                if name == "--expression":
                    scripts.append(value)
                    explicit = True
            elif name == "--in-place":
                in_place = True
                suffixes.append(value)
            continue
        if a.startswith("-") and a != "-":
            for j, ch in enumerate(a[1:], 1):  # a bundle: -ne 's/a/b/p', -i.bak, -es/a/b/
                if ch in "ef":
                    value = a[j + 1:] or (args[i] if i < len(args) else "")
                    i += 0 if a[j + 1:] else 1
                    if ch == "f":
                        from_file = explicit = True
                        break
                    scripts.append(value)
                    explicit = True
                    break
                if ch == "i":
                    in_place = True
                    suffixes.append(a[j + 1:])
                    break
                if ch == "l" and j == len(a) - 1:
                    i += 1  # -l N
            continue
        operands.append(a)
    if not explicit and operands:  # without -e, the first operand is the program, with or without `--`
        scripts.append(operands[0])
        operands = operands[1:]
    files = operands
    if from_file and not sandbox:
        raise Denied("sed -f reads a script from a file: use `sed --sandbox -f`")
    for s in scripts if not sandbox else ():
        if SED_WRITE.search(s) or any(set(m.group(2)) & {"e", "w"} for m in SED_SUBST.finditer(s)):
            raise Denied("a sed script that may run a command or write a file: use `sed --sandbox`, which refuses only those")
    if in_place:  # the files are written, and so are their backups
        if any("/" in s or "*" in s for s in suffixes):
            raise Denied("sed -i with a backup name the hook cannot place")
        _writes(files, ctx, "sed -i edits")
        _writes([f + s for f in files for s in suffixes if s], ctx, "sed -i backs up to")


def check(command, project, tracked, start=None):
    """None when `command` may run on the host; else ("ask", reason) or ("deny", reason). `start` is the directory
    Bash starts in (the project when not given)."""
    taint = set()
    for _ in range(4):  # a name set where the hook was unsure is unknown from the start of the next pass
        ctx = Context(project, tracked, taint, start)
        try:
            _check(command, ctx)
        except Denied as e:
            return "deny", str(e)
        if ctx.new_taint <= taint:
            break
        taint |= ctx.new_taint
    else:
        return "deny", "the command changes variables or directories too intricately to be read"
    return ("ask", "; ".join(ctx.asks)) if ctx.asks else None


def _queue(ctx, inner):
    """Keep a substitution's body for later: it runs where the command it is part of runs."""
    ctx.substs.append(inner)
    return f"{SUBST}{len(ctx.substs) - 1}\x00"


def _run_substs(ctx, words):
    """Check the substitutions in these words as commands of their own, from the directory the command runs in."""
    for word in words:
        for m in SUBST_AT.finditer(_raw(word) or ""):
            n = int(m.group(1))
            if ctx.substs[n] is not None:
                inner, ctx.substs[n] = ctx.substs[n], None
                _check(inner, ctx.fork())


def _unknown(ctx):
    """For what runs at a moment the hook does not track: neither the directory nor a variable is known there."""
    ctx.vars = {}
    ctx.cwd = None
    return ctx


def _check(command, ctx):
    text, expanding, bodies = _heredocs(command)
    ctx.bodies += bodies
    for body in expanding:  # when the body is read is not tracked: with nothing known
        _substitutions(_join_body(body), lambda inner: (_check(inner, _unknown(ctx.fork())), SUBST + "0\x00")[1],
                       ctx.ask, body=True)
    text = _substitutions(_join_lines(text), lambda inner: _queue(ctx, inner), ctx.ask)
    for item in _commands(_tokens(text), ctx):
        if item[0] == "open":
            ctx.stack.append((ctx.cwd, dict(ctx.vars), ctx.depth, ctx.chain_cwd, set(ctx.chain_vars)))
            if item[1] in ("&&", "|", "|&"):  # the group runs only if the link before it worked: a cd included
                ctx.chain_cwd = False
                ctx.chain_vars.clear()
        elif item[0] == "close":
            if ctx.stack:
                ctx.cwd, ctx.vars, ctx.depth, ctx.chain_cwd, ctx.chain_vars = ctx.stack.pop()  # the next operator decides
        else:
            _, words, before, after, redirects = item
            continues = before in ("&&", "|", "|&")  # a pipeline belongs to the && link it follows
            if ctx.chain_cwd and not continues:  # the && chain a cd began is over: the cd may have failed
                ctx.cwd, ctx.chain_cwd = None, False
            if ctx.chain_vars and not continues:
                ctx.vars.update(dict.fromkeys(ctx.chain_vars))
                ctx.chain_vars.clear()
            alone = ctx.depth == 0 and after not in ("||", "|", "|&", "&", ";;", ";&", ";;&")
            ctx.certain = alone and before in (None, ";", "\n", "(")
            ctx.var_chain = alone and before == "&&"
            ctx.cd_ok = alone and before in (None, ";", "\n", "(", "&&") and after == "&&"
            saved = ctx.certain, ctx.var_chain, ctx.cd_ok
            _run_substs(ctx, [*words, *redirects])  # expanded where the command runs, before it runs
            ctx.certain, ctx.var_chain, ctx.cd_ok = saved
            for target in redirects:  # written before the command's own cd or assignment takes effect
                _write_target(target, ctx)
            _check_words(words, ctx)
    # what was never part of a command checked above (a case word, a pattern): with nothing known
    for n, inner in enumerate(ctx.substs):
        if inner is not None:
            ctx.substs[n] = None
            _check(inner, _unknown(ctx.fork()))


def tracked_unmodified(project):
    """A predicate for the repository scripts: tracked, and equal to HEAD in content (a new timestamp alone is not a
    change). Two git calls for the whole command."""
    known = []

    def git(*args):  # the names it printed, or None when git failed or did not start: neither is an empty answer
        try:
            done = subprocess.run(["git", "-C", project, *args], capture_output=True, check=False)
        except OSError:
            return None
        return set(done.stdout.decode(errors="replace").split("\0")) if done.returncode == 0 else None

    def tracked(path):
        if not known:
            known.append((git("ls-files", "-z", "--", "tests/vm", "tests/container"),
                          git("diff", "--no-ext-diff", "--no-textconv", "--name-only", "-z", "HEAD", "--",
                              "tests/vm", "tests/container")))
        files, changed = known[0]
        return files is not None and changed is not None and path in files and path not in changed
    return tracked


def _emit(decision, reason):
    json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                      "permissionDecisionReason": f"host-exec-guard: {reason}"}}, sys.stdout)


def main():
    """Fails closed: an input it cannot read or an error of its own denies (Claude Code runs the command after any
    other non-zero exit of a hook)."""
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise TypeError("not an object")
        if event.get("tool_name") != "Bash":
            return 0
        project = str(Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()).resolve())
        start = event.get("cwd")  # where Bash starts: Claude Code carries a cd from one call to the next
        start = str(Path(start).resolve()) if isinstance(start, str) and start.startswith("/") else None
        verdict = check(str(event.get("tool_input", {}).get("command", "")), project, tracked_unmodified(project),
                        start)
    except Exception as e:  # noqa: BLE001  (any failure, a RecursionError included, must not let the command run)
        verdict = ("deny", f"the hook could not check the command ({type(e).__name__}): run it in the guest")
    if verdict:
        _emit(*verdict)
    return 0


if __name__ == "__main__":
    sys.exit(main())
