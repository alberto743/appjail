# An app's terminal output is cleaned unless granted

*Decision on [isolation](index.md).*

**Context.** An app started with `appjail run` shared the terminal: its output went straight to it. A terminal obeys
control sequences, and some of them set the clipboard or the window title, rewrite earlier lines or make the terminal
type a reply into your input. The jail already stops the app from pushing keystrokes (`TIOCSTI`, a session of its own),
but not from printing. Measured in the test guest: an app that printed an OSC 52 clipboard write, a title change, a
screen clear and two queries reached the terminal in full, and the terminal's replies were waiting in the input after
the app had exited.

**Options.** Leave it documented; give windowed apps no input and write their output to a log; clean the output of every
run; make the cleaning a default that a permission turns off; a pseudo-terminal of the app's own with a filter on its
bytes.

**Decision.** A permission `raw_terminal`, off by default, and `appjail run --raw` for one run. Unless granted, appjail
closes the app's input when it is a terminal, reads output that goes to a terminal through a pipe in pieces of 64 KiB
and writes it there with every escape sequence and control character removed (`termfilter.py`,
`textsafe.clean_output`). The input is closed also when both outputs are redirected: a terminal is one device, and
measured in the test guest, a jailed program could write to it through its input. Redirected streams, menu launches and
the window's runs are not terminals and are left alone. With the permission, the app has the terminal as before, and
gets `TERM` from your environment (when it is a plausible terminal name) and the terminfo directories of the host's
`/usr`.

- **A terminal is the trigger, not a window.** `display` is `wayland` unless chosen otherwise, so "has a window" does
  not tell a graphical app from a command-line one, and `none` is never inferred.
- **A permission, not an option only.** Nothing is granted by default ([principles](../../understand/principles.md)):
  the terminal is one more thing an app can reach. It warns when granted, shows in `perms` and the history like the
  others, and the window shows it as a check box. `--raw` lets you try an app once without recording anything.
- **No log file.** It needs a place, a size limit, a rotation and a command to read it, and it takes away the documented
  way of finding what an app needs by reading what it prints.
- **A line is the unit,** with a cap, because a program can print without ever ending a line: reading line by line used
  to need about 400 MiB of memory for 200 MB of output.

**Rejected.** Cleaning only the apps with a window (it would also catch command-line apps installed with the default
display and spare windowed ones started from a terminal); a log file (above); no permission, always cleaning (it breaks
terminal apps with no way out); a pseudo-terminal with a filter that keeps colors and drawing (see
[deferred work](../deferred.md)).

**A C++ prototype.** The pump in Python takes about 18 MB/s, per line. A version in C++ (`native/termfilter/`, outside
the wheel and the sdist) takes about 220 MB/s and writes the same bytes, as the tests check on built and fuzzed
streams ([measured](../../develop/performance-evidence.md#terminal-output)). It is kept, not shipped: nobody reads
18 MB/s on a terminal, and a program on untrusted bytes would have to run in a jail of its own, as the Wayland proxy
does. It is there to resume if an app is shown to be held back by the pump.

**What the prototype says about a pty proxy.** The pty proxy of the [deferred work](../deferred.md) is not this filter
made faster; the prototype settles four things about it.

- *It is a different program.* The filter above removes every sequence and works in lines: it cuts at `\n`, `\r\n` and
  `\r`, and at 65536 characters. A pty proxy must keep what drawing needs, so it cannot turn `\r` into a line end (a
  carriage return moves the cursor), cannot hold bytes until a line is complete (a prompt has no end), and has to
  recognize a sequence's class as it arrives: a byte-level state machine (ground, escape, CSI, OSC, DCS and the string
  states) with an allow-list on top. Only the UTF-8 decoding, which has to survive a cut at any byte, carries over.
- *What carries over is the way of building it.* The prototype's test is the template: the reference in Python, the
  native program run on the same bytes in pieces from one byte up, built streams and fuzzed ones, and the same bytes
  out. A state machine on untrusted input needs exactly that, with the cuts that matter most for it: a sequence split
  across reads, and a multibyte character split across reads.
- *Speed is not the question it was.* 18 MB/s in Python is far more than anyone reads, so the terminal filter has no
  reason to be native. A pty proxy sits on the path of every keystroke and every redraw, and what it has to keep small
  is latency, not throughput: the echo of a key crosses it twice (in, then out), with a read, a state machine and a
  write each way. **That latency was not measured** and has no figure here. For scale only, the Wayland proxy adds 13 µs
  in C++ and 24 µs in Python to a round trip that takes 19–27 µs
  ([measured](../../develop/performance-evidence.md#the-filtering-proxy-python-and-c)); a terminal is not perceived at
  anything near that, so Python may do. The question to measure is a burst, such as `cat` on a large file or a full
  redraw of a text editor, not a keystroke.
- *The jail, not the language, is the cost.* A filter on untrusted bytes belongs in a jail of its own (no network, no
  home, the seccomp filter, Landlock), as the Wayland proxy runs. The prototype is built outside the wheel and has no
  jail; a shipped one needs the build, the packaging, the runner changes (one program per pipe or pty, the app's
  terminal on its standard input) and the tests of all of it. That is most of the work, and it is the same work
  whichever filter runs inside.

What is known of what such an app prints: htop sends none of the dropped classes (OSC, DCS, APC, PM, SOS, C1 controls
or queries). One app is not a survey. What is missing before the work is worth starting is a list, from the terminal
apps people install (the catalog has many), of what each one emits at startup, while drawing and on exit, sorted by
class; it would give the allow-list its first version and say how often `raw_terminal` is needed at all. The plan, if
the work is taken up: the survey, a design page with the allow-list, a Python reference with the fuzz harness, then the
jailed native program built on the prototype's tests. Nothing of it is scheduled.

**Consequences.** A terminal app, or a command-line tool that asks questions, needs `raw_terminal` or `--raw`. Colors
and progress bars that depend on a terminal are lost, and output can arrive late because a pipe is buffered. appjail
says after the run that sequences were removed, and how to give the terminal. An app with a window behaves as before.
