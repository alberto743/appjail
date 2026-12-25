# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import contextlib
import io
import json
import os
import resource
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from appjail import cli, fetcher, jail
from appjail.errors import JailError

from .helpers import Script, integration, needs_pasta, pairs


@pytest.fixture
def stage():
    with tempfile.TemporaryDirectory() as d:
        yield d


@pytest.fixture
def args(stage):
    return jail.download_args(stage, ["/usr/bin/python3", "-I", "/fetcher.py", "u", "o", "1"])


# -- download jail arguments -------------------------------------------------------------


def test_isolation_flags(args):
    for flag in ("--unshare-all", "--share-net", "--die-with-parent", "--new-session", "--clearenv"):
        assert flag in args
    assert args[args.index("--cap-drop") + 1] == "ALL"
    assert args.index("--unshare-all") < args.index("--share-net")


def test_root_is_remounted_read_only_after_all_mounts(args):
    i = args.index("--remount-ro")
    assert args[i + 1] == "/"
    assert [x for x in args[i + 2:] if x.startswith("--")][:2] == ["--chdir", "--"]


def test_only_stage_is_writable(args, stage):
    assert pairs(args, "--bind") == [(stage, "/stage")]
    assert pairs(args, "--dev-bind") == []


def test_no_home_or_runtime_dir_exposed(args, stage):
    home = str(Path.home())
    runtime = os.environ.get("XDG_RUNTIME_DIR", "/run/user")
    for a in args:
        assert not (a.startswith(home) and a not in (stage, str(jail.FETCHER)) and not a.endswith("resolv.conf.pasta")), a
        assert not a.startswith(runtime), a


def test_command_after_separator(args):
    i = args.index("--")
    assert args[i + 1] == "/usr/bin/python3"
    assert "/fetcher.py" in args


def test_env_whitelist(args):
    names = {args[i + 1] for i, x in enumerate(args) if x == "--setenv"}
    assert names == set(jail.SAFE_ENV)


# -- fetcher policy -----------------------------------------------------------------------


@pytest.mark.parametrize("url", [
    "https://github.com/o/r/releases/download/v1/a.AppImage",
    "https://objects.githubusercontent.com/x",
    "https://release-assets.githubusercontent.com/y",
])
def test_fetcher_allows_github_hosts(url):
    assert fetcher.allowed(url)


@pytest.mark.parametrize("url", [
    "http://github.com/o/r", "https://evil.example/", "https://github.com.evil.example/",
    "https://notgithub.com/", "https://user@github.com/", "https://github.com:8443/",
    "https://evilgithubusercontent.com/", "file:///etc/passwd", "ftp://github.com/x",
])
def test_fetcher_refuses_other_urls(url):
    assert not fetcher.allowed(url)


def test_fetcher_main_refuses_bad_url_without_network():
    with contextlib.redirect_stderr(io.StringIO()):
        assert fetcher.main(["f", "http://github.com/x", "/nonexistent/out", "1"]) == 2
        assert fetcher.main(["f"]) == 2


# -- real bwrap (guest only) --------------------------------------------------------------

CODE = r'''
import json, os, time, urllib.request
def can_write(p):
    try:
        open(p, "w").close(); os.unlink(p); return True
    except OSError:
        return False
caps = [l for l in open("/proc/self/status") if l.startswith("CapEff")][0].split()[1]
for attempt in range(3):  # a real request: one slow moment on the network must not fail an isolation test
    try:
        status = urllib.request.urlopen("https://api.github.com/rate_limit", timeout=10).status
        break
    except Exception as e:
        status = repr(e)
        time.sleep(2)
print(json.dumps({
    "env": sorted(os.environ), "pid": os.getpid(), "caps": caps, "net": status,
    "home_exists": os.path.exists("/home"), "host_marker": os.path.exists("/tmp/host-marker"),
    "write_stage": can_write("/stage/x"), "write_root": can_write("/x"), "write_usr": can_write("/usr/x"),
    "write_tmp": can_write("/tmp/x"), "run_user": os.path.exists("/run/user"),
}))
'''


