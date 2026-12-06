# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""A Claude Code PreToolUse hook for Bash: on the host, only an allowlist runs (CLAUDE.md, Hard rules).

Three outcomes:

* allow (the hook prints nothing; the usual permission rules then apply): git (without the options that run other
  programs), the repository's tracked and unmodified tests/vm/*.sh and tests/container/run.sh, read-only gh commands,
  read-only text utilities, `timeout`/`time` around any of these, grouping (subshells, braces, case), waiting
  (`sleep`), and file housekeeping (`mkdir`, `rm`, `cp`, `mv`, `touch`, `tee`, `tar c/t`) whose every target is in the
  agent's temporary directory;
* ask (a prompt to the developer, with the reason): what is plausible but not provable here: a repository script that
  is untracked or differs from HEAD, a write whose target is inside the repository or not known to the hook (a
  redirection, `cp`, `tar x`), an `awk` program that could run or write something;
* deny (whatever the permission mode): interpreters, shells, absolute paths, wrappers that run other programs, an
  environment set before a command, writes outside the repository and the temporary directory, writes to `.claude/`,
  `.git/`, `.githooks/` and the repository scripts.

Everything the hook cannot see through is not allowed: a path or a variable it cannot resolve, a pipeline or a
condition that might change where a later command runs. It is stdlib only and never runs the command it checks.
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
ENV_VALUE = re.compile(r"[A-Za-z0-9_.,:-]*|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\x00subst\x00")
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
SUBST = "\x00subst\x00"  # stands for a checked substitution's output
VARIABLE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
CWD = "\x00cwd"  # the taint name of the working directory
LITERAL = "\x01"  # stands for a `$` that is text: single-quoted or escaped

# options and subcommands through which these tools run another program
GIT_GLOBAL_DENY = ("-c", "--config-env", "--exec-path", "--upload-pack", "--receive-pack")
GIT_DENY = {
    "submodule": {"foreach"}, "bisect": {"run"}, "rebase": {"-x", "--exec"}, "difftool": {"-x", "--extcmd", "-t", "--tool"},
}
GIT_DENY_COMMANDS = {"filter-branch", "filter-repo", "mergetool", "daemon", "instaweb", "credential", "archimport"}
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
SED_WRITE = re.compile(r"(^|[;{}\s!])\s*[0-9$,/]*\s*[ewWrR](\s|$)")
SED_SUBST = re.compile(r"s(.)(?:\\.|(?!\1).)*\1(?:\\.|(?!\1).)*\1([A-Za-z0-9]*)")
# awk: a program that runs, reads or writes something other than its input; `||` is a comparison
AWK_RISK = re.compile(r"system|getline|\||ENVIRON|@include|@load|\bclose\s*\(|fflush|(print|printf)\b[^;}\n]*>")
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
            "--info-script", "--new-volume-script")


class Denied(Exception):
    pass


class Context:
    """What the check knows while it reads a command: where relative paths point, which variables hold a literal."""

    def __init__(self, project, tracked, taint=()):
        self.project = project
        self.tracked = tracked
        self.scratch = f"/tmp/claude-{os.getuid()}/"
        self.scratches = {self.scratch, os.path.realpath(self.scratch.rstrip("/")) + "/"}
        self.projects = {project, os.path.realpath(project)}
        self.asks = []
        self.taint = set(taint)  # names (and CWD) set where the hook cannot be sure: never taken as known
        self.new_taint = set()
        self.vars = {}
        self.cwd = None if CWD in self.taint else project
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
        sub = Context(self.project, self.tracked, self.taint)
        sub.asks, sub.new_taint, sub.vars, sub.cwd = self.asks, self.new_taint, dict(self.vars), self.cwd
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

    def set_cwd(self, path):
        """A cd is believed only while the commands joined to it by && run, and only where it runs once, in order:
        it may have failed, and what follows a `;` or a `||` then runs where it was before."""
        if not self.cd_ok:
            self.new_taint.add(CWD)
        if (path is None or not self.cd_ok or CWD in self.taint
                or (not path.startswith("/") and self.cwd is None)):
            self.cwd, self.chain_cwd = None, False
        else:
            new = os.path.normpath(path if path.startswith("/") else os.path.join(self.cwd, path))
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
    lines = text.split("\n")
    out, pending, expand = [], [], []
    i, quote = 0, None
    while i < len(lines):
        line = lines[i]
        out.append(line)
        quote, bare = _unquoted(line, quote)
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
            if unquoted:
                expand.append("\n".join(body))
    return "\n".join(out), expand


