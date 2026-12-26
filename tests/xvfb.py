# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Start a virtual X server and wait until it takes connections (standard library only: scripts use it too)."""

import socket
import subprocess
import time


def start_xvfb(number, size, timeout=30):
    """The running Xvfb process of display `:number`, ready for clients. Raises when it exits or does not get ready."""
    proc = subprocess.Popen(["Xvfb", f":{number}", "-screen", "0", f"{size}x24", "-nolisten", "tcp"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_ready(proc, number, timeout)
    except BaseException:  # the caller never gets the process, so nobody else would end it
        proc.kill()
        proc.wait()
        raise
    return proc


def _wait_ready(proc, number, timeout):
    deadline = time.monotonic() + timeout
    while (left := deadline - time.monotonic()) > 0:
        if proc.poll() is not None:
            raise RuntimeError(f"Xvfb :{number} exited with status {proc.returncode}")
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(left)
            try:
                s.connect(f"/tmp/.X11-unix/X{number}")
                return
            except OSError:
                time.sleep(0.05)
    raise RuntimeError(f"Xvfb :{number} was not ready in {timeout} seconds")