@integration
def test_download_jail_properties(stage):
    marker = Path("/tmp/host-marker")
    marker.write_text("x")
    try:
        proc = jail.run(jail.download_args(stage, ["/usr/bin/python3", "-I", "-c", CODE]), timeout=120)
    finally:
        marker.unlink()
    assert proc.returncode == 0, proc.stderr
    r = json.loads(proc.stdout)
    assert r["net"] == 200
    assert r["caps"] == "0000000000000000"
    assert r["pid"] < 10
    assert set(r["env"]) - {"PWD"} == set(jail.SAFE_ENV)
    assert not (r["home_exists"] or r["host_marker"] or r["run_user"])
    assert r["write_stage"] and r["write_tmp"]
    assert not (r["write_root"] or r["write_usr"])


# -- private network namespace via pasta -----------------------------------------------------

def test_the_trust_store_of_every_supported_system_is_bound_when_present(monkeypatch):
    links = {"/etc/ssl/certs": "../pki/tls/certs"}  # Fedora: /etc/ssl/certs is a link into /etc/pki
    present = {"/etc/pki/ca-trust", "/etc/pki/tls/certs", "/etc/ssl/certs", "/etc/ssl/private", "/etc/pki/tls/private"}
    monkeypatch.setattr(jail.os.path, "exists", lambda p: p in present)
    monkeypatch.setattr(jail.os.path, "islink", lambda p: p in links)
    monkeypatch.setattr(jail.os, "readlink", links.__getitem__)
    monkeypatch.setattr(jail, "find_pasta", lambda: None)
    args = jail.etc_args()
    triples = [tuple(args[i:i + 3]) for i in range(len(args) - 2)]
    assert ("--ro-bind", "/etc/pki/ca-trust", "/etc/pki/ca-trust") in triples
    assert ("--symlink", "../pki/tls/certs", "/etc/ssl/certs") in triples
    assert "/etc/ca-certificates" not in args
    assert not any("private" in a or a in ("/etc/ssl", "/etc/pki") for a in args)  # the keys stay outside


@integration
def test_a_helper_jail_reads_the_trust_store_and_not_the_private_keys():
    """Run on each guest: the CA bundle the system's OpenSSL uses is readable, the key folders are absent."""
    # every file of the default locations OpenSSL names, loaded one by one (a directory's certificates are otherwise
    # only loaded when a peer needs them, so get_ca_certs() of a default context lists none on Fedora)
    script = ("import os, ssl\n"
              "p = ssl.get_default_verify_paths()\n"
              "d = p.openssl_capath\n"
              "files = [p.openssl_cafile] + ([os.path.join(d, n) for n in os.listdir(d)] if os.path.isdir(d) else [])\n"
              "ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)\n"
              "for f in files:\n"
              "    try:\n"
              "        ctx.load_verify_locations(cafile=f)\n"
              "    except (OSError, ssl.SSLError):\n"
              "        pass\n"
              "print(len(ctx.get_ca_certs()), any(os.path.exists(k) for k in ('/etc/ssl/private', '/etc/pki/tls/private')))")
    argv = (["bwrap"] + jail.common_args() + jail.etc_args()
            + ["--", "/usr/bin/python3", "-I", "-c", script])
    r = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    count, keys = r.stdout.split()
    assert r.returncode == 0 and int(count) > 0 and keys == "False", r.stderr


def test_net_wrap_prefixes_pasta_without_forwarding(monkeypatch):
    monkeypatch.setattr(jail, "find_pasta", lambda: "/usr/bin/pasta")
    argv = ["/usr/bin/bwrap", "--share-net", "--", "true"]
    out = jail.net_wrap(argv)
    assert out[0] == "/usr/bin/pasta" and out[-len(argv):] == argv and out[-len(argv) - 1] == "--"
    for flag in ("--no-map-gw", "--config-net"):
        assert flag in out
    for opt in ("-t", "-u", "-T", "-U"):  # no port forwarding in either direction
        assert out[out.index(opt) + 1] == "none"


