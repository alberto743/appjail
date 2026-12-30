# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Start a virtual X server and wait until it takes connections (standard library only: scripts use it too)."""

import contextlib
import os
import select
import subprocess
import time


def start_xvfb(number, size, timeout=30):
    """The running Xvfb process of display `:number`, ready for clients. Raises when it exits or does not get ready.
    It says itself when it is ready (-displayfd): that something answers on the display may be another server."""
    ready, tell = os.pipe()
    try:
        try:
            proc = subprocess.Popen(["Xvfb", f":{number}", "-displayfd", str(tell), "-screen", "0", f"{size}x24", "-nolisten", "tcp"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=(tell,))
        finally:
            os.close(tell)  # the server holds the only one: its end is the end of the pipe
        try:
            deadline, said = time.monotonic() + timeout, b""
            while not said.endswith(b"\n"):  # the number, then the end of the line: it ends itself if it cannot write both
                if not select.select([ready], [], [], max(0.0, deadline - time.monotonic()))[0]:
                    raise RuntimeError(f"Xvfb :{number} was not ready in {timeout} seconds")
                part = os.read(ready, 16)
                if not part:
                    raise RuntimeError(f"Xvfb :{number} ended before it was ready (is the display taken?)")
                said += part
        except BaseException:  # the caller never gets the process, so nobody else would end it
            proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=10)
            raise
        return proc
    finally:
        os.close(ready)
