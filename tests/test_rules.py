# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The rules of docs/develop/source-tour.md ("Rules the code relies on") that a test can find in the source.

Each rule has two lists, keyed by (module, function):
- ALLOWED: places that follow the rule's intent although they match its pattern, each with its reason;
- KNOWN: places that break the rule and are still to be fixed (coderabbit-review/fix-list.md). The list only
  shrinks: a test fails when a place is fixed and is still listed here, so the list stays true.
A new place that matches a pattern and is in neither list fails the test."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "appjail"
# Python source kept in a string and run elsewhere (in a jail): (module, constant name)
EMBEDDED = [("linger.py", "SUPERVISOR"), ("relay.py", "RELAY")]


def _program(value):
    """The text of an embedded program: a string, or a string with `.replace("@NAME@", ...)` filling its numbers."""
    while isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "replace":
        value = value.func.value
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return re.sub(r"@[A-Z]+@", "0", value.value)
    return None


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        yield rel, tree
        for module, constant in EMBEDDED:
            if module != rel:
                continue
            programs = [_program(node.value) for node in ast.walk(tree) if isinstance(node, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == constant for t in node.targets)]
            assert programs and None not in programs, f"{rel}: {constant} is no longer a program the test can read"
            for text in programs:
                yield f"{rel}:{constant}", ast.parse(text)


def _walk(rel, node, func, chain):
    for child in ast.iter_child_nodes(node):
        inner = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else func
        if isinstance(child, ast.Call):
            yield rel, func, child, chain
        yield from _walk(rel, child, inner, (*chain, child))


def _calls():
    """(module, enclosing function, call node, chain of enclosing nodes) for every call in the package."""
    for rel, tree in _sources():
        yield from _walk(rel, tree, "<module>", ())


def _name(call):
    f = call.func
    if isinstance(f, ast.Attribute):
        base = f.value.id if isinstance(f.value, ast.Name) else (f.value.attr if isinstance(f.value, ast.Attribute) else "")
        return f"{base}.{f.attr}" if base else f".{f.attr}"
    return f.id if isinstance(f, ast.Name) else ""


# the error handlers with which decoding never raises (surrogatepass does, and others are only for encoding)
LENIENT = {"backslashreplace", "ignore", "replace", "surrogateescape"}


def _lenient(call):
    """Whether the call decodes with an error handler that does not raise."""
    return any(k.arg == "errors" and isinstance(k.value, ast.Constant) and k.value.value in LENIENT for k in call.keywords)


@pytest.mark.parametrize(("handler", "lenient"), [
    ("'replace'", True), ("'surrogateescape'", True), ("'strict'", False), ("'surrogatepass'", False),
    ("'xmlcharrefreplace'", False), ("'unknown'", False), ("given", False)])
def test_only_a_handler_that_never_raises_is_lenient(handler, lenient):
    assert _lenient(ast.parse(f"p.read_text(errors={handler})", mode="eval").body) is lenient


def _check(found, allowed, known):
    unexpected = found - set(allowed) - set(known)
    stale = set(known) - found
    unmatched = set(allowed) - found  # a place the scan does not reach, or that no longer exists
    assert not unexpected, f"new places breaking the rule (fix them, or add to ALLOWED with a reason): {sorted(unexpected)}"
    assert not stale, f"fixed places still listed in KNOWN (remove them): {sorted(stale)}"
    assert not unmatched, f"ALLOWED places the scan does not find (fix the scan or the list): {sorted(unmatched)}"


# Resolve before normalizing: os.path.normpath collapses `link/..` before the link is seen.
NORMPATH_ALLOWED = {
    ("grants.py", "check_dir"): "compares a saved path with its normal form to refuse one that is not normal",
    ("grants.py", "normalize_dir"): "refuses a '..' first, so only '.' and repeated slashes go, which cross no link",
    ("permargs.py", "absolute"): "only for a path without '..'; one with '..' is resolved with realpath",
}
NORMPATH_KNOWN = set()


def test_no_normpath_before_binding():
    found = {(rel, func) for rel, func, call, _ in _calls() if _name(call) == "path.normpath"}
    _check(found, NORMPATH_ALLOWED, NORMPATH_KNOWN)


# Checks fail closed: text from /proc (process names, socket paths) is not UTF-8 by contract.
PROC_TEXT_KNOWN = {
    ("linger.py:SUPERVISOR", "stat"),        # same class: a process name that is not UTF-8 ends the supervisor
}


def _reads_proc(func_node):
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("/proc")
               or isinstance(n, ast.arg) and n.arg == "proc"
               for n in ast.walk(func_node))


