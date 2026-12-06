# wlfilter: a C++ prototype of the Wayland filter

Not shipped: it is outside the wheel and the sdist. appjail runs `src/appjail/wlproxy.py`, the filter in Python; this
program makes the same decisions, prints the same lines and takes the same arguments. It is kept in case a real app is
shown to lose frames because of the Python proxy. The decision is
[Wayland goes through a filtering proxy](../../docs/decisions/desktop/wayland-proxy.md).

Build and measure it in a test guest, never on the host:

```sh
tests/vm/sync.sh
tests/vm/ssh.sh 'cd ~/appjail && make -C native/wlfilter && \
  APPJAIL_BENCH=1 PYTHONPATH=src python3 tests/bench/bench.py wlfilter synth --native native/wlfilter/wlfilter'
```

`tests/test_wlproxy.py` builds it when `g++` is installed and runs both filters over the same byte streams, built ones
and fuzzed ones: their output must be the same, byte for byte. `tests/test_wlproxy_synth.py` runs both proxies between
synthetic peers, and `tests/compositors/proxy.py` and `synth.py` run them in front of real compositors (pass
`--native native/wlfilter/wlfilter`). A sync of the guest removes the built program: build it again after each.
