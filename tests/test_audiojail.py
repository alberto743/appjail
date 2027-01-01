# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The private audio graph without a PipeWire: configuration, jail arguments, availability, the resolver and the runner's use of it."""

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

import pytest

from appjail import audiojail, audiomode, jail, runner, store
from appjail.errors import JailError
from appjail.manifest import Permissions

from .helpers import COMPOSITOR, Extractor, install, integration, pairs


def have(*tools):
    return lambda name: f"/usr/bin/{name}" if name in tools else None


ALL = ("pipewire", "wireplumber", "pipewire-pulse", "pw-dump")


@pytest.fixture
def pulse_socket(tmp_path):
    path = tmp_path / "native"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(path))
    yield str(path)
    s.close()


@pytest.fixture
def module_dir(tmp_path):
    d = tmp_path / "mods"
    d.mkdir()
    (d / "libpipewire-module-pulse-tunnel.so").write_text("")
    return str(d)


# -- availability ---------------------------------------------------------------------------


def test_available_when_everything_is_there(pulse_socket, module_dir):
    assert audiojail.availability(pulse_socket, have(*ALL), [module_dir]) == (True, "")


@pytest.mark.parametrize("missing", ALL)
def test_each_missing_tool_has_its_own_reason(missing, pulse_socket, module_dir):
    ok, why = audiojail.availability(pulse_socket, have(*[t for t in ALL if t != missing]), [module_dir])
    assert not ok and missing in why


def test_a_tool_outside_the_system_directories_is_not_usable(pulse_socket, module_dir):
    ok, why = audiojail.availability(pulse_socket, lambda name: f"/opt/pw/bin/{name}", [module_dir])
    assert not ok and "/usr" in why


def test_the_tunnel_module_and_the_host_pulse_socket_are_needed(tmp_path, pulse_socket, module_dir):
    assert "pulse-tunnel" in audiojail.availability(pulse_socket, have(*ALL), [str(tmp_path)])[1]
    assert "Pulse socket" in audiojail.availability(str(tmp_path / "none"), have(*ALL), [module_dir])[1]
    assert "Pulse socket" in audiojail.availability(None, have(*ALL), [module_dir])[1]


# -- configuration and jail ----------------------------------------------------------------


@pytest.mark.parametrize("layout", ["lib/x86_64-linux-gnu/pipewire-0.3", "lib/pipewire-0.3", "lib64/pipewire-0.3"])
def test_the_modules_are_found_where_each_distribution_puts_them(tmp_path, layout):
    (tmp_path / layout).mkdir(parents=True)
    assert audiojail.find_module_dirs(tmp_path) == [tmp_path / layout]
    assert audiojail.find_module_dirs(tmp_path / "elsewhere") == []


def test_the_graph_has_a_sink_and_a_source_only_with_mic():
    assert "tunnel.mode = sink" in audiojail.pipewire_conf(False) and "tunnel.mode = source" not in audiojail.pipewire_conf(False)
    both = audiojail.pipewire_conf(True)
    assert "tunnel.mode = sink" in both and "tunnel.mode = source" in both
    assert f"unix:{audiojail.HOST_PULSE}" in both and "pulse.device" not in both  # the host's defaults at connection time


def test_wireplumber_has_no_hardware_monitors():
    for monitor in ("audio", "video-capture", "bluetooth"):
        assert f"hardware.{monitor} = disabled" in audiojail.WIREPLUMBER_CONF


@pytest.mark.parametrize("name, host", [("lagrange", "lagrange"), ("My_App.v2", "my-app-v2"), ("a" * 80, "a" * 63), ("..", "app")])
def test_the_hostname_carries_the_app_name(name, host):
    assert audiojail.hostname_for(name) == host


