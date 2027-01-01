# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The private audio graph against a real PipeWire, WirePlumber and pipewire-pulse (guest only).

The host side is a private stack with a test microphone (a tone), a second microphone, a speaker (a null sink) and a camera
stand-in. The app side is the real appjail graph (audiojail.PrivateAudio) and a real app jail. Besides what the graph does,
the tests record what it does not do: the limits listed in docs/decisions/desktop/audio-graph.md.
"""

import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from appjail import audiojail, jail, runner, runtimejail, seccomp
from appjail.manifest import Manifest, Permissions

from . import pwsources
from .helpers import COMPOSITOR, build, integration, wait_for

# seconds for the private graph to come up, link or unlink: usually under one, several on a loaded guest (a run of the
# whole file with the guest's CPUs busy took more than 8); only a failure waits this long
SETTLE = 20

SPEAKER_CONF = """context.objects = [
  { factory = adapter args = { factory.name = support.null-audio-sink node.name = host-speaker media.class = Audio/Sink object.linked = true } }
]
"""
TONE = ("import math, struct, wave; w = wave.open('/home/app/tone.wav', 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000); "
        "w.writeframes(b''.join(struct.pack('<h', int(12000 * math.sin(2 * math.pi * 440 * i / 48000))) for i in range(48000 * 3))); w.close()")


class Host:
    """The host's audio: a private PipeWire stack standing in for the user's desktop."""

    def __init__(self, base):
        self.base = base
        self.rt = base / "host"
        self.rt.mkdir(mode=0o700)
        cfg = base / "hostcfg" / "pipewire" / "pipewire.conf.d"
        cfg.mkdir(parents=True)
        self.feeders = []
        sources = [("camera.conf", pwsources.camera("host-camera", "media.type = Video media.role = Camera")),
                   ("speaker.conf", (SPEAKER_CONF, None))]
        for mic in ("host-mic", "host-mic2"):
            sources.append((f"{mic}.conf", pwsources.microphone(mic, base)))
        for name, conf in sources:
            text, feeder = conf if isinstance(conf, tuple) else (conf, None)
            (cfg / name).write_text(text)
            if feeder:
                self.feeders.append(feeder)
        self.env = {"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(self.rt), "XDG_CONFIG_HOME": str(base / "hostcfg"), "HOME": str(base)}
        self.procs = []

    @property
    def pulse(self):
        return f"unix:{self.rt}/pulse/native"

    def start(self, cmd):
        proc = subprocess.Popen([cmd], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(proc)
        return proc

    def nodes(self):
        out = subprocess.run(["pw-dump"], env=self.env, capture_output=True, text=True, timeout=10).stdout
        try:
            return {o["info"]["props"].get("node.name"): o["id"] for o in json.loads(out) if o.get("type", "").endswith("Node")}
        except (ValueError, KeyError, TypeError):
            return {}

    def pactl(self, *args):
        return subprocess.run(["pactl", "-s", self.pulse, *args], env=self.env, check=True, capture_output=True, text=True).stdout

    def set_default(self, kind, name, timeout=10):
        """Make a device the default (kind: sink or source). A device that was only just loaded is not known to the session
        manager at once: pactl answers "Not supported" until it is, so ask again."""
        deadline = time.monotonic() + timeout
        while True:
            done = subprocess.run(["pactl", "-s", self.pulse, f"set-default-{kind}", name], env=self.env, capture_output=True, text=True)
            if done.returncode == 0:
                return
            if time.monotonic() > deadline:
                raise AssertionError(f"set-default-{kind} {name}: {done.stderr.strip()}")
            time.sleep(0.2)

    def default(self, kind):
        """The current default sink or source, by name."""
        done = subprocess.run(["pactl", "-s", self.pulse, f"get-default-{kind}"], env=self.env, capture_output=True, text=True)
        return done.stdout.strip()

    def links(self):
        """The host nodes the app's tunnels are linked to: (sources feeding the tunnel, sinks the tunnel feeds)."""
        sources, sinks, current = set(), set(), ""
        for line in subprocess.run(["pw-link", "-l"], env=self.env, capture_output=True, text=True).stdout.splitlines():
            if not line.startswith(" "):
                current = line.strip()
                continue
            other = line.strip()[3:].split(":")[0].strip()
            if current.startswith("PipeWire:input") and line.strip().startswith("|<-"):
                sources.add(other)
            elif current.startswith("PipeWire:output") and line.strip().startswith("|->"):
                sinks.add(other)
        return sorted(sources), sorted(sinks)

    def streams(self, kind):
        """(device name, stream name) of every recording ('source-output') or playback ('sink-input') stream on the host."""
        device_kind = "sources" if kind == "source-output" else "sinks"
        index = {}
        for line in self.pactl("list", "short", device_kind).splitlines():
            fields = line.split("\t")
            index[fields[0]] = fields[1]
        out, block = [], {}
        for line in self.pactl("list", f"{kind}s").splitlines():
            line = line.strip()
            if line.lower().startswith(kind.replace("-", " ") + " #"):
                block = {}
                out.append(block)
            elif line.startswith(("Source:", "Sink:")):
                block["device"] = index.get(line.split(":", 1)[1].strip(), "?")
            elif line.startswith("media.name"):
                block["stream"] = line.split("=", 1)[1].strip(' "')
        return out


