# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""`appjail update` for apps installed from a URL or a local file (docs/understand/updates/url-and-file.md).

`url:` apps are checked cheaply first (conditional request, then a few sampled windows of the file); a full download
happens only when something differs, and the candidate then waits out the quarantine, kept on disk so the end of the
quarantine needs no second download. `file:` apps are replaced by `update APP --file PATH`, with no quarantine
(the user holds the bytes).
"""

import os
import shutil
from dataclasses import replace
from urllib.parse import urlsplit

from . import history, store, updater
from .cmd_addimage import private_redirects
from .console import INDENTED_LABEL, Abort, human_size
from .errors import JailError
from .fetcher import strong_etag
from .imagesrc import (
    DEFAULT_MAX_MIB,
    check_appimage,
    check_download_info,
    check_expected,
    parse_sha256,
    regular_file,
    timestamp,
    url_fingerprint,
    version_of,
)
from .install import (
    MAX_ASSET,
    NEED_SQUASHFS,
    check_record,
    finish_update,
    save_manifest,
    show_change,
    show_quarantine,
    swap_in,
)

DOWNGRADE = ("EVIDENCE DOWNGRADE: tier 4 → 5 (this app was added with a matching --sha256, the new content has none). "
             "Pass --sha256 HEX with the hash the publisher gives for the new file to keep tier 4.")


def header(run):
    m = run.m
    run.console.out(f"== {run.name} ==")
    run.console.kv("  source", m.target, INDENTED_LABEL)
    run.console.kv("  installed", f"{m.version} (installed {m.published_at}, tier {m.evidence_tier})", INDENTED_LABEL)


def confirm_installed_hash(run, expected):
    """`--sha256` equal to the installed bytes: a tier 5 app becomes tier 4 without fetching anything.
    Returns True when the option was about the installed bytes."""
    m = run.m
    if expected is None or expected != m.sha256:
        return False
    if m.evidence_tier == 5:
        save_manifest(run.name, m, replace(m, evidence_tier=4))
        history.record(f"tier {run.name} 5 -> 4 (--sha256 matches the installed file)")
        run.console.out("  --sha256 matches the installed file: evidence tier 5 → 4")
    else:
        run.console.out("  --sha256 matches the installed file")
    return True


def install(run, staged, stage, record):
    """Extract and swap in `staged`; the previous version is restored if anything fails."""
    name = run.name
    if not run.svc.extract_ok():
        raise Abort(NEED_SQUASHFS)
    entries, size = swap_in(name, staged, stage, record, run.svc.extract, False, expect=run.m)
    return finish_update(run, record, entries, size)


# -- file: ---------------------------------------------------------------------------------------


def update_file(run):
    name, m, args, console = run.name, run.m, run.args, run.console
    header(run)
    expected = parse_sha256(args.sha256)
    if not args.file:
        if not confirm_installed_hash(run, expected):
            console.out("  installed from a file: there is no source to check; "
                        f"`appjail update {name} --file PATH` replaces it")
        return "current"
    real, st = regular_file(args.file)
    if not 0 < st.st_size <= MAX_ASSET:
        raise Abort(f"unexpected file size ({st.st_size} bytes)")
    with store.staging() as stage:
        staged = stage / "download.AppImage"
        shutil.copyfile(real, staged)
        if staged.stat().st_size != st.st_size:
            raise Abort("the file changed while it was copied")
        digest = store.sha256_file(staged)
        if digest == m.sha256:
            check_expected(digest, expected)  # a --sha256 that does not match the file is an error, not ignored
            if not confirm_installed_hash(run, expected):
                console.out("  this is the installed file already")
            return "current"
        check_appimage(staged)
        if m.evidence_tier == 4 and expected is None:
            console.warn(DOWNGRADE)
            return "blocked"
        tier = check_expected(digest, expected)
        console.kv("  file", real, INDENTED_LABEL)
        show_change(console, m, digest, tier, st.st_size)
        if not console.confirm(f"Replace {name} with this file?"):
            return "declined"
        record = replace(m, source=f"file:{real.name}", version=version_of(digest), sha256=digest,
                         published_at=timestamp(run.now), evidence_tier=tier)
        check_record(record, "this file")
        return install(run, staged, stage, record)


# -- url: ----------------------------------------------------------------------------------------
#
# Where the file at the URL stands, from probe():
#   installed  the server serves what is installed          -> up to date
#   pending    the server serves the waiting candidate      -> wait, or install it from disk
#   unknown    no range support: nothing can be told cheaply -> a full download decides
#   new        something else                                -> a full download, a new candidate


def reference(m, pending):
    """What the server is compared with: the waiting candidate if there is one, else the installed file."""
    if pending:
        return "pending", pending.get("etag"), pending.get("last_modified")
    return "installed", m.fingerprint.etag, m.fingerprint.last_modified


def probe(run, pending):
    m = run.m
    which, etag, modified = reference(m, pending)
    with store.staging() as stage:
        res = run.svc.check_url(m.target, stage, etag, modified, **private_redirects(run.args))
    if res["status"] == "unchanged":
        return which, res
    if res["status"] == "no-range":
        return "unknown", res
    was, is_now = strong_etag(etag), strong_etag(res.get("etag"))
    if was and is_now and was != is_now:  # the server says it is another file: samples that match do not outweigh that
        return "new", res
    now = (res["size"], res["chunks"])
    if now == (m.fingerprint.size, m.fingerprint.chunks):
        return "installed", res
    if pending and now == (pending["size"], pending["chunks"]):
        return "pending", res
    return "new", res


def refresh_validators(run, res):
    """Same content, new validators: keep the cheap 304 test working."""
    etag, modified = res.get("etag"), res.get("last_modified")
    f = run.m.fingerprint
    if (etag or modified) and (etag, modified) != (f.etag, f.last_modified):
        save_manifest(run.name, run.m, replace(run.m, fingerprint=replace(f, etag=etag, last_modified=modified)))
        history.record(f"validators {run.name}")  # otherwise `run` would report this as an edit made outside appjail


def download_cap(m):
    """How much an update may download: the default limit of `add --url`, or twice the installed file if that is more
    (the limit given at `add` time is not stored)."""
    return min(MAX_ASSET, max(DEFAULT_MAX_MIB * 1024 ** 2, 2 * m.fingerprint.size))


def fetch_candidate(run, stage, expected):
    """Download the URL in the jail into `stage`; returns (staged path, sha256, server info)."""
    m, console = run.m, run.console
    try:
        staged, info = run.svc.download_url(m.target, stage, "download.AppImage", download_cap(m),
                                            **private_redirects(run.args))
    except JailError as e:
        raise Abort(str(e)) from e
    digest = store.sha256_file(staged)
    console.kv("  downloaded", f"{human_size(info['size'])}, sha256 {digest}", INDENTED_LABEL)
    if expected is not None and digest != expected:
        raise Abort(f"sha256 mismatch: the download is {digest}, --sha256 says {expected}")
    check_appimage(staged)
    check_download_info(console, m.target, info, 4 if expected is not None else 5)
    return staged, digest, info


def report_waiting(console, pending, due, why):
    console.kv("  candidate", f"{pending['tag']}, first seen {pending['first_seen']}; {why}", INDENTED_LABEL)
    console.kv("  quarantine", f"can be installed from {updater.stamp(due)}", INDENTED_LABEL)
    return "waiting"


def update_url(run):
    name, m, args, console = run.name, run.m, run.args, run.console
    header(run)
    if args.file:
        raise Abort("--file applies to an app installed from a file")
    expected = parse_sha256(args.sha256)
    if confirm_installed_hash(run, expected):
        return "current"
    pending = updater.load_pending(name)
    if pending and not ({"sha256", "chunks"} <= set(pending) and updater.pending_image(name).is_file()):
        pending = None  # not a complete URL candidate: it starts over
        updater.clear_pending(name)
    where, res = probe(run, pending)
    if where == "installed":
        updater.clear_pending(name)
        if res["status"] == "fingerprint":
            refresh_validators(run, res)
        console.out("  up to date")
        return "current"
    if m.evidence_tier == 4 and expected is None and where != "unknown":
        console.out("  the file at the URL changed" + (f" (size {human_size(res['size'])})" if res.get("size") else ""))
        console.warn(DOWNGRADE)
        return "blocked"
    if pending and not args.verify:
        due = updater.quarantine_ends(updater.parse_stamp(pending["first_seen"]), args.quarantine)
        if where == "pending":
            if run.now < due:
                return report_waiting(console, pending, due, "still the same file")
            return install_pending(run, pending, expected)
        if where == "unknown" and run.now < due:
            return report_waiting(console, pending, due, "the server cannot be asked cheaply")
    return download_and_decide(run, pending, where, expected)


def download_and_decide(run, pending, where, expected):
    """A full download: of a new candidate, or of the waiting one to compare it with what was recorded."""
    m, console = run.m, run.console
    comparing = bool(pending)  # a waiting candidate is compared, even when the server now calls the file "new"
    if not console.confirm(f"Download {'the candidate' if comparing else 'the file'} from {urlsplit(m.target).hostname} "
                           "in a network-only jail" + (" to compare it with the one recorded during the quarantine?" if comparing else "?")):
        return "declined"
    with store.staging() as stage:
        staged, digest, info = fetch_candidate(run, stage, expected)
        if digest == m.sha256:
            updater.clear_pending(run.name)
            refresh_validators(run, info)
            console.out("  up to date (same content as the installed file)")
            return "current"
        if m.evidence_tier == 4 and expected is None:
            console.warn(DOWNGRADE)
            return "blocked"
        if comparing and pending["sha256"] == digest:
            updater.refresh_pending_validators(run.name, digest, info["etag"], info["last_modified"])
            due = updater.quarantine_ends(updater.parse_stamp(pending["first_seen"]), run.args.quarantine)
            if run.now < due:  # --verify confirms the candidate; it does not shorten its quarantine
                return report_waiting(console, pending, due, "the download matches the recorded candidate")
            return conclude(run, stage, staged, digest, info, expected)
        if pending:
            console.warn(f"CHANGED DURING QUARANTINE: the file hashed {pending['sha256']} when first seen but is "
                         f"{digest} now. Nothing was installed; the quarantine starts again for the new content.")
        return start_quarantine(run, stage, staged, digest, info, expected)


def start_quarantine(run, stage, staged, digest, info, expected):
    """A new candidate: keep it on disk, start its clock, and install at once only when the quarantine is 0."""
    fp = url_fingerprint(staged, info)
    tier = check_expected(digest, expected)
    show_change(run.console, run.m, digest, tier, info["size"])
    updater.clear_pending(run.name)
    pending = updater.pending_image(run.name)
    part = stage / "pending.AppImage"  # this run's own copy, removed with its stage if anything fails
    shutil.copyfile(staged, part)
    os.replace(part, pending)  # a crash leaves no half-written pending image under its real name
    updater.record_url_candidate(run.name, version_of(digest), run.now, digest, fp, info["etag"], info["last_modified"])
    days = run.args.quarantine
    if days > 0:
        due = updater.quarantine_ends(run.now.replace(microsecond=0), days)
        show_quarantine(run.console, run.now, due, days)
        return "waiting"
    return conclude(run, stage, staged, digest, info, expected)


def install_pending(run, pending, expected):
    """The quarantine is over and the server still serves the waiting candidate: install the file kept on disk."""
    with store.staging() as stage:
        staged = stage / "download.AppImage"
        shutil.copyfile(updater.pending_image(run.name), staged)
        if store.sha256_file(staged) != pending["sha256"]:  # the copy that is installed is the one checked
            updater.clear_pending(run.name)
            raise Abort("the stored candidate does not match its recorded hash; it was dropped, run update again")
        if not run.console.confirm(f"Install {pending['tag']} (kept since {pending['first_seen']})?"):
            return "declined"
        info = {"etag": pending.get("etag"), "last_modified": pending.get("last_modified")}
        return conclude(run, stage, staged, pending["sha256"], info, expected, ask=False)


def conclude(run, stage, staged, digest, info, expected, ask=True):
    tier = check_expected(digest, expected)
    if run.args.quarantine < updater.DEFAULT_QUARANTINE_DAYS:
        run.console.warn(f"quarantine shortened to {run.args.quarantine} days")
    show_change(run.console, run.m, digest, tier)
    if tier == 5:
        run.console.out("  trust on first use (tier 5): nothing outside the download confirms these bytes")
    if ask and not run.console.confirm("Install this version?"):
        return "declined"
    record = replace(run.m, version=version_of(digest), sha256=digest, published_at=timestamp(run.now), evidence_tier=tier,
                     fingerprint=url_fingerprint(staged, info))
    check_record(record, "this download")
    return install(run, staged, stage, record)
