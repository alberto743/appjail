# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The C++ prototype of the terminal filter (native/termfilter/) writes what the Python pump writes, byte for byte.

Both read the same bytes in pieces of the same size (a regular file gives each read exactly what it asks for), so the
cuts fall in the same places: inside a multibyte character, inside a sequence, between a carriage return and its line
feed, and at the line limit."""

import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from appjail import termfilter

NATIVE = Path(__file__).resolve().parents[1] / "native" / "termfilter"

SAMPLES = [
    b"",
    b"plain\nlines\n\nand a last one",
    b"a\tb  c\r\nline\r",
    b"\r\n\r\r\n\n\r",
    b"hello\x1b]52;c;ZXZpbA==\x07clip\n\x1b]0;title\x07\x1b[2J\x1b[c\x1b[6nrewritten\n",
    b"\x1b]0;never ended\nthe next line\n",
    b"\x1b]0;ended by ST\x1b\\after\n\x1bP1$r\x1b\\\x1b_apc\x1b\\\x1b^pm\x1b\\\x1bXsos\x1b\\ok\n",
    b"\x1b[38;2;1;2;3mcolor\x1b[0m \x1b[?25l\x1b[ q\x1b[\n\x1b[1;\n\x1b(B\x1b=\x1b>\x1b\n\x1b",
    b"\xc2\x9b31mc1 csi\xc2\x9d0;title\xc2\x9c\xc2\x90dcs\xc2\x9cok \xc2\x98x\xc2\x9ey\xc2\x9fz\x07\n",
    (b"caf\xc3\xa9 \xe2\x9c\x93 \xf0\x9f\x98\x80 \xe2\x80\x8b\xe2\x80\xae\xef\xb8\x8f\xef\xb8\x8e\xef\xbb\xbf\xe2\xa0\x80"
     b"\xf3\xa0\x81\x81\xc2\xad\xcd\x8f done\n"),
    b"\x00\x01\x08\x0b\x0c\x0e\x1f\x7f bell\x07 backspace\x08\n",
    b"\x80\xbf\xc0\x80\xc1\xff\xe0\x80\xed\xa0\x80\xf4\x90\x80\x80\xf0\x9f\x98\xf5\n\xe2\x82",
    b"x" * 200000 + b"\n" + b"y" * 70000,
    (b"a" * 9 + b"\x1b[31mred\x1b]52;c;QUJD\x07tail\n") * 3,
]

PIECES = [b"\x1b", b"\x1b]", b"\x1b[", b"\x1b[31m", b"\x1b[?25l", b"\x07", b"\x1b\\", b"\x1bP", b"\x1b_", b"\x1b^",
          b"\x1bX", b"\x1b(B", b"\xc2\x9b", b"\xc2\x90", b"\xc2\x98", b"\xc2\x9d", b"\xc2\x9e", b"\xc2\x9f", b"\xc2\x9c",
          b"\x9b", b"\x90", b"\x9c", b"\r", b"\n", b"\r\n", b"\t", b" ", b"abc", b"text 123", b"\xc3\xa9", b"\xe2\x9c\x93",
          b"\xf0\x9f\x98\x80", b"\xe2\x80\x8b", b"\xef\xb8\x8f", b"\xef\xb8\x8e", b"\xef\xbb\xbf", b"\xe0\x40", b"\xed\xa0\x80",
          b"\xf4\x90\x80\x80", b"\xc0\x80", b"\xf0\x9f", b"\xe2\x82", b"\xf3\xa0\x81\x81", b"\xe2\xa0\x80", b"\x00", b"\x7f",
          b"\x1b[1;", b"0;title", b"\xfd", b"\xff"]


def fuzzed(seed, count):
    rng = random.Random(seed)
    for _ in range(count):
        parts = [rng.choice(PIECES) if rng.random() < 0.9 else bytes([rng.randrange(256)])
                 for _ in range(rng.randint(1, 40))]
        yield b"".join(parts)


class Collect:
    def __init__(self):
        self.parts = []

    def write(self, text):
        self.parts.append(text)

    def flush(self):
        pass


class Reader:
    def __init__(self, f):
        self.f = f

    def fileno(self):
        return self.f.fileno()


def python_pump(path, chunk, max_line, monkeypatch):
    monkeypatch.setattr(termfilter, "CHUNK", chunk)
    monkeypatch.setattr(termfilter, "MAX_LINE", max_line)
    terminal = termfilter.Terminal.__new__(termfilter.Terminal)
    terminal.saw_escape = False
    sink = Collect()
    with open(path, "rb") as f:
        terminal._pump(Reader(f), sink)
    return "".join(sink.parts).encode(), terminal.saw_escape


def native_pump(program, path, chunk, max_line):
    status_r, status_w = os.pipe()
    try:
        with open(path, "rb") as f:
            proc = subprocess.run([str(program), "--chunk", str(chunk), "--max-line", str(max_line), "--status-fd", str(status_w)],
                                  stdin=f, capture_output=True, timeout=60, pass_fds=[status_w])
        os.close(status_w)
        status_w = None
        assert proc.returncode == 0, proc.stderr
        return proc.stdout, os.read(status_r, 16) == b"1\n"
    finally:
        os.close(status_r)
        if status_w is not None:
            os.close(status_w)


@pytest.fixture(scope="module")
def native_term(tmp_path_factory):
    if not shutil.which("g++") or not shutil.which("make"):
        pytest.skip("g++ or make is not installed (tests/vm/packages.txt has them)")
    out = tmp_path_factory.mktemp("termfilter") / "termfilter"
    proc = subprocess.run(["make", "-s", "-C", str(NATIVE), f"OUT={out}"], capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    return out


def same(program, data, chunk, max_line, tmp_path, monkeypatch, label):
    path = tmp_path / "in"
    path.write_bytes(data)
    want = python_pump(path, chunk, max_line, monkeypatch)
    got = native_pump(program, path, chunk, max_line)
    assert got == want, f"{label}: chunk {chunk}, max line {max_line}, input {data[:200]!r}"


@pytest.mark.parametrize("chunk", [1, 2, 3, 7, 64, 65536])
@pytest.mark.parametrize("max_line", [3, 10, 65536])
def test_the_cpp_prototype_writes_what_the_python_pump_writes(native_term, tmp_path, monkeypatch, chunk, max_line):
    for i, data in enumerate(SAMPLES):
        if chunk < 7 and len(data) > 1000:
            continue  # a read for each byte of 270 KB: the large streams are read in larger pieces
        same(native_term, data, chunk, max_line, tmp_path, monkeypatch, f"sample {i}")


def test_the_cpp_prototype_writes_what_the_python_pump_writes_for_fuzzed_streams(native_term, tmp_path, monkeypatch):
    rng = random.Random(11)
    for i, data in enumerate(fuzzed(5, 500)):
        same(native_term, data, rng.choice([1, 2, 3, 5, 16, 4096]), rng.choice([2, 5, 9, 40, 65536]), tmp_path, monkeypatch,
             f"fuzz {i}")


def test_the_cpp_prototype_says_whether_it_removed_a_sequence(native_term, tmp_path):
    path = tmp_path / "in"
    path.write_bytes(b"plain\n")
    assert native_pump(native_term, path, 65536, 65536) == (b"plain\n", False)
    path.write_bytes(b"\x1b[1mbold\n")
    assert native_pump(native_term, path, 65536, 65536) == (b"bold\n", True)


def test_the_cpp_prototype_keeps_reading_when_the_terminal_is_gone(native_term, tmp_path):
    path = tmp_path / "in"
    path.write_bytes(b"x" * 5_000_000 + b"\n")  # many reads
    with open(path, "rb") as f:
        proc = subprocess.run([str(native_term)], stdin=f, stdout=subprocess.DEVNULL, capture_output=False, timeout=30)
    assert proc.returncode == 0
    closed_r, closed_w = os.pipe()
    os.close(closed_r)  # nobody reads: every write fails with EPIPE
    try:
        with open(path, "rb") as f:
            assert subprocess.run([str(native_term)], stdin=f, stdout=closed_w, timeout=30).returncode == 0
            assert os.lseek(f.fileno(), 0, os.SEEK_CUR) == 5_000_001  # the shared offset: it took all of it
    finally:
        os.close(closed_w)


def test_the_cpp_prototype_refuses_bad_arguments(native_term):
    for args in (["--chunk", "0"], ["--chunk"], ["--max-line", "x"], ["--nope"], ["--status-fd", "-1"]):
        assert subprocess.run([str(native_term), *args], stdin=subprocess.DEVNULL, capture_output=True).returncode == 2