def test_the_daemons_jail_has_no_network_and_only_what_it_needs(tmp_path):
    args = audiojail.daemon_args(tmp_path / "rt", tmp_path / "cfg", tmp_path / "passwd", tmp_path / "native", ["/bin/true"], "notes")
    assert "--unshare-all" in args and "--share-net" not in args and "--die-with-parent" in args
    assert args[args.index("--cap-drop") + 1] == "ALL"
    assert args[args.index("--hostname") + 1] == "notes"
    assert (str(tmp_path / "rt"), audiojail.RUNTIME) in pairs(args, "--bind")
    assert {dest for _, dest in pairs(args, "--ro-bind")} >= {audiojail.CONFIG, "/etc/passwd", audiojail.HOST_PULSE}
    assert args[-1] == "/bin/true" and args[args.index("--remount-ro") + 1] == "/"
    assert "--seccomp" not in args  # only when the caller has the filter open
    filtered = audiojail.daemon_args(tmp_path / "rt", tmp_path / "cfg", tmp_path / "passwd", tmp_path / "native", ["/bin/true"], "notes", 7)
    assert filtered[:2] == ["--seccomp", "7"] and "--disable-userns" in filtered


def test_the_private_pulse_server_refuses_modules_from_its_clients():
    """The app is a Pulse client of pipewire-pulse: a module-tunnel-source it loaded would open the host microphone."""
    assert "pulse.allow-module-loading = false" in audiojail.PULSE_CONF


# -- reading the graph ---------------------------------------------------------------------


def dump(nodes, wireplumber=True):
    objects = [{"type": "PipeWire:Interface:Node", "info": {"props": {"node.name": n}}} for n in nodes]
    if wireplumber:
        objects.append({"type": "PipeWire:Interface:Client", "info": {"props": {"application.name": "WirePlumber"}}})
    return json.dumps(objects)


def test_graph_nodes_are_read_from_a_dump():
    assert audiojail.graph_nodes(dump(["app-speaker", "Dummy-Driver"])) == (["app-speaker", "Dummy-Driver"], True)
    assert audiojail.graph_nodes(dump(["x"], wireplumber=False)) == (["x"], False)
    for junk in ("", "not json", "[1, 2]", '{"a": 1}'):
        assert audiojail.graph_nodes(junk) == ([], False)


def test_only_the_expected_nodes_are_allowed():
    assert audiojail.unexpected(["Dummy-Driver", "Freewheel-Driver", "app-speaker"], mic=False) == []
    assert audiojail.unexpected(["app-speaker", "app-mic"], mic=True) == []
    assert audiojail.unexpected(["app-speaker", "app-mic"], mic=False) == ["app-mic"]
    assert audiojail.unexpected(["app-speaker", "v4l2_input.platform-x.0"], mic=True) == ["v4l2_input.platform-x.0"]


def test_daemons_that_exit_are_unavailable_and_leave_nothing(tmp_path, monkeypatch):
    audio = audiojail.PrivateAudio("app", False, "/nonexistent", tmp_path, 1000, 1000, timeout=5)
    monkeypatch.setattr(audio, "_jail_argv", lambda command, config, passwd, fd=None: ["/bin/true"])
    with pytest.raises(audiojail.AudioUnavailable, match="exited"), audio:
        pytest.fail("must not get here")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("error", [OSError(2, "No such file or directory"), audiojail.JailError("bwrap is not installed")])
def test_daemons_that_cannot_start_are_unavailable_like_ones_that_exit(tmp_path, monkeypatch, error):
    """The caller falls back on AudioUnavailable (no audio, or the approved Pulse socket): a failed start too."""
    audio = audiojail.PrivateAudio("app", False, "/nonexistent", tmp_path, 1000, 1000, timeout=5)

    def cannot(command, config, passwd, fd=None):
        raise error
    monkeypatch.setattr(audio, "_jail_argv", cannot)
    with pytest.raises(audiojail.AudioUnavailable, match="could not start"), audio:
        pytest.fail("must not get here")
    assert list(tmp_path.iterdir()) == []


# -- start-up against a fake graph --------------------------------------------------------