def _substitutions(text, check, ask):
    """Check each $(...), `...`, <(...) and >(...) outside single quotes as a command of its own, and stand a
    placeholder in its place. Returns the text with the placeholders."""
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
        if c == "'" and quote is None:
            quote = "'"
        elif c == '"':
            quote = None if quote == '"' else '"'
        if text.startswith("$((", i):
            end = text.find("))", i)
            inner = text[i + 3:end]
            if end < 0 or "$(" in inner or not re.fullmatch(r"[A-Za-z0-9_+*/% ()$<>=!&|?:,-]*", inner):
                raise Denied("arithmetic expansion with a substitution or a subscript is not checked")
            if not re.fullmatch(r"[0-9+*/% ()-]*", inner):  # a name may hold an expression that runs a command
                ask(f"arithmetic on a variable ($(({inner.strip()}))): its value is not known to the hook")
            out.append("0")
            i = end + 2
            continue
        if c in "$<>" and text.startswith("(", i + 1) and (c == "$" or quote is None):
            depth, j = 1, i + 2
            while j < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            if depth:
                raise Denied("unbalanced command substitution")
            check(text[i + 2:j - 1])
            out.append(SUBST)
            i = j
            continue
        if c == "`":
            j = text.find("`", i + 1)
            if j < 0:
                raise Denied("unbalanced backticks")
            check(text[i + 1:j])
            out.append(SUBST)
            i = j + 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


class Word(str):
    """A word with a `$` the shell reads as text (in single quotes, or escaped): `raw` keeps those apart."""
    raw = ""


def _raw(word):
    return getattr(word, "raw", word)


def _mark_literal(text):
    """Stand LITERAL for each `$` that bash does not expand, as the tokenizer drops the quotes that say so."""
    out, quote, i = [], None, 0
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'" and i + 1 < len(text):
            out.append(LITERAL if text[i + 1] == "$" else text[i:i + 2])
            i += 2
            continue
        if c == "'" and quote != '"':
            quote = None if quote == "'" else "'"
        elif c == '"' and quote != "'":
            quote = None if quote == '"' else '"'
        out.append(LITERAL if c == "$" and quote == "'" else c)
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
    for tok in tokens:  # shlex joins neighbouring punctuation: ")||" is ")" and "||"
        if tok and all(c in "();<>|&\n" for c in tok):
            out.extend(PUNCTUATION.findall(tok))
        elif LITERAL in tok:
            word = Word(tok.replace(LITERAL, "$"))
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
                yield ("open",)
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
    anything else the hook cannot read: another expansion, a tilde, a brace."""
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
    return out.replace(LITERAL, "$")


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
    if ".." in path.split("/") and any(c in path for c in "*?["):
        return "unknown"
    path = os.path.normpath(path)
    kinds = {_kind(path, ctx, recursive)}
    real = os.path.realpath(path)  # an existing link on the way may lead somewhere else
    if real != path:
        kinds.add(_kind(real, ctx, recursive))
    for kind in ("protected", "outside", "repo", "shared", "scratch"):
        if kind in kinds:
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
    """Check where `verb` puts or removes files: the scratch directory passes, the repository asks, the rest denies.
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
        if kind == "repo":
            ctx.ask(f"{verb} {word!r} in the repository (a file the Write tool cannot make, such as a binary?)")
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
    _check_env(env, "gh" if name == "gh" else None)
    if "/" in name:
        raise Denied(f"{name!r}: on the host only the repository's tests/vm/*.sh and tests/container/run.sh run by path")
    if name == "git":
        return _git(args)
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
    if name == "find" and FIND_DENY & set(args):
        raise Denied("find with an action that runs or writes")
    if name == "rg" and any(a == "--pre" or a.startswith("--pre=") for a in args):
        raise Denied("rg --pre runs a program")
    if name == "sort" and any(a.startswith(("--compress-program", "-o", "--output")) for a in args):
        raise Denied("sort with an output file or a compressor")
    if name == "tree" and any(a == "-o" or a.startswith("-o") for a in args):
        raise Denied("tree with an output file")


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
    if name.startswith("/"):
        path = os.path.normpath(name)
        rel = os.path.relpath(path, ctx.project) if path.startswith(ctx.project + "/") else ""
    elif ctx.cwd is not None:
        path = os.path.normpath(os.path.join(ctx.cwd, name))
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
    ctx.set_cwd(None if target in (None, "-") else target)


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
    program, i = None, 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if not a.startswith("-"):
            break
        if a[:2] not in AWK_OPTIONS:
            ctx.ask(f"awk {a}: an option that loads or writes a file")
            return
        i += 2 if a in ("-F", "-v") else 1
    if i < len(args):
        program = args[i]
    if program and AWK_RISK.search(program.replace("||", "")):
        ctx.ask("awk with a program that could run a command or write a file")


