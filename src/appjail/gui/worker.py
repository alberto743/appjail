# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Run a CLI command off the Tk thread, either in-process (commands that prompt) or as a detached child (run, open)."""

import contextlib
import io
import os
import subprocess
import sys
import threading
from pathlib import Path

from .. import cli, textsafe
from .console import GuiConsole


def run_command(argv, events, gone=None):
    """Start `appjail ARGV` on a thread. Puts ("out", ...) / ("ask", ...) on events, then ("done", status). The thread is
    not a daemon: Python waits for it at exit, so a command is never cut off between two of its writes. gone: an Event
    set when the window no longer exists; a prompt is then canceled instead of waiting forever."""
    def work():
        status = 1
        try:
            status = cli.main(argv, console=GuiConsole(events, gone))
        except SystemExit:  # argparse rejected the arguments (its message went to stderr)
            events.put(("out", "error: invalid arguments"))
            status = 2
        except Exception as e:  # noqa: BLE001  (a bug in a command must not leave the window waiting; the cause is shown)
            events.put(("out", textsafe.clean(f"error: {type(e).__name__}: {e}")))
        events.put(("done", status))

    t = threading.Thread(target=work)
    t.start()
    return t


def spawn_detached(argv, events):
    """Start `python -m appjail ARGV` in its own session, so closing the GUI does not end the app. Streams its output.

    The output passes through a `tee` that outlives the window: writing to a pipe whose reader is gone would kill the
    app (SIGPIPE), while `tee -p` goes on reading and discards what nobody shows."""
    env = dict(os.environ)
    src = str(Path(cli.__file__).resolve().parent.parent)
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    drain = subprocess.Popen(["tee", "-p", "/dev/null"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        proc = subprocess.Popen([sys.executable, "-m", "appjail", *argv], stdout=drain.stdin, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    except OSError:
        drain.stdout.close()
        drain.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):  # the error to tell is why the app did not start
            drain.wait(5)
        raise
    finally:
        drain.stdin.close()  # the app holds the only writing end: tee ends with it

    def pump():
        with io.TextIOWrapper(drain.stdout, errors="replace") as output:
            for line in output:
                events.put(("out", textsafe.clean(line.rstrip("\n"))))
        drain.wait()
        events.put(("done", proc.wait()))

    threading.Thread(target=pump, daemon=True).start()
    return proc