class Sock:
    def is_socket(self):
        return True


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """A PrivateAudio whose daemons are `sleep` and whose look at the graph (pw-dump in a jail) is a script of answers."""
    audio = audiojail.PrivateAudio("app", False, "/x", tmp_path, 1000, 1000, timeout=2)
    monkeypatch.setattr(audio, "_write_config", lambda: (tmp_path, tmp_path))
    monkeypatch.setattr(audio, "_jail_argv", lambda *a: ["sh", "-c", "echo daemon-says-boom >&2; sleep 30"])
    monkeypatch.setattr(audiojail.PrivateAudio, "pipewire_socket", property(lambda self: Sock()))
    monkeypatch.setattr(audiojail.PrivateAudio, "pulse_socket", property(lambda self: Sock()))
    monkeypatch.setattr(audiojail, "SETTLE", 0)
    answers = []

    def supervise(argv, **kw):
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(argv, 0, answer, "")

    monkeypatch.setattr(jail, "supervise", supervise)
    audio.answers = answers
    return audio


GOOD = dump(["Dummy-Driver", "Freewheel-Driver", "app-speaker"])


def test_a_clean_graph_is_accepted(fake):
    fake.answers.append(GOOD)
    with fake as audio:
        assert audio is fake


def test_a_look_that_times_out_is_not_ready_yet_and_not_an_exception(fake):
    fake.answers.append(JailError("jailed command aborted: timed out"))
    with pytest.raises(audiojail.AudioUnavailable, match="did not come up in time") as failure, fake:
        pytest.fail("must not get here")
    assert "the daemons said: daemon-says-boom" in str(failure.value)  # and the reason is in the message
    assert list(fake.base.parent.glob("appjail-audio-*")) == []


def test_the_graph_comes_up_after_a_slow_first_look(fake):
    fake.answers.extend([JailError("jailed command aborted: timed out"), GOOD])
    with fake:
        pass


def test_an_unreadable_final_look_is_not_a_clean_one(fake):
    fake.answers.extend([GOOD, "not json"])  # ready, then nothing can be read at the check
    with pytest.raises(audiojail.AudioUnavailable, match="could not be checked"), fake:
        pytest.fail("a graph that was not checked must not be handed to an app")


def test_a_pulse_socket_gone_by_the_final_look_is_refused(fake, monkeypatch):
    """The graph can keep its nodes after pipewire-pulse went: the app would get a socket path that is not there."""
    looks = []

    class Gone:
        def is_socket(self):
            return not looks  # there for the first look, gone by the last

    monkeypatch.setattr(audiojail.PrivateAudio, "pulse_socket", property(lambda self: Gone()))
    real = audiojail.PrivateAudio._wait_until_up

    def first_look(self, *a):
        real(self, *a)
        looks.append(1)
    monkeypatch.setattr(audiojail.PrivateAudio, "_wait_until_up", first_look)
    fake.answers.append(GOOD)
    with pytest.raises(audiojail.AudioUnavailable, match="lost their sockets"), fake:
        pytest.fail("a graph without its Pulse socket must not be handed to an app")


def test_the_tools_are_looked_for_where_the_jail_finds_them(pulse_socket, module_dir, monkeypatch):
    """A wireplumber only in /usr/local/bin is under /usr, but the jail's PATH would never find it."""
    def which(tool, path=None):
        return "/usr/local/bin/" + tool if path is None and tool == "wireplumber" else (
            None if tool == "wireplumber" else f"/usr/bin/{tool}")
    monkeypatch.setattr(audiojail.shutil, "which", which)
    ok, why = audiojail.availability(pulse_socket, module_dirs=[module_dir])
    assert not ok and "wireplumber is not installed" in why and "/usr/bin or /bin" in why


def test_wireplumber_gone_by_the_final_look_is_not_a_clean_graph(fake):
    fake.answers.extend([GOOD, dump(["Dummy-Driver", "Freewheel-Driver", "app-speaker"], wireplumber=False)])
    with pytest.raises(audiojail.AudioUnavailable, match="could not be checked"), fake:
        pytest.fail("a graph whose session manager went must not be handed to an app")


def test_a_stray_node_at_the_final_look_is_refused(fake):
    fake.answers.extend([GOOD, dump(["app-speaker", "v4l2_input.platform-x.0"])])
    with pytest.raises(audiojail.AudioUnavailable, match="v4l2_input"), fake:
        pytest.fail("must not get here")


# -- the resolver --------------------------------------------------------------------------