def test_net_wrap_without_pasta_refuses_a_helper_jail(monkeypatch):
    """A download, attestation or catalog jail would otherwise share the host network, localhost services included."""
    monkeypatch.setattr(jail, "find_pasta", lambda: None)
    monkeypatch.delenv(jail.ALLOW_HOST_NETWORK, raising=False)
    with pytest.raises(JailError, match=r"passt.*APPJAIL_ALLOW_HOST_NETWORK"):
        jail.net_wrap(["bwrap", "--share-net"])


@pytest.mark.parametrize("value", ["", "0", "no", "yes", "true"])
def test_only_one_means_yes_for_the_host_network_opt_out(monkeypatch, value):
    monkeypatch.setattr(jail, "find_pasta", lambda: None)
    monkeypatch.setenv(jail.ALLOW_HOST_NETWORK, value)
    with pytest.raises(JailError):
        jail.net_wrap(["bwrap", "--share-net"])


def test_the_opt_out_keeps_the_command_and_warns_once(monkeypatch, capsys):
    monkeypatch.setattr(jail, "find_pasta", lambda: None)
    monkeypatch.setattr(jail, "_warned_no_pasta", False)
    monkeypatch.setenv(jail.ALLOW_HOST_NETWORK, "1")
    argv = ["bwrap", "--share-net"]
    assert jail.net_wrap(argv) == argv and jail.net_wrap(argv) == argv
    assert capsys.readouterr().err.count("pasta") == 1


def test_an_app_jail_is_refused_without_pasta_even_with_the_opt_out(monkeypatch):
    """The opt-out is for helper jails; an app with `network` still needs pasta or network_host."""
    monkeypatch.setattr(jail, "find_pasta", lambda: None)
    monkeypatch.setenv(jail.ALLOW_HOST_NETWORK, "1")
    with pytest.raises(jail.RunError, match="passt"):
        jail.net_wrap(["bwrap", "--share-net"], required=True)


def test_the_no_pasta_warning_reaches_the_console_of_each_command(monkeypatch):
    """A window has no terminal: a warning printed to stderr would never be seen there."""
    monkeypatch.setattr(jail, "find_pasta", lambda: None)
    monkeypatch.setenv(jail.ALLOW_HOST_NETWORK, "1")
    monkeypatch.setitem(cli.COMMANDS, "list", lambda *a: jail.net_wrap(["bwrap"]) and jail.net_wrap(["bwrap"]) and 0)
    for _ in range(2):
        console = Script()
        assert cli.main(["list"], console=console) == 0
        assert [line for line in console.lines if "pasta" in line] == [f"! warning: {jail.NO_PASTA}"]


def test_run_wraps_only_jails_with_a_network(monkeypatch):
    seen = []
    monkeypatch.setattr(jail, "supervise", lambda argv, **kw: seen.append(argv))
    monkeypatch.setattr(jail, "find_bwrap", lambda: "bwrap")
    monkeypatch.setattr(jail, "find_pasta", lambda: "pasta")
    jail.run(["--share-net", "--", "x"])
    jail.run(["--unshare-all", "--", "x"])
    assert seen[0][0] == "pasta" and seen[1][0] == "bwrap"


PROBE = r'''
import socket, sys, time, urllib.request
def reach(host, port):
    try:
        socket.create_connection((host, port), timeout=3).close(); return True
    except OSError:
        return False
if len(sys.argv) > 3:
    for attempt in range(3):  # a real request: one slow moment on the network must not fail an isolation test
        try:
            urllib.request.urlopen("https://api.github.com/rate_limit", timeout=10).close()  # DNS and TLS still work through pasta; not counted against the limit
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2)
print(reach("127.0.0.1", int(sys.argv[1])), reach(sys.argv[2], int(sys.argv[1])))
'''


