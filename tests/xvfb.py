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
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Xvfb :{number} exited with status {proc.returncode}")
        with socket.socket(socket.AF_UNIX) as s:
            try:
                s.connect(f"/tmp/.X11-unix/X{number}")
                return proc
            except OSError:
                time.sleep(0.05)
    proc.kill()
    proc.wait()
    raise RuntimeError(f"Xvfb :{number} was not ready in {timeout} seconds")
