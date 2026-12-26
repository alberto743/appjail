# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

import errno
import json
import re
import struct
from pathlib import Path

import pytest

from appjail import jail, runtimejail, seccomp

from .helpers import build, integration, run_in_jail

# Debian and Ubuntu (linux-libc-dev) use a multiarch directory, Fedora (kernel-headers) the plain one.
HEADER = next((p for p in map(Path, ("/usr/include/x86_64-linux-gnu/asm/unistd_64.h", "/usr/include/asm/unistd_64.h")) if p.is_file()),
              Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h"))


@pytest.mark.skipif(not HEADER.is_file(), reason="needs the kernel headers (linux-libc-dev, kernel-headers) in the guest")
def test_syscall_table_matches_the_kernel_headers():
    numbers = dict(re.findall(r"#define __NR_(\w+)\s+(\d+)", HEADER.read_text()))
    wrong = {n: (v, numbers[n]) for n, v in seccomp.SYSCALLS.items() if n in numbers and str(v) != numbers[n]}
    assert not wrong
    # removed from current headers: only these may be missing
    assert {n for n in seccomp.SYSCALLS if n not in numbers} <= {"_sysctl", "create_module", "get_kernel_syms",
                                                                  "nfsservctl", "query_module", "uselib"}


def test_every_call_flatpak_blocks_is_denied():
    # flatpak-run.c setup_seccomp: syscall_blocklist and syscall_nondevel_blocklist (umount has no x86_64 number)
    flatpak = {"syslog", "uselib", "acct", "quotactl", "add_key", "keyctl", "request_key", "move_pages", "mbind",
               "get_mempolicy", "set_mempolicy", "migrate_pages", "unshare", "setns", "mount", "umount2",
               "pivot_root", "chroot", "clone", "ioctl", "clone3", "open_tree", "move_mount", "fsopen", "fsconfig",
               "fsmount", "fspick", "mount_setattr", "perf_event_open", "personality", "ptrace"}
    # read from the program that is loaded: the numbers it compares the call with, whatever list they come from
    checked = {k for code, _jt, jf, k in decode(seccomp.program(False)) if code == 0x15 and jf}
    assert {n for n in flatpak if seccomp.SYSCALLS[n] not in checked} == set()


def decode(prog):
    return [struct.unpack("HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]


@pytest.mark.parametrize("userns", [False, True])
def test_program_is_well_formed(userns):
    prog = decode(seccomp.program(userns))
    assert 0 < len(prog) < 4096 and prog[-1][0] == 0x06 and prog[-1][3] == seccomp.SECCOMP_RET_ALLOW
    for i, (code, jt, jf, k) in enumerate(prog):
        if code & 0x07 == 0x05 and code != 0x05:  # conditional jump: both targets inside the program
            assert i + 1 + jt < len(prog) and i + 1 + jf < len(prog)
        if code == 0x05:  # unconditional jump
            assert i + 1 + k < len(prog)


def test_userns_grant_removes_the_namespace_rules():
    assert len(seccomp.program(True)) < len(seccomp.program(False))


PROBE = """#!/usr/bin/python3
import ctypes, errno, json, os, subprocess, threading
libc = ctypes.CDLL(None, use_errno=True)

def sc(nr, *args):
    args = (list(args) + [0] * 6)[:6]
    ctypes.set_errno(0)
    r = libc.syscall(nr, *[ctypes.c_long(a) for a in args])
    return ctypes.get_errno() if r == -1 else 0

out = {}
out["tiocsti"] = sc(16, 0, 0x5412, 0)
out["bpf"] = sc(321, 0, 0, 0)
out["process_vm_readv"] = sc(310, 1, 0, 0, 0, 0, 0)
out["mount"] = sc(165, 0, 0, 0, 0, 0)
out["x32"] = sc(0x40000000 | 39)
out["clone3"] = sc(435, 0, 0)
try:
    os.unshare(os.CLONE_NEWUSER)
    out["newuser"] = 0
except OSError as e:
    out["newuser"] = e.errno
out["af_vsock"] = sc(41, 40, 1, 0)
out["af_alg"] = sc(41, 38, 5, 0)
out["af_packet"] = sc(41, 17, 3, 0)
out["socketpair_vsock"] = sc(53, 40, 1, 0, 0)
out["af_unix"] = sc(41, 1, 1, 0)
out["af_inet"] = sc(41, 2, 2, 0)
out["af_inet6"] = sc(41, 10, 2, 0)
out["af_netlink"] = sc(41, 16, 3, 0)
out["io_uring_setup"] = sc(425, 1, 0)
out["personality_no_aslr"] = sc(135, 0x0040000)
out["personality_query"] = sc(135, 0xFFFFFFFF)
out["getpid"] = sc(39)
t = []
th = threading.Thread(target=lambda: t.append(1)); th.start(); th.join()
out["thread"] = len(t)
out["exec"] = subprocess.run(["/usr/bin/true"]).returncode
print(json.dumps(out))
"""


def probe(sandbox, runtime, **perms):
    proc = run_in_jail(sandbox, runtime, script=PROBE, **perms)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@integration
def test_filter_denies_dangerous_calls_and_keeps_normal_ones(sandbox, runtime):
    r = probe(sandbox, runtime)
    assert r["tiocsti"] == errno.EPERM and r["bpf"] == errno.EPERM and r["process_vm_readv"] == errno.EPERM
    assert r["mount"] == errno.EPERM and r["x32"] == errno.EPERM
    assert r["clone3"] == errno.ENOSYS
    assert r["newuser"] != 0  # no nested user namespace without the grant
    assert r["getpid"] == 0 and r["thread"] == 1 and r["exec"] == 0
    assert_hardening(r)


def assert_hardening(r):
    """Socket families beyond unix/inet/netlink, io_uring and personality switches; the everyday ones still work."""
    assert {r[k] for k in ("af_vsock", "af_alg", "af_packet", "socketpair_vsock")} == {errno.EAFNOSUPPORT}
    assert (r["af_unix"], r["af_inet"], r["af_inet6"], r["af_netlink"]) == (0, 0, 0, 0)
    assert r["io_uring_setup"] == errno.ENOSYS
    assert r["personality_no_aslr"] == errno.EPERM and r["personality_query"] == 0


def test_socket_and_personality_rules_are_in_the_program():
    ks = {k for _, _, _, k in decode(seccomp.program(False))}
    assert {seccomp.SYSCALLS[n] for n in ("socket", "socketpair", "personality", *seccomp.IO_URING)} <= ks
    assert set(seccomp.SOCKET_FAMILIES) - {0} <= ks  # 0 doubles as an offset elsewhere


@integration
@pytest.mark.parametrize("network", [False, True])
def test_helper_jails_get_the_filter_and_no_nested_user_namespaces(sandbox, network):
    """Downloads, extraction, git, gh, icon conversion: the same filter (from a file behind pasta) and --disable-userns."""
    if network and not jail.find_pasta():
        pytest.skip("pasta not installed (package passt)")
    stage = sandbox / "stage"
    stage.mkdir()
    (stage / "probe.py").write_text(PROBE)
    command = ["/usr/bin/python3", "-I", "/stage/probe.py"]
    args = (jail.download_args(stage, command) if network
            else jail.common_args() + ["--bind", str(stage), "/stage", "--remount-ro", "/", "--", *command])
    proc = jail.run(args, timeout=60)
    assert proc.returncode == 0, proc.stderr
    r = json.loads(proc.stdout.strip().splitlines()[-1])
    assert r["tiocsti"] == errno.EPERM and r["bpf"] == errno.EPERM and r["mount"] == errno.EPERM
    assert r["newuser"] != 0 and r["clone3"] == errno.ENOSYS
    assert r["getpid"] == 0 and r["thread"] == 1 and r["exec"] == 0
    assert_hardening(r)


@integration
def test_userns_grant_allows_a_nested_user_namespace(sandbox, runtime):
    r = probe(sandbox, runtime, userns=True)
    assert r["newuser"] == 0 and r["clone3"] != errno.ENOSYS
    assert r["bpf"] == errno.EPERM and r["tiocsti"] == errno.EPERM  # the always-denied list still applies


@integration
def test_bwrap_refuses_nested_user_namespaces_without_the_grant(sandbox, runtime):
    """--disable-userns is the kernel-level half: it must be present even if the filter were bypassed."""
    args = runtimejail.runtime_args(**build(sandbox, runtime))
    assert "--disable-userns" in args
    assert "--disable-userns" not in runtimejail.runtime_args(**build(sandbox, runtime, userns=True))


def _every_denied_call_script():
    """A probe that issues each denied syscall (with zero arguments) and prints the errno of each, by name."""
    names = [*seccomp.ALWAYS, *seccomp.NAMESPACE]
    table = {n: seccomp.SYSCALLS[n] for n in names}
    return f'''#!/usr/bin/python3
import ctypes, json
libc = ctypes.CDLL(None, use_errno=True)
out = {{}}
for name, nr in {table!r}.items():
    ctypes.set_errno(0)
    r = libc.syscall(nr, *[ctypes.c_long(0)] * 6)
    out[name] = ctypes.get_errno() if r == -1 else 0
print(json.dumps(out))
'''


@integration
def test_every_denied_call_is_refused_inside_a_real_jail(sandbox, runtime):
    """Not only the table (a unit test checks that): the kernel really returns EPERM for each denied call, so a
    change to the filter program that lets one through fails here. ioctl, socket and the like have rules of their
    own and are covered by the probe above."""
    proc = run_in_jail(sandbox, runtime, script=_every_denied_call_script())
    assert proc.returncode == 0, proc.stderr
    results = json.loads(proc.stdout.strip().splitlines()[-1])
    assert set(results) == {*seccomp.ALWAYS, *seccomp.NAMESPACE}
    assert {name: err for name, err in results.items() if err != errno.EPERM} == {}


@integration
def test_namespace_calls_are_allowed_again_only_with_the_userns_grant(sandbox, runtime):
    """With `userns`, the NAMESPACE calls are no longer refused by the filter (they may still fail for other
    reasons); the always-denied ones stay refused."""
    proc = run_in_jail(sandbox, runtime, script=_every_denied_call_script(), userns=True)
    assert proc.returncode == 0, proc.stderr
    results = json.loads(proc.stdout.strip().splitlines()[-1])
    assert all(results[n] == errno.EPERM for n in seccomp.ALWAYS)
    assert any(results[n] != errno.EPERM for n in seccomp.NAMESPACE)