@integration
@needs_pasta
def test_network_jail_cannot_reach_host_loopback_or_host_addresses(stage):
    import socket
    srv = socket.socket()
    srv.bind(("0.0.0.0", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # no packet is sent: this only picks the host's outbound address
        own = s.getsockname()[0]
        s.close()
        Path(stage, "probe.py").write_text(PROBE)
        args = jail.download_args(stage, ["/usr/bin/python3", "-I", "/stage/probe.py", str(port), own, "dns"])
        assert jail.net_wrap([jail.find_bwrap(), *args])[0] == jail.find_pasta()
        proc = jail.run(args, timeout=60)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.split() == ["False", "False"]
        # control: the same probe in a jail that shares the host network does reach the listener
        shared = jail.supervise([jail.find_bwrap(), *args[:-1]], timeout=60)
        assert shared.stdout.split() == ["True", "True"], shared.stderr
    finally:
        srv.close()


def test_url_downloads_pass_the_private_redirect_switch_to_the_fetcher(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(jail, "_fetcher_json", lambda args, stage: calls.append(args) or {"size": 1, "status": "no-range"})
    jail.download_url("https://e.test/a", tmp_path, "f", 10)
    jail.download_url("https://e.test/a", tmp_path, "f", 10, private_redirects=True)
    jail.check_url("https://e.test/a", tmp_path, private_redirects=True)
    assert calls[0][:2] == ["--any", "https://e.test/a"]
    assert calls[1][:3] == ["--any", "--allow-private-redirects", "https://e.test/a"]
    assert calls[2][:3] == ["--check", "--allow-private-redirects", "https://e.test/a"]


@pytest.mark.parametrize("text,expected", [
    ("bubblewrap 0.11.0\n", (0, 11, 0)),
    ("bubblewrap 0.10.0", (0, 10, 0)),
    ("bubblewrap 0.9", (0, 9, 0)),
    ("bwrap 1.2.3-rc1", (1, 2, 3)),
    ("nonsense", None),
    ("", None),
])
def test_bwrap_version_is_parsed(text, expected):
    assert jail.parse_bwrap_version(text) == expected


def _fake_bwrap(monkeypatch, output):
    jail.find_bwrap.cache_clear()
    monkeypatch.setattr(jail.shutil, "which", lambda name: "/usr/bin/bwrap")
    monkeypatch.setattr(jail.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=output, stderr=""))


def test_old_bwrap_is_refused_with_the_needed_version(monkeypatch):
    _fake_bwrap(monkeypatch, "bubblewrap 0.9.0\n")
    with pytest.raises(JailError, match=r"0\.9\.0.*0\.10"):
        jail.find_bwrap()
    jail.find_bwrap.cache_clear()


def test_unreadable_bwrap_version_is_refused(monkeypatch):
    _fake_bwrap(monkeypatch, "who knows\n")
    with pytest.raises(JailError, match="version"):
        jail.find_bwrap()
    jail.find_bwrap.cache_clear()


def test_new_enough_bwrap_is_accepted(monkeypatch):
    _fake_bwrap(monkeypatch, "bubblewrap 0.10.0\n")
    assert jail.find_bwrap() == "/usr/bin/bwrap"
    jail.find_bwrap.cache_clear()


@pytest.mark.parametrize("limit", [100, None])
def test_a_supervised_group_is_signaled_only_while_its_leader_is_not_reaped(monkeypatch, limit):
    """A refusal can come after the command ended; once it is reaped its number can be another process's."""
    seen, killpg = [], os.killpg

    def spy(pgid, signum):
        seen.append(signum)
        os.waitid(os.P_PID, pgid, os.WEXITED | os.WNOWAIT | os.WNOHANG)  # raises ChildProcessError once reaped
        killpg(pgid, signum)
    monkeypatch.setattr(os, "killpg", spy)
    argv = [sys.executable, "-c", "print('x' * 1000)"]
    if limit is None:
        assert jail.supervise(argv).returncode == 0 and seen == []
        return
    monkeypatch.setattr(jail, "tree_usage", lambda _d: (0, 0))
    with pytest.raises(jail.OutputTooLarge):
        jail.supervise(argv, max_output=limit)
    assert seen == [signal.SIGKILL]


def test_a_descriptor_past_the_limit_of_select_can_be_waited_for():
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < 1100:
        pytest.skip("the hard limit of open files is too low")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, 1100), hard))
    held = []
    try:
        while not held or held[-1] < 1024:
            held.append(os.open("/dev/null", os.O_RDONLY | os.O_CLOEXEC))
        done = jail.supervise([sys.executable, "-c", "print('ok')"])
        assert done.returncode == 0 and done.stdout == "ok\n"
    finally:
        for fd in held:
            os.close(fd)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