def _tar(args, ctx):
    if any(a.startswith(TAR_DENY) for a in args):
        raise Denied("tar with an option that runs a program or deletes files")
    letters, archive, long_ops = "", None, set()
    for n, a in enumerate(args):  # the option bundles: `xf`, `-xf`, `-C`; and the long options
        if re.fullmatch(r"-[A-Za-z]+", a) or (n == 0 and re.fullmatch(r"[A-Za-z]+", a)):
            letters += a.lstrip("-")
            if "f" in a and n + 1 < len(args):
                archive = args[n + 1]
        elif a.startswith("--file="):
            archive = a.split("=", 1)[1]
        elif a == "--file" and n + 1 < len(args):
            archive = args[n + 1]
        elif a.startswith("--"):
            long_ops.add(a.split("=", 1)[0])
    if set(letters) & {"I", "F"}:
        raise Denied("tar with an option that runs a program")
    if "x" in letters or long_ops & {"--extract", "--get"}:
        into = next((args[n + 1] for n, a in enumerate(args[:-1]) if a == "-C"), ".")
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
    recursive = name == "mv" or (name == "rm" and any(
        a == "--recursive" or (not a.startswith("--") and ("r" in a or "R" in a)) for a in options))
    _writes(targets, ctx, {"rm": "removing", "mv": "moving to or from"}.get(name, f"{name} writes"),
            removing=name in ("rm", "mv"), recursive=recursive)


def _git(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        if a in GIT_GLOBAL_DENY or a.startswith(tuple(o + "=" for o in GIT_GLOBAL_DENY if o.startswith("--"))):
            raise Denied(f"git {a} can run another program")
        i += 2 if a in ("-C", "--git-dir", "--work-tree", "--namespace") else 1
    if i >= len(args):
        return
    sub, rest = args[i], args[i + 1:]
    if sub in GIT_DENY_COMMANDS:
        raise Denied(f"git {sub} runs other programs")
    if sub in GIT_DENY and GIT_DENY[sub] & {r.split("=", 1)[0] for r in rest}:
        raise Denied(f"git {sub} with an option that runs a program")
    if sub == "config" and (GIT_CONFIG_WRITE & set(rest) or (
            not GIT_CONFIG_READ & set(rest) and len([r for r in rest if not r.startswith("-")]) != 1)):
        raise Denied("git config may only read here: a setting can make git run a program")
    if any(r.startswith(("--upload-pack", "--receive-pack")) or r == "--exec" for r in rest):
        raise Denied("git with an option that runs a program")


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
            a in GH_API_WRITE or a.startswith(tuple(w + "=" for w in GH_API_WRITE if w.startswith("--"))) for a in args):
        return
    ctx.ask("gh " + " ".join(args[:2]) + ": it changes something on GitHub, which is public and hard to undo")


def _sed(args, ctx):
    scripts, operands, suffixes, in_place, explicit, i = [], [], [], False, False, 0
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
            if name == "--file":
                raise Denied("sed -f reads a script from a file")
            if name in ("--expression", "--line-length"):  # these take a value, attached or the next word
                if not eq and i < len(args):
                    value, i = args[i], i + 1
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
                        raise Denied("sed -f reads a script from a file")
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
    for s in scripts:
        if SED_WRITE.search(s) or any(set(m.group(2)) & {"e", "w"} for m in SED_SUBST.finditer(s)):
            raise Denied("a sed script that runs a command or writes a file")
    if in_place:  # the files are written, and so are their backups
        if any("/" in s or "*" in s for s in suffixes):
            raise Denied("sed -i with a backup name the hook cannot place")
        _writes(files, ctx, "sed -i edits")
        _writes([f + s for f in files for s in suffixes if s], ctx, "sed -i backs up to")


def check(command, project, tracked):
    """None when `command` may run on the host; else ("ask", reason) or ("deny", reason)."""
    taint = set()
    for _ in range(4):  # a name set where the hook was unsure is unknown from the start of the next pass
        ctx = Context(project, tracked, taint)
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


def _check(command, ctx):
    text, expanding = _heredocs(command)
    for body in expanding:
        _substitutions(body, lambda inner: _check(inner, ctx.fork()), ctx.ask)
    text = _substitutions(text, lambda inner: _check(inner, ctx.fork()), ctx.ask)
    for item in _commands(_tokens(text), ctx):
        if item[0] == "open":
            ctx.stack.append((ctx.cwd, dict(ctx.vars), ctx.depth, ctx.chain_cwd, set(ctx.chain_vars)))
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
            for target in redirects:  # written before the command's own cd or assignment takes effect
                _write_target(target, ctx)
            _check_words(words, ctx)


def tracked_unmodified(project):
    """A predicate for the repository scripts: tracked, and equal to HEAD. Two git calls for the whole command."""
    known = []

    def git(*args):  # the names it printed, or None when git failed: a failure is not an empty answer
        done = subprocess.run(["git", "-C", project, *args], capture_output=True, check=False)
        return set(done.stdout.decode(errors="replace").split("\0")) if done.returncode == 0 else None

    def tracked(path):
        if not known:
            known.append((git("ls-files", "-z", "--", "tests/vm", "tests/container"),
                          git("diff-index", "--name-only", "-z", "HEAD", "--", "tests/vm", "tests/container")))
        files, changed = known[0]
        return files is not None and changed is not None and path in files and path not in changed
    return tracked


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    if event.get("tool_name") != "Bash":
        return 0
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    project = str(Path(project).resolve())
    verdict = check(str(event.get("tool_input", {}).get("command", "")), project, tracked_unmodified(project))
    if verdict:
        decision, reason = verdict
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                          "permissionDecisionReason": f"host-exec-guard: {reason}"}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
