# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The Console the GUI hands to the commands. It runs on a worker thread and never touches tkinter.

Output and prompts go to a queue the Tk thread drains. A prompt blocks the worker until the Tk thread answers; a canceled
dialog (or a closing window) answers None, which aborts the command. Confirmations default to No, whatever the command
asks for, and carry everything the command said as the review.
"""

import queue

from .. import textsafe
from ..console import Abort, Console, error_text

GONE_POLL = 0.5  # seconds between looks at whether the window still exists, while a prompt waits


class Request:
    """One prompt: the Tk thread shows it and calls reply()."""

    def __init__(self, kind, prompt, default=False, options=(), review=()):
        self.kind, self.prompt, self.default, self.options, self.review = kind, prompt, default, tuple(options), tuple(review)
        self._answer = queue.Queue(maxsize=1)

    def reply(self, value):
        self._answer.put(value)

    def wait(self, gone=None):
        """The answer; None (canceled) once the window is gone without giving one."""
        while True:
            try:
                return self._answer.get(timeout=None if gone is None else GONE_POLL)
            except queue.Empty:
                if gone.is_set():
                    return None


class GuiConsole(Console):
    def __init__(self, events, gone=None):
        self.events = events  # ("out", text) | ("ask", Request)
        self.gone = gone  # an Event set when the window no longer exists
        self.lines = []  # everything said so far: a confirmation shows it as the review

    def _say(self, text):
        self.lines.append(text)
        self.events.put(("out", text))

    def out(self, line="", max_len=2000):
        self._say(textsafe.clean(line, max_len))

    def warn(self, line, max_len=2000):
        self._say("! warning: " + textsafe.clean(line, max_len))

    def error(self, line):
        self._say(error_text(line))

    def _request(self, kind, prompt, **kw):
        req = Request(kind, textsafe.clean(prompt), **kw)
        self.events.put(("ask", req))
        answer = req.wait(self.gone)
        if answer is None:
            raise Abort("canceled")
        return answer

    def ask(self, prompt):
        return self._request("ask", prompt, review=self.lines).strip()

    def confirm(self, prompt, default=False):  # a default of Yes (writing a menu entry) is for the terminal: here Return never approves
        return self._request("confirm", prompt, review=self.lines)

    def choose(self, prompt, options):
        return self._request("choose", prompt, options=[textsafe.clean(str(o)) for o in options], review=self.lines)