@pytest.fixture
def host():
    for tool in (*audiojail.TOOLS, "pw-record", "pw-link", "pactl", "parec", "paplay", "pw-cat"):
        if not shutil.which(tool):
            pytest.skip(f"needs {tool} (tests/vm/packages.txt)")
    base = Path(tempfile.mkdtemp(prefix="pa"))
    h = Host(base)
    try:
        for feeder in h.feeders:  # blocks in open() until the pipe tunnel reads: a process of its own
            h.procs.append(subprocess.Popen(feeder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        h.start("pipewire")
        assert wait_for(lambda: (h.rt / "pipewire-0").is_socket(), 10)
        h.start("wireplumber")
        assert wait_for(lambda: {"host-mic", "host-mic2", "host-speaker"} <= set(h.nodes()), SETTLE), h.nodes()
        h.start("pipewire-pulse")
        assert wait_for(lambda: (h.rt / "pulse" / "native").is_socket(), 10)
        # Two sources are equally good, so WirePlumber's choice of the default may change as the nodes come in (it does with
        # 1.6, and a tunnel that connected before the change keeps the first link and gets a second). A host with a settled
        # default is the one the tests are about. All the devices are in first (on a loaded guest host-mic2 came in after
        # the default was set, and became it), and the defaults are read back before a test starts.
        h.set_default("source", "host-mic")
        h.set_default("sink", "host-speaker")
        assert wait_for(lambda: h.default("source") == "host-mic" and h.default("sink") == "host-speaker", SETTLE)
        yield h
    finally:
        for p in reversed(h.procs):
            p.terminate()
        for p in h.procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        shutil.rmtree(base, ignore_errors=True)


def private(host, mic=True, name="notes-app"):
    return audiojail.PrivateAudio(name, mic, host.rt / "pulse" / "native", host.rt, os.getuid(), os.getgid())


def in_jail(sandbox, audio, command):
    """Run a command in an app jail whose audio is this private graph."""
    (sandbox / "rt").mkdir(exist_ok=True)
    kw = build(sandbox, sandbox / "rt", audio=True, display="none")
    kw["command"] = command
    fd = seccomp.open_fd(False)
    try:
        args = runtimejail.runtime_args(**kw, audio_sockets=(audio.pipewire_socket, audio.pulse_socket), seccomp_fd=fd)
        return jail.supervise([jail.find_bwrap(), *args], timeout=60, pass_fds=(fd,), keep=1 << 20)
    finally:
        os.close(fd)


def peak(data):
    """Largest absolute sample of a 16-bit little-endian WAV (header skipped); 0 when there is nothing."""
    body = data[44:]
    n = len(body) // 2
    return max((abs(x) for x in struct.unpack(f"<{n}h", body[:n * 2])), default=0)


def node_names(proc):
    """The node names of a pw-dump run in the jail. A dump that failed or cannot be read fails the test: an empty list would
    pass every check that something is absent."""
    assert proc.returncode == 0, proc.stderr
    return sorted(o["info"]["props"]["node.name"] for o in json.loads(proc.stdout) if o.get("type", "").endswith("Node"))


def hears_the_host_source(host, wav, app_records):
    """app_records() returns what the app recorded from its microphone: it must hold the tone of the host's source. That source
    is now and then silent on a loaded machine (a plain recording from it, with no appjail involved, shows it), so it is
    recorded directly all the while; the app fails only when it heard nothing in three tries and the source did play. A try in
    which the direct recording got no data says nothing about the app; the test fails when that is so every time. The source
    can stay like that between two recordings (linked and running, but its clock never ticks; seen without appjail, 3 times
    in 1200): another recording does not free it, suspending it does."""
    played, compared = False, False
    for _ in range(3):
        wav.unlink(missing_ok=True)
        reference = subprocess.Popen(["pw-record", "--target", "host-mic", str(wav)], env=host.env, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        got_data = False
        try:
            got_data = wait_for(lambda: wav.exists() and wav.stat().st_size > 4096, 10)
            if got_data:
                heard = peak(app_records())
        finally:
            reference.send_signal(signal.SIGINT)
            reference.wait(10)
        if not got_data:
            host.pactl("suspend-source", "host-mic", "1")
            host.pactl("suspend-source", "host-mic", "0")
            continue
        if heard > 1000:
            return
        compared = True
        played = played or peak(wav.read_bytes()) > 1000
    assert compared, "the reference recorder captured nothing"
    assert not played, "the app recorded silence while the host source played"
    pytest.skip("the test host's own source was silent all the time: nothing to compare the private graph with")


def record(sandbox, audio, target="app-mic", seconds=3):
    path = sandbox / "home" / "rec.wav"
    path.unlink(missing_ok=True)
    in_jail(sandbox, audio, ["/usr/bin/timeout", "-s", "INT", str(seconds), "/usr/bin/pw-record", "--target", target, "/home/app/rec.wav"])
    return path.read_bytes() if path.exists() else b""


# -- what the app sees and gets --------------------------------------------------------------


@integration
def test_the_app_sees_only_the_tunnels_and_records_the_host_microphone(sandbox, host):
    with private(host) as audio:
        seen = node_names(in_jail(sandbox, audio, ["/usr/bin/pw-dump"]))
        assert {"app-speaker", "app-mic"} <= set(seen)
        assert not [n for n in seen if n.startswith("host-") or "v4l2" in n], seen  # no host device, no camera
        hears_the_host_source(host, sandbox / "reference.wav", lambda: record(sandbox, audio))


@integration
def test_without_mic_there_is_no_source_and_only_silence(sandbox, host):
    with private(host, mic=False) as audio:
        seen = node_names(in_jail(sandbox, audio, ["/usr/bin/pw-dump"]))
        assert "app-speaker" in seen and "app-mic" not in seen and not [n for n in seen if n.startswith("host-")]
        # pw-record falls back to the default source, which is the private sink's monitor: silence, never the host microphone
        assert peak(record(sandbox, audio)) == 0


@integration
def test_an_app_cannot_load_a_tunnel_to_the_host_microphone_through_pipewire_pulse(sandbox, host):
    """pactl load-module is open to every Pulse client unless the server refuses it. An app without `mic` must not be able to
    give itself the host microphone that way (found by loading module-tunnel-source from inside the app jail)."""
    with private(host, mic=False) as audio:
        load = in_jail(sandbox, audio, ["/usr/bin/pactl", "load-module", "module-tunnel-source",
                                        f"server=unix:{audiojail.HOST_PULSE}", "source_name=hostmic"])
        assert load.returncode != 0, load.stdout
        seen = node_names(in_jail(sandbox, audio, ["/usr/bin/pw-dump"]))
        assert "hostmic" not in seen and not [n for n in seen if n.startswith("host-")], seen
        assert peak(record(sandbox, audio, target="hostmic")) == 0


@integration
def test_a_pulse_only_app_sees_the_tunnels_too(sandbox, host):
    with private(host) as audio:
        assert "PipeWire" in in_jail(sandbox, audio, ["/usr/bin/pactl", "info"]).stdout
        sources = in_jail(sandbox, audio, ["/usr/bin/pactl", "list", "short", "sources"]).stdout
        assert "app-mic" in sources and "host-" not in sources
        path = sandbox / "home" / "p.wav"

        def parec():
            path.unlink(missing_ok=True)
            in_jail(sandbox, audio, ["/usr/bin/timeout", "-s", "INT", "4", "/usr/bin/parec", "--device=app-mic", "--file-format=wav", "/home/app/p.wav"])
            return path.read_bytes()
        hears_the_host_source(host, sandbox / "reference.wav", parec)


@integration
@pytest.mark.parametrize("native", [False, True], ids=["pulse-client", "pipewire-client"])
def test_playback_reaches_the_host_speaker(sandbox, host, native):
    with private(host, mic=False) as audio:
        assert in_jail(sandbox, audio, ["/usr/bin/python3", "-c", TONE]).returncode == 0
        out = sandbox / "host.wav"
        # recorded from the moment the recorder is attached until the tone has played, however long the jail takes to start
        # on a loaded machine (a fixed head start and a fixed length could miss the tone)
        rec = subprocess.Popen(["parec", "-s", host.pulse, "-d", "host-speaker.monitor", "--file-format=wav", str(out)],
                               env=host.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            assert wait_for(lambda: any(s.get("device") == "host-speaker.monitor" for s in host.streams("source-output")), 10)
            play = ["/usr/bin/pw-cat", "--playback", "/home/app/tone.wav"] if native else ["/usr/bin/paplay", "/home/app/tone.wav"]
            assert in_jail(sandbox, audio, play).returncode == 0
        finally:
            rec.send_signal(signal.SIGINT)
            rec.wait(10)
        assert peak(out.read_bytes()) > 3000


@integration
def test_no_camera_is_ever_in_the_graph_even_with_one_on_the_host(sandbox, host):
    if not Path("/sys/class/video4linux/video0").exists():
        pytest.skip("needs a video device (the vivid module)")
    with private(host) as audio:
        assert not [n for n in node_names(in_jail(sandbox, audio, ["/usr/bin/pw-dump"])) if "v4l2" in n or "camera" in n]


@integration
def test_a_stray_node_makes_the_graph_unusable(host, monkeypatch):
    stray = pwsources.camera("stray-camera", "media.type = Video")
    real = audiojail.pipewire_conf
    monkeypatch.setattr(audiojail, "pipewire_conf", lambda mic: real(mic) + stray)
    with pytest.raises(audiojail.AudioUnavailable, match="stray-camera"), private(host):
        pytest.fail("a graph with a stray node must not be handed to an app")


# -- the daemons -------------------------------------------------------------------------------


def descendants(pid):
    kids = {}
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                ppid = int(re.search(r"^PPid:\s+(\d+)", (p / "status").read_text(errors="replace"), re.MULTILINE).group(1))
            except (OSError, AttributeError):
                continue
            kids.setdefault(ppid, []).append(int(p.name))
    out, todo = [], [pid]
    while todo:
        for k in kids.get(todo.pop(), []):
            out.append(k)
            todo.append(k)
    return out


def rss_kib(pid):
    try:
        return int(re.search(r"^VmRSS:\s+(\d+)", Path(f"/proc/{pid}/status").read_text(errors="replace"), re.MULTILINE).group(1))
    except (OSError, AttributeError):
        return 0


@integration
def test_the_daemons_are_jailed_and_nothing_outlives_the_graph(host):
    with private(host) as audio:
        kids = descendants(audio.proc.pid)
        names = {Path(f"/proc/{k}/comm").read_text(errors="replace").strip() for k in kids if Path(f"/proc/{k}/comm").exists()}
        assert {"pipewire", "wireplumber", "pipewire-pulse"} <= names
        assert sum(rss_kib(k) for k in kids) < 200 * 1024  # about 36 MiB measured
        base = audio.base
    assert wait_for(lambda: not any(Path(f"/proc/{k}").exists() for k in kids), 5)
    assert not base.exists()


@integration
def test_killing_the_jail_takes_every_daemon_with_it(host):
    with private(host) as audio:
        kids = descendants(audio.proc.pid)
        audio.proc.kill()
        assert wait_for(lambda: not any(Path(f"/proc/{k}").exists() for k in kids), 5), "daemons outlived the jail"
        s = socket.socket(socket.AF_UNIX)
        with pytest.raises(OSError):
            s.connect(str(audio.pipewire_socket))  # the socket file stays, but nobody answers


@integration
def test_the_host_sees_a_stream_named_after_the_app(host):
    with private(host):
        assert wait_for(lambda: host.streams("source-output"), SETTLE)
        stream = host.streams("source-output")[0]["stream"]
        assert stream.startswith("Tunnel for ") and stream.endswith("@notes-app"), stream


# -- limits (docs/decisions/desktop/audio-graph.md): what the graph does not do ---------------------------------------


@integration
def test_the_tunnel_uses_the_default_source_at_connection_time(host):
    host.set_default("source", "host-mic2")
    with private(host):
        assert wait_for(lambda: any(s.get("device") == "host-mic2" for s in host.streams("source-output")), SETTLE), host.streams("source-output")


@integration
def test_a_default_change_adds_links_and_unplug_removes_only_the_unplugged_ones(host):
    """Measured on the real graph (pactl shows only one source per stream and hides this). A headset that becomes the default
    is ADDED to the tunnel's links (playback on both, the microphone mixed from both) instead of replacing them; unplugging
    removes only its own links; nothing re-attaches by itself. WirePlumber 0.5.19 with PipeWire 1.6.11 (Fedora 45) moves the
    microphone link instead of adding to it: the tunnel then follows the new default only (see camera-audio-evidence.md)."""
    def stable(*expected):
        return wait_for(lambda: host.links() in expected, SETTLE)

    with private(host):
        assert wait_for(lambda: all(host.links()), SETTLE)
        assert host.links() == (["host-mic"], ["host-speaker"])
        host.pactl("load-module", "module-null-sink", "sink_name=headset")
        time.sleep(2)
        assert host.links() == (["host-mic"], ["host-speaker"])  # plugged, not the default: nothing happens
        host.set_default("sink", "headset")
        host.set_default("source", "headset.monitor")
        assert stable((["headset", "host-mic"], ["headset", "host-speaker"]), (["headset"], ["headset", "host-speaker"]))  # added, or moved
        index = next(line.split("\t")[0] for line in host.pactl("list", "short", "modules").splitlines() if "sink_name=headset" in line)
        host.pactl("unload-module", index)
        assert stable((["host-mic"], ["host-speaker"]), ([], []))  # the unplugged device's links are gone (PipeWire 1.6.11: the tunnel too)
        host.pactl("load-module", "module-null-sink", "sink_name=headset")
        time.sleep(3)
        assert host.links() in ((["host-mic"], ["host-speaker"]), ([], []))  # and nothing re-attaches by itself


@integration
def test_a_tunnel_on_a_headset_that_is_unplugged_goes_silent_for_good(sandbox, host):
    host.pactl("load-module", "module-null-sink", "sink_name=headset")
    host.set_default("sink", "headset")
    host.set_default("source", "headset.monitor")
    with private(host) as audio:
        assert wait_for(lambda: host.links() == (["headset"], ["headset"]), SETTLE), host.links()
        index = next(line.split("\t")[0] for line in host.pactl("list", "short", "modules").splitlines() if "sink_name=headset" in line)
        host.pactl("unload-module", index)
        assert wait_for(lambda: host.links() == ([], []), SETTLE), host.links()  # attached to nothing
        # PipeWire up to 1.6.2: the app is not told, its graph is unchanged. PipeWire 1.6.11: the tunnel nodes go away and the
        # app has no audio device at all. Either way nothing of the host is reachable. The two nodes go one after the other:
        # a look in between (seen under load) finds one of them, so look again until it is one way or the other.
        # Two nodes still there may also be about to go: only the same answer three times in a row counts.
        mine, looks = {"app-speaker", "app-mic"}, []

        def settled():
            seen = set(node_names(in_jail(sandbox, audio, ["/usr/bin/pw-dump"])))
            assert not [n for n in seen if n.startswith(("host-", "headset"))], seen  # at no point, not only at the end
            looks.append(seen & mine)
            return looks[-1] in (mine, set()) and looks[-3:] == [looks[-1]] * 3
        assert wait_for(settled, SETTLE, interval=0.5), looks
        host.pactl("load-module", "module-null-sink", "sink_name=headset")
        time.sleep(3)
        assert host.links() == ([], [])


@integration
def test_the_tunnel_does_not_reconnect_after_the_hosts_pulse_server_restarts(host):
    with private(host):
        assert wait_for(lambda: any(s.get("device") == "host-mic" for s in host.streams("source-output")), SETTLE)
        old = next(p for p in host.procs if Path(f"/proc/{p.pid}/comm").read_text(errors="replace").strip() == "pipewire-pulse")
        old.terminate()
        old.wait(10)
        host.start("pipewire-pulse")
        assert wait_for(lambda: (host.rt / "pulse" / "native").is_socket(), 10)
        assert not wait_for(lambda: any(s.get("device") == "host-mic" for s in host.streams("source-output")), 10)  # the app's audio stays down


# -- a whole launch ---------------------------------------------------------------------------


@integration
def test_launch_runs_the_app_on_its_private_graph(sandbox, host, monkeypatch):
    perms = {"audio": True, "mic": True, "display": "none"}
    kw = build(sandbox, sandbox / "rt", **perms)
    (sandbox / "rt").mkdir(exist_ok=True)
    (kw["root"] / "AppRun").write_text(
        "#!/bin/sh\ntouch /home/app/recording\n/usr/bin/timeout -s INT 3 /usr/bin/pw-record --target app-mic /home/app/m.wav\n"
        "/usr/bin/pw-dump | /usr/bin/python3 -c \"import json,sys; print(sorted(o['info']['props']['node.name'] for o in json.load(sys.stdin) "
        "if o['type'].endswith('Node')))\" > /home/app/nodes.txt\n")
    (kw["root"] / "AppRun").chmod(0o755)
    m = Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, permissions=Permissions(**perms))
    monkeypatch.setattr(runner, "prepare", lambda *a, **k: (m, kw["root"], kw["home"], kw["etc_dir"]))
    said = []
    # The test host's own tone source is now and then silent for a second or more on a loaded machine (a plain recording from it,
    # with no appjail involved, shows it). So the same window is recorded from it directly, to tell that apart from a private
    # graph that does not carry the sound.
    reference = []

    def record_reference():
        if wait_for(lambda: (kw["home"] / "recording").exists(), 20):
            wav = sandbox / "reference.wav"
            subprocess.run(["timeout", "-s", "INT", "3", "pw-record", "--target", "host-mic", str(wav)], env=host.env, capture_output=True)
            data = wav.read_bytes() if wav.exists() else b""
            assert len(data) > 4096, "the reference recorder captured nothing"  # in this thread: `reference` then stays empty
            reference.append(peak(data))

    watcher = threading.Thread(target=record_reference)
    watcher.start()
    code = runner.launch("app", host_env=dict(host.env), say=said.append, warn=said.append, **COMPOSITOR)
    watcher.join()
    assert code == 0, "\n".join(said)
    assert not [line for line in said if "audio_mode" in line], said  # no fallback
    assert "app-mic" in (kw["home"] / "nodes.txt").read_text() and "host-" not in (kw["home"] / "nodes.txt").read_text()
    assert not list(host.rt.glob("appjail-audio-*"))  # the graph is gone with the run
    if peak((kw["home"] / "m.wav").read_bytes()) <= 1000:
        assert reference, "nothing was recorded from the host source: the app's silence cannot be explained"
        assert reference[0] <= 1000, f"the app recorded silence while the host source played (peak {reference})"
        pytest.skip("the test host's own source was silent in that window: nothing to compare the private graph with")


@integration
def test_a_launch_with_every_device_grant_behind_pasta(sandbox, host, monkeypatch):
    """audio with mic, camera, gpu, network, linger and userns at once: the private graph's sockets, the device nodes and
    pasta's namespace must all reach the jail, which is set up inside pasta's namespace."""
    if not shutil.which("pasta"):
        pytest.skip("needs passt")
    perms = {"audio": True, "mic": True, "camera": True, "gpu": True, "network": True, "linger": True, "userns": True,
             "display": "none"}
    kw = build(sandbox, sandbox / "rt", **perms)
    (sandbox / "rt").mkdir(exist_ok=True)
    (kw["root"] / "AppRun").write_text(
        "#!/bin/sh\n/usr/bin/python3 -c \"import json, os, socket; print(json.dumps({"
        "'rt': sorted(os.listdir(os.environ['XDG_RUNTIME_DIR'])), 'pulse': os.environ.get('PULSE_SERVER'), "
        "'dev': sorted(os.listdir('/dev')), 'ifaces': sorted(n for _, n in socket.if_nameindex())}))\" > /home/app/facts.json\n"
        "/usr/bin/pw-dump | /usr/bin/python3 -c \"import json,sys; print(sorted(o['info']['props']['node.name'] for o in json.load(sys.stdin) "
        "if o['type'].endswith('Node')))\" > /home/app/nodes.txt\n")
    (kw["root"] / "AppRun").chmod(0o755)
    m = Manifest("app", "github:o/a", "v1", "a" * 64, 3, "2026-01-01T00:00:00Z", asset_pattern="*.AppImage", owner_id=1, permissions=Permissions(**perms))
    monkeypatch.setattr(runner, "prepare", lambda *a, **k: (m, kw["root"], kw["home"], kw["etc_dir"]))
    said = []
    code = runner.launch("app", host_env=dict(host.env), say=said.append, warn=said.append, **COMPOSITOR)
    assert code == 0, "\n".join(said)
    assert not [line for line in said if "audio_mode" in line], said  # the private graph, no fallback
    facts = json.loads((kw["home"] / "facts.json").read_text())
    assert {"pipewire-0", "pulse"} <= set(facts["rt"]) and facts["pulse"], facts
    assert "app-mic" in (kw["home"] / "nodes.txt").read_text()
    assert len(facts["ifaces"]) > 1, facts  # pasta's interface besides lo
    if os.path.isdir("/dev/dri"):
        assert "dri" in facts["dev"], facts
    if runtimejail._capture_nodes():
        assert any(d.startswith("video") for d in facts["dev"]), facts
    assert not list(host.rt.glob("appjail-audio-*"))