def test_no_audio_means_no_backend_and_no_note():
    assert audiomode.resolve(Permissions(), {}) == (None, None)


def test_pulse_mode_is_the_pulse_socket_without_a_note(pulse_socket):
    env = {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))}
    perms = Permissions(audio=True, audio_mode="pulse")
    assert audiomode.resolve(perms, env, server=lambda path: "pipewire-pulse") == ("pulse", None)


def test_pulse_mode_without_a_pulse_socket_says_there_is_no_audio():
    backend, note = audiomode.resolve(Permissions(audio=True, audio_mode="pulse"), {})
    assert backend is None and "the host has no Pulse socket, so this app gets no audio" in note


def test_a_socket_name_that_is_not_utf8_does_not_stop_the_lookup(tmp_path):
    table = tmp_path / "unix"
    table.write_bytes(b"Num RefCount Protocol Flags Type St Inode Path\n"
                      b"0: 00000002 00000000 00010000 0001 01 11 /tmp/\xff\xfe-other\n")
    assert audiomode.host_server(str(tmp_path / "absent"), proc=str(tmp_path), unix_table=str(table)) is None


def test_pipewire_mode_is_used_when_it_is_available(pulse_socket):
    env = {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))}
    assert audiomode.resolve(Permissions(audio=True), env, availability=lambda s: (True, "")) == ("pipewire", None)


def socket_dir(pulse_socket):
    """A runtime directory whose pulse/native is the given socket."""
    from pathlib import Path
    rt = Path(pulse_socket).parent / "rt"
    (rt / "pulse").mkdir(parents=True, exist_ok=True)
    link = rt / "pulse" / "native"
    if not link.exists():
        link.symlink_to(pulse_socket)
    return rt


def unavailable(perms, env):
    return audiomode.resolve(perms, env, availability=lambda s: (False, "wireplumber is not installed"))


def test_without_mic_a_graph_that_is_not_available_means_no_audio_even_with_a_pulse_socket(pulse_socket):
    backend, note = unavailable(Permissions(audio=True), {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))})
    assert backend is None and "wireplumber is not installed" in note and "no audio" in note and "not granted" in note


def test_with_mic_a_graph_that_is_not_available_falls_back_to_the_pulse_socket_and_warns(pulse_socket):
    backend, note = unavailable(Permissions(audio=True, mic=True), {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))})
    assert backend == "pulse" and "wireplumber is not installed" in note and "record from the microphone" in note


def fake_proc(tmp_path, socket_path, holders):
    """A /proc with one listening socket (inode 999) held by the given process names, and its /proc/net/unix."""
    proc = tmp_path / "proc"
    for pid, comm in enumerate(holders, 100):
        fds = proc / str(pid) / "fd"
        fds.mkdir(parents=True)
        (fds / "5").symlink_to("socket:[999]")
        (proc / str(pid) / "comm").write_text(comm + "\n")
    table = tmp_path / "unix"
    table.write_text("Num       RefCount Protocol Flags    Type St Inode Path\n"
                     f"0000000000000000: 00000002 00000000 00010000 0001 01 999 {socket_path}\n")
    return {"proc": str(proc), "unix_table": str(table), "wait": 0}


def test_the_server_behind_a_socket_is_found_by_its_inode_and_systemd_does_not_count(pulse_socket, tmp_path):
    assert audiomode.host_server(pulse_socket, **fake_proc(tmp_path, pulse_socket, ["systemd", "pulseaudio"])) == "pulseaudio"
    assert audiomode.host_server(pulse_socket, **fake_proc(tmp_path / "b", pulse_socket, ["pipewire-pulse"])) == "pipewire-pulse"


def test_an_fd_that_vanishes_during_the_scan_does_not_hide_its_process(pulse_socket, tmp_path):
    """A busy server closes fds while they are listed, and the scanning process lists its own fds with one that is
    closed before it is read: an fd that cannot be read is skipped, not the process that holds the socket."""
    kw = fake_proc(tmp_path, pulse_socket, ["pipewire-pulse"])
    (tmp_path / "proc/100/fd/3").write_text("")  # listed below the socket, unreadable as a link (readlink fails)
    assert audiomode.host_server(pulse_socket, **kw) == "pipewire-pulse"


