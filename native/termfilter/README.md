# termfilter: a C++ prototype of the terminal filter

Not shipped: it is outside the wheel and the sdist. appjail runs the pump of `src/appjail/termfilter.py`, in Python;
this program cleans the same bytes the same way: standard input to standard output, every escape sequence and control
character removed, lines ended by `\n`, `\r\n` or `\r`, a line with no end cut at 65536 characters. It is kept in case
the Python pump is shown to hold back an app that prints a lot. The decision is
[An app's terminal output is cleaned unless granted](../../docs/decisions/isolation/terminal-output.md).

```sh
termfilter [--chunk BYTES] [--max-line CHARACTERS] [--status-fd FD]
```

`--chunk` and `--max-line` are the pump's `CHUNK` and `MAX_LINE`, which the tests make small. With `--status-fd`, the
program tells at the end whether it removed a sequence: `1` or `0`, the pump's `saw_escape`.

What a shipped version would be: `runner` starts one program per pipe instead of a thread, in the same kind of jail as
the Wayland proxy (no network, no home, the seccomp filter, Landlock), with the app's pipe as its standard input and
the terminal as its standard output. Nothing of that is built: this is the filter alone.

Build and measure it in a test guest, never on the host:

```sh
tests/vm/sync.sh
tests/vm/ssh.sh 'cd ~/appjail && make -C native/termfilter && \
  APPJAIL_BENCH=1 PYTHONPATH=src python3 tests/bench/bench.py termfilter --native-term native/termfilter/termfilter'
```

`tests/test_termfilter_native.py` builds it when `g++` is installed and runs it and the Python pump over the same
bytes, read in the same pieces: built streams, every cut of a multibyte character or a sequence, and fuzzed ones. Their
output must be the same, byte for byte. A sync of the guest removes the built program: build it again after each.