def test_proc_is_read_without_strict_decoding():
    found = set()
    for rel, tree in _sources():
        for func in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            if not _reads_proc(func):
                continue
            for call in (n for n in ast.walk(func) if isinstance(n, ast.Call)):
                name = _name(call)
                text_open = name == "open" and not any(isinstance(a, ast.Constant) and "b" in str(a.value) for a in call.args[1:])
                if (name.endswith(".read_text") or text_open) and not _lenient(call):
                    found.add((rel, func.name))
    _check(found, {}, PROC_TEXT_KNOWN)


# Bounded waits: a sleep on a computed value is capped with min(...), or listed with the bound that holds.
SLEEP_ALLOWED = {
    ("relay.py:RELAY", "take"): "tokens is in [0, 1) here, so the wait is below 1 / RATE",
    ("relay.py:RELAY", "serve"): "max(0, born + SETTLE - now) is at most SETTLE",
}
SLEEP_KNOWN = set()


def test_sleeps_are_bounded():
    found = set()
    for rel, func, call, _ in _calls():
        if _name(call) not in ("time.sleep", "sleep") or not call.args:
            continue
        arg = call.args[0]
        while isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Div | ast.Mult) and isinstance(arg.right, ast.Constant):
            arg = arg.left  # a bounded value in other units (min(wait, MAX) / 1e9) is still bounded
        if isinstance(arg, ast.Constant) or isinstance(arg, ast.Name) and arg.id.isupper():
            continue  # a literal or a module constant
        if isinstance(arg, ast.Call) and _name(arg) == "min":
            continue
        found.add((rel, func))
    _check(found, SLEEP_ALLOWED, SLEEP_KNOWN)


# Saved state is changed under a lock: manifest.dump runs inside `with store.app_lock(...)`.
DUMP_ALLOWED = {
    ("install.py", "_swap_in"): "only called by swap_in, inside store.app_lock",
}
DUMP_KNOWN = set()


def _under_app_lock(chain):
    """Whether the call runs inside `with store.app_lock(...)` of its own function: a function defined inside the block
    may be called after it ends, so the search stops at the nearest enclosing definition."""
    scopes = [n for n, node in enumerate(chain) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))]
    return any(isinstance(n, ast.With) and any(isinstance(i.context_expr, ast.Call) and _name(i.context_expr) == "store.app_lock"
                                               for i in n.items) for n in chain[scopes[-1] + 1 if scopes else 0:])


def test_manifest_written_under_the_app_lock():
    found = {(rel, func) for rel, func, call, chain in _calls()
             if _name(call) == "manifest.dump" and not _under_app_lock(chain)}
    _check(found, DUMP_ALLOWED, DUMP_KNOWN)


# Owned resources released: a daemon thread in the window dies with it, in the middle of what it was doing.
DAEMON_ALLOWED = {
    ("gui/app.py", "__init__"): "asks the desktop for its color scheme; nothing to finish",
    ("gui/app.py", "_decode_icons"): "decodes icons for display; nothing to finish",
    ("gui/app.py", "off_thread"): "reads for display only (a search, the portal grants); nothing to finish",
    ("gui/worker.py", "spawn_detached"): "shows an app's output; tee goes on reading it when the window is gone",
}
DAEMON_KNOWN = set()


def _daemon(call):
    return any(k.arg == "daemon" and isinstance(k.value, ast.Constant) and k.value.value is True for k in call.keywords)


def test_window_threads_are_not_daemons():
    found = {(rel, func) for rel, func, call, _ in _calls() if rel.startswith("gui/") and _name(call) == "threading.Thread" and _daemon(call)}
    _check(found, DAEMON_ALLOWED, DAEMON_KNOWN)


@pytest.mark.parametrize("allowed", [NORMPATH_ALLOWED, SLEEP_ALLOWED, DUMP_ALLOWED, DAEMON_ALLOWED])
def test_every_exception_has_a_reason(allowed):
    assert all(isinstance(why, str) and why for why in allowed.values())


def _first_call(source, name):
    return next((call, chain) for _, _, call, chain in _walk("t.py", ast.parse(source), "<module>", ()) if _name(call) == name)


def test_a_function_defined_under_the_lock_is_not_under_it():
    _, chain = _first_call("with store.app_lock(n):\n    def later():\n        manifest.dump(p, m)\n", "manifest.dump")
    assert not _under_app_lock(chain)
    _, chain = _first_call("def f():\n    with store.app_lock(n):\n        manifest.dump(p, m)\n", "manifest.dump")
    assert _under_app_lock(chain)


@pytest.mark.parametrize(("errors", "lenient"), [
    ("", False), (", errors='strict'", False), (", errors=None", False), (", errors=e", False),
    (", errors='replace'", True), (", errors='surrogateescape'", True)])
def test_only_a_handler_that_does_not_raise_is_lenient(errors, lenient):
    call, _ = _first_call(f"p.read_text(encoding='utf-8'{errors})", "p.read_text")
    assert _lenient(call) is lenient