def test_the_scanning_process_finds_its_own_socket_above_a_free_fd():
    """The real /proc: a socket with a high fd number, the lower numbers free (as after a long test run)."""
    import tempfile
    placeholders = [os.open(os.devnull, os.O_RDONLY) for _ in range(20)]
    base = Path(tempfile.mkdtemp(prefix="rt"))  # short: sun_path is limited
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(base / "s"))
            s.listen(1)
            for fd in placeholders:
                os.close(fd)
            placeholders = []
            assert audiomode.host_server(str(base / "s"), wait=0) == Path("/proc/self/comm").read_text(errors="surrogateescape").strip()
    finally:
        for fd in placeholders:
            os.close(fd)
        store.remove_tree(base)


def test_a_socket_held_only_by_systemd_has_no_known_server_yet(pulse_socket, tmp_path):
    assert audiomode.host_server(pulse_socket, **fake_proc(tmp_path, pulse_socket, ["systemd"])) is None


def test_a_socket_activated_server_is_awaited_after_the_connection_starts_it(tmp_path, monkeypatch):
    """Only systemd holds the socket until a client connects; then the server appears, and is named."""
    path = str(tmp_path / "act")
    real, looks = audiomode._holders, []

    def holders(inode, proc):
        looks.append(inode)
        return real(inode, proc) if len(looks) < 3 else {"pipewire-pulse"}
    monkeypatch.setattr(audiomode, "_holders", holders)
    with socket.socket(socket.AF_UNIX) as s:  # listening, as systemd's socket is: the connection succeeds
        s.bind(path)
        s.listen(1)
        kw = dict(fake_proc(tmp_path, path, ["systemd"]), wait=5)
        assert audiomode.host_server(path, **kw) == "pipewire-pulse"
    assert len(looks) == 3


def test_a_socket_nobody_listens_on_has_no_server(pulse_socket, tmp_path):
    assert audiomode.host_server(pulse_socket + "-other", **fake_proc(tmp_path, pulse_socket, ["pulseaudio"])) is None


def pulseaudio_host(name):
    return lambda path: name


def test_the_pulse_socket_of_pulseaudio_is_refused_in_pulse_mode(pulse_socket):
    env = {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))}
    perms = Permissions(audio=True, audio_mode="pulse")
    backend, note = audiomode.resolve(perms, env, server=pulseaudio_host("pulseaudio"))
    assert backend is None and "refused" in note and "PulseAudio" in note and "load its own code" in note
    assert audiomode.resolve(perms, env, server=pulseaudio_host("pipewire-pulse")) == ("pulse", None)


def test_a_pulse_socket_whose_server_cannot_be_told_is_refused_too(pulse_socket):
    """Nobody it can see listens: no server, one of another user, or appjail in another network namespace. It could be
    PulseAudio, so the socket is not given (docs/decisions/desktop/pulseaudio.md)."""
    env = {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))}
    backend, note = audiomode.resolve(Permissions(audio=True, audio_mode="pulse"), env, server=pulseaudio_host(None))
    assert backend is None and "cannot tell which program serves" in note and "no audio" in note
    assert audiomode.usable_pulse(env, pulseaudio_host(None)) == (None, audiomode.UNKNOWN_SERVER)


def test_no_pulse_socket_at_all_is_not_a_refusal():
    assert audiomode.usable_pulse({"XDG_RUNTIME_DIR": "/nonexistent"}, pulseaudio_host(None)) == (None, "")


def test_the_fallback_never_hands_over_a_socket_whose_server_cannot_be_told(pulse_socket):
    env = {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))}
    backend, note = audiomode.resolve(Permissions(audio=True, mic=True), env, availability=lambda s: (False, "wireplumber is not installed"),
                                      server=pulseaudio_host(None))
    assert backend is None and "cannot tell which program serves" in note and "no audio" in note


