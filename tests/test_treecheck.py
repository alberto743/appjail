# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The check by metadata (appjail.treecheck): what it notices, when it falls back to the full check."""

import json
import os
import shutil
import time
from pathlib import Path

import pytest

from appjail import appimage, cli, cmd_verify, runner, store, treecheck
from appjail.errors import JailError

from .helpers import Extractor, Script, install


class Hashes:
    """Counts the full hashes `prepare` makes."""

    def __init__(self, monkeypatch):
        self.image = self.tree = 0
        sha, tree = store.sha256_file, appimage.tree_digest

        def count_image(path):
            self.image += 1
            return sha(path)

        def count_tree(root):
            self.tree += 1
            return tree(root)

        monkeypatch.setattr(store, "sha256_file", count_image)
        monkeypatch.setattr(appimage, "tree_digest", count_tree)

    def reset(self):
        self.image = self.tree = 0


def prepare(ex, said=None):
    runner.prepare("app", extract=ex, say=(said.append if said is not None else lambda *_: None))


def after_tick():
    """Let the kernel's coarse ctime clock move past the record (a change in the same tick is the documented limit)."""
    time.sleep(0.03)


@pytest.fixture
def ready(sandbox, monkeypatch):
    """An installed app whose tree was extracted and recorded; the hashes are counted from here on."""
    install(sandbox)
    ex = Extractor()
    prepare(ex)
    assert store.check_record("app").is_file()
    hashes = Hashes(monkeypatch)
    return ex, hashes


def test_a_second_start_hashes_nothing(ready):
    ex, hashes = ready
    prepare(ex)
    prepare(ex)
    assert (hashes.image, hashes.tree, ex.calls) == (0, 0, 1)


def root():
    return store.root_path("app")


def same_size_content():
    (root() / "AppRun").write_text("#!/bin/X\n")


def mtime_put_back():
    p = root() / "AppRun"
    st = os.stat(p)
    p.write_text("#!/bin/X\n")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))


def swapped_for_another_file():
    p = root() / "AppRun"
    tmp = root() / ".new"
    tmp.write_text(p.read_text())
    os.chmod(tmp, os.stat(p).st_mode)
    os.replace(tmp, p)


def entry_added():
    (root() / "usr" / "evil").write_text("x")


def entry_removed():
    (root() / "AppRun").unlink()


def hard_link_from_outside():
    os.link(root() / "AppRun", store.app_dir("app") / "outside")


def mode_changed():
    os.chmod(root() / "AppRun", 0o777)


def image_touched():
    p = store.appimage_path("app")
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))  # same times: only the ctime moves


@pytest.mark.parametrize("change", [same_size_content, mtime_put_back, swapped_for_another_file, entry_added,
                                    entry_removed, hard_link_from_outside, mode_changed, image_touched])
def test_a_change_sends_the_start_to_the_full_check(ready, change):
    ex, hashes = ready
    after_tick()
    change()
    prepare(ex)
    assert hashes.image == 1  # the full check ran
    hashes.reset()
    prepare(ex)  # and recorded the result: fast again
    assert (hashes.image, hashes.tree) == (0, 0)


class LinkExtractor(Extractor):
    def __call__(self, image, dest, fallback=False):
        super().__call__(image, dest, fallback)
        (Path(dest) / "usr" / "l").symlink_to("x")


def test_a_repointed_link_is_noticed(sandbox, monkeypatch):
    install(sandbox)
    ex = LinkExtractor()
    prepare(ex)
    hashes = Hashes(monkeypatch)
    after_tick()
    (root() / "usr" / "l").unlink()
    (root() / "usr" / "l").symlink_to("y")  # same name, same length
    prepare(ex)
    assert hashes.image == 1 and ex.calls == 2 and os.readlink(root() / "usr" / "l") == "x"


def test_a_modified_tree_is_still_extracted_again(ready):
    ex, _ = ready
    after_tick()
    (root() / "usr" / "evil").write_text("x")
    said = []
    prepare(ex, said)
    assert ex.calls == 2 and not (root() / "usr" / "evil").exists()
    assert any(m.startswith("! warning: ") and "modified" in m for m in said)


def test_a_copied_store_costs_one_full_check(ready, sandbox):
    ex, hashes = ready
    data = sandbox / "data"
    shutil.copytree(data, sandbox / "copy", symlinks=True)
    shutil.rmtree(data)
    os.replace(sandbox / "copy", data)  # every inode is new; the content is the same
    prepare(ex)
    assert (hashes.image, hashes.tree, ex.calls) == (1, 1, 1)  # verified, not extracted again
    hashes.reset()
    prepare(ex)
    assert (hashes.image, hashes.tree) == (0, 0)


@pytest.mark.parametrize("age", [treecheck.FULL_CHECK_INTERVAL, -3600])
def test_an_old_check_or_a_clock_set_back_means_a_full_check(ready, age):
    pin = store.root_marker("app").read_text().strip()
    assert treecheck.unchanged("app", pin)
    data = json.loads(store.check_record("app").read_text())
    assert not treecheck.unchanged("app", pin, now=data["full_at"] + age)


def test_another_pin_means_a_full_check(ready):
    assert not treecheck.unchanged("app", "f" * 64)


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"version": 2}', '{"version": 1, "full_at": true}'])
def test_an_unreadable_record_means_a_full_check(ready, text):
    ex, hashes = ready
    store.check_record("app").write_text(text)
    prepare(ex)
    assert hashes.image == 1 and ex.calls == 1


def test_a_tampered_image_is_still_refused(ready):
    ex, _ = ready
    after_tick()
    store.appimage_path("app").write_bytes(b"image-bytez")  # same size
    with pytest.raises(runner.RunError, match="does not match the pinned sha256"):
        prepare(ex)
    with pytest.raises(runner.RunError, match="does not match the pinned sha256"):
        prepare(ex)  # no record was written for it


def test_snapshot_waits_past_the_newest_ctime(sandbox, monkeypatch):
    install(sandbox)
    prepare(Extractor())
    newest = max(os.lstat(store.appimage_path("app")).st_ctime_ns,
                 appimage.tree_metadata_digest(root())[1])
    clock = iter([newest, newest + treecheck.GUARD_NS])
    slept = []
    snap = treecheck.snapshot("app", clock=lambda: next(clock), sleep=slept.append)
    assert slept == [treecheck.GUARD_NS / 1e9] and snap is not None


def test_a_clock_set_back_gives_no_snapshot_instead_of_a_long_wait(sandbox):
    install(sandbox)
    prepare(Extractor())
    slept = []
    assert treecheck.snapshot("app", clock=lambda: 0, sleep=slept.append) is None  # every ctime is far "ahead"
    assert slept == []


def test_a_failed_pin_check_removes_the_record(ready, monkeypatch):
    # a change that kept every metadata field: the record must not let the next start skip the hash
    ex, _ = ready
    monkeypatch.setattr(store, "sha256_file", lambda path: "0" * 64)
    with pytest.raises(runner.RunError, match="does not match the pinned sha256"):
        runner.full_check("app", runner.load_installed("app"), ex, lambda *_: None, lambda *_: None)
    assert not store.check_record("app").exists()


def test_an_image_changed_during_extraction_is_not_recorded_as_verified(ready):
    ex, _ = ready
    (root() / "usr" / "evil").write_text("x")  # the tree is extracted again
    after_tick()

    def extract_and_touch(image, dest, fallback=False):
        os.chmod(image, 0o640)  # the image's metadata changes after it was hashed
        return ex(image, dest, fallback)

    prepare(extract_and_touch)
    assert not store.check_record("app").exists()


def test_snapshot_gives_up_on_a_tree_that_keeps_changing(sandbox):
    install(sandbox)
    prepare(Extractor())
    assert treecheck.snapshot("app", clock=lambda: 0, sleep=lambda _: None) is None
    treecheck.write("app", "a" * 64, None)
    assert not store.check_record("app").exists()


# -- appjail verify ------------------------------------------------------------------------------------------------------


def verify(*argv, ex=None):
    console = Script()
    args = cli.build_parser().parse_args(["verify", *argv])
    return cmd_verify.cmd_verify(args, console, extract=ex), console


def test_verify_hashes_even_when_the_metadata_is_unchanged(ready):
    ex, hashes = ready
    code, console = verify("app", ex=ex)
    assert code == 0 and (hashes.image, hashes.tree) == (1, 1) and "app: intact" in console.text
    assert treecheck.unchanged("app", store.root_marker("app").read_text().strip())


def test_verify_extracts_a_modified_tree_again(ready):
    ex, _ = ready
    (root() / "usr" / "evil").write_text("x")
    code, console = verify(ex=ex)
    assert code == 0 and ex.calls == 2 and not (root() / "usr" / "evil").exists()
    assert "app: extracted again from the verified AppImage" in console.text and "! warning:" in console.text


def test_verify_reports_an_image_that_does_not_match_its_pin_and_goes_on(ready, sandbox):
    ex, _ = ready
    install(sandbox, name="other")
    store.appimage_path("app").write_bytes(b"image-bytez")
    code, console = verify(ex=ex)
    assert code == 1 and "does not match the pinned sha256" in console.text
    assert "other: extracted again" in console.text


def test_verify_does_not_extract_under_a_running_app(ready):
    ex, _ = ready
    (root() / "usr" / "evil").write_text("x")
    with store.running("app"):
        code, console = verify("app", ex=ex)
    assert code == 1 and "is running" in console.text and ex.calls == 1
    assert not store.check_record("app").exists(), "or the next start would accept the modified tree by its metadata"


def test_verify_an_unknown_app(sandbox):
    with pytest.raises(cli.Abort, match="unknown app"):
        verify("ghost")


def test_verify_with_nothing_installed(sandbox):
    code, console = verify()
    assert code == 0 and "No apps installed." in console.text


def test_tree_metadata_digest_sees_the_root_and_follows_no_link(tmp_path):
    (tmp_path / "t").mkdir()
    os.chmod(tmp_path / "t", 0o755)  # whatever the umask
    (tmp_path / "t" / "l").symlink_to("/etc")
    base = appimage.tree_metadata_digest(tmp_path / "t")[0]
    assert appimage.tree_metadata_digest(tmp_path / "t")[0] == base
    os.chmod(tmp_path / "t", 0o711)
    assert appimage.tree_metadata_digest(tmp_path / "t")[0] != base


def test_verify_goes_on_after_an_extraction_that_times_out(ready, sandbox):
    install(sandbox, name="other", content=b"other image")
    shutil.rmtree(store.root_path("app"))
    seen = []

    def extract(image, dest, fallback=False):
        seen.append(Path(dest).parent.name)
        raise JailError("jailed command aborted: timed out")
    code, console = verify(ex=extract)
    assert code == 1 and len(seen) == 2 and console.text.count("timed out") == 2