@integration
@pytest.mark.skipif(not shutil.which("unshare"), reason="needs unshare (util-linux)")
def test_from_another_network_namespace_the_server_cannot_be_told_and_the_socket_is_refused(pulse_socket):
    """Measured: in a container with its own network the socket still connects, but the socket table does not list it."""
    rt = socket_dir(pulse_socket)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from appjail import audiomode; "
            "print(audiomode.host_server(sys.argv[2], wait=0), audiomode.usable_pulse({'XDG_RUNTIME_DIR': sys.argv[3]})[0])")
    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
    here = subprocess.run([sys.executable, "-I", "-c", code, src, pulse_socket, str(rt)], capture_output=True, text=True)
    assert here.stdout.split()[1] != "None"  # the same socket, told apart in our own namespace
    other = subprocess.run(["unshare", "-rn", sys.executable, "-I", "-c", code, src, pulse_socket, str(rt)],
                           capture_output=True, text=True)
    assert other.returncode == 0, other.stderr
    assert other.stdout.split() == ["None", "None"]


def test_the_private_graph_is_still_used_on_a_pulseaudio_host(pulse_socket):
    env = {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))}
    assert audiomode.resolve(Permissions(audio=True, mic=True), env, availability=lambda s: (True, ""),
                             server=pulseaudio_host("pulseaudio")) == ("pipewire", None)


@pytest.mark.parametrize("mic", [False, True])
def test_the_fallback_never_hands_over_the_socket_of_pulseaudio(pulse_socket, mic):
    env = {"XDG_RUNTIME_DIR": str(socket_dir(pulse_socket))}
    backend, note = audiomode.resolve(Permissions(audio=True, mic=mic), env, availability=lambda s: (False, "wireplumber is not installed"),
                                      server=pulseaudio_host("pulseaudio"))
    assert backend is None and "wireplumber is not installed" in note and "PulseAudio" in note and "no audio" in note


def test_with_mic_and_no_host_socket_there_is_no_audio():
    backend, note = unavailable(Permissions(audio=True, mic=True), {"XDG_RUNTIME_DIR": "/nonexistent"})
    assert backend is None and "no Pulse socket" in note and "no audio" in note


@pytest.mark.parametrize("mic, has_pulse, backend", [(False, True, None), (False, False, None), (True, True, "pulse"), (True, False, None)])
def test_fallback_backend(mic, has_pulse, backend):
    assert audiomode.fallback(Permissions(audio=True, mic=mic), "x", has_pulse)[0] == backend


# -- the runner ----------------------------------------------------------------------------


class FakeAudio:
    started: ClassVar[list] = []

    def __init__(self, name, mic, host_pulse, host_runtime_dir, uid, gid):
        self.args = (name, mic, host_pulse)
        self.pipewire_socket, self.pulse_socket = store.data_dir() / "pw", store.data_dir() / "pulse"

    def __enter__(self):
        FakeAudio.started.append(self.args)
        return self

    def __exit__(self, *exc):
        FakeAudio.started.append("closed")


def launch(sandbox, runtime, perms, monkeypatch, said=None, **patches):
    install(sandbox, **perms)
    captured = []
    runner.launch("app", [], host_env={"XDG_RUNTIME_DIR": str(runtime), "WAYLAND_DISPLAY": "wayland-test"}, extract=Extractor(),
                  say=lambda *_: None, warn=(said if said is not None else []).append, runner=lambda argv: captured.append(argv) or 0,
                  **COMPOSITOR)
    return captured[0]


def test_the_app_gets_its_private_sockets_and_not_the_hosts(sandbox, runtime, monkeypatch):
    FakeAudio.started = []
    monkeypatch.setattr(audiojail, "PrivateAudio", FakeAudio)
    monkeypatch.setattr(audiomode, "resolve", lambda perms, env: ("pipewire", None))
    monkeypatch.setattr(audiomode, "host_pulse", lambda env: "/host/pulse")
    argv = launch(sandbox, runtime, {"audio": True, "mic": True, "display": "none"}, monkeypatch)
    rt = f"/run/user/{__import__('os').getuid()}"
    binds = pairs(argv, "--ro-bind")
    assert (str(store.data_dir() / "pw"), f"{rt}/pipewire-0") in binds and (str(store.data_dir() / "pulse"), f"{rt}/pulse/native") in binds
    assert FakeAudio.started == [("app", True, "/host/pulse"), "closed"]  # mic is passed on; the graph is closed with the run
    assert "PULSE_SERVER" in argv and f"unix:{rt}/pulse/native" in argv


class Broken(FakeAudio):
    def __enter__(self):
        raise audiojail.AudioUnavailable("the private audio daemons exited")


def host_pulse_bind(argv, runtime):
    return (str(runtime / "pulse" / "native"), f"/run/user/{__import__('os').getuid()}/pulse/native") in pairs(argv, "--ro-bind")


def test_a_graph_that_cannot_start_falls_back_to_the_pulse_socket_for_an_app_with_mic(sandbox, runtime, monkeypatch):
    monkeypatch.setattr(audiojail, "PrivateAudio", Broken)
    monkeypatch.setattr(audiomode, "resolve", lambda perms, env: ("pipewire", None))
    said = []
    argv = launch(sandbox, runtime, {"audio": True, "mic": True, "display": "none"}, monkeypatch, said)
    assert any("the private audio daemons exited" in line and "Pulse socket" in line for line in said)
    assert host_pulse_bind(argv, runtime) and "PULSE_SERVER" in argv


def test_a_graph_that_cannot_start_leaves_an_app_without_mic_with_no_audio_socket(sandbox, runtime, monkeypatch):
    monkeypatch.setattr(audiojail, "PrivateAudio", Broken)
    monkeypatch.setattr(audiomode, "resolve", lambda perms, env: ("pipewire", None))
    said = []
    argv = launch(sandbox, runtime, {"audio": True, "display": "none"}, monkeypatch, said)
    assert any("the private audio daemons exited" in line and "no audio" in line for line in said)
    assert not host_pulse_bind(argv, runtime)
    assert "PULSE_SERVER" not in argv and not any("pulse" in str(a) or "pipewire" in str(a) for a in argv)


def test_no_graph_and_no_host_audio_binds_nothing(sandbox, runtime):
    from appjail import runtimejail
    env = {}
    assert runtimejail._audio_args(str(runtime), "/run/user/1000", env, None, host_audio=False) == [] and not env
    assert runtimejail._audio_args(str(runtime), "/run/user/1000", env, None) != [] and "PULSE_SERVER" in env  # the default is unchanged


@pytest.mark.parametrize("perms, noisy", [({}, False), ({"audio": True, "audio_mode": "pulse"}, False), ({"audio": True}, True), ({"audio": True, "mic": True}, True)])
def test_launch_tells_only_when_the_requested_mode_is_not_what_it_gets(sandbox, runtime, monkeypatch, perms, noisy):
    monkeypatch.setattr(audiojail, "availability", lambda host_pulse: (False, "wireplumber is not installed"))
    said = []
    launch(sandbox, runtime, {**perms, "display": "none"}, monkeypatch, said)
    assert any("audio_mode pipewire is not available" in line for line in said) is noisy


# -- start order ---------------------------------------------------------------------------


def test_wireplumber_and_pulse_start_only_after_pipewire_answers(tmp_path):
    """WirePlumber connects once; started before PipeWire's socket exists it stays up unconnected for good (seen on a loaded
    guest). Stand-in daemons: pipewire is slow to open its socket, and the others record whether it was open when they began."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ready, seen = tmp_path / "ready", tmp_path / "seen"
    scripts = {
        "pipewire": f"sleep 1; touch {ready}; sleep 3",
        "pw-dump": f"test -e {ready}",
        "wireplumber": f"test -e {ready} && echo wireplumber-ok >> {seen} || echo wireplumber-EARLY >> {seen}",
        "pipewire-pulse": f"test -e {ready} && echo pulse-ok >> {seen} || echo pulse-EARLY >> {seen}",
    }
    for name, body in scripts.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o755)
    subprocess.run(["/bin/sh", "-c", audiojail.DAEMONS], env={"PATH": f"{bin_dir}:/usr/bin:/bin"}, timeout=20, check=True)
    assert sorted(seen.read_text().split()) == ["pulse-ok", "wireplumber-ok"]
