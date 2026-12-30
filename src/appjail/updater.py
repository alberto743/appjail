# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Update policy: what blocks an update, the quarantine clock, and the pending-candidate state.

No network and no downloads here; `cmd_update` and `cmd_updateimage` drive the I/O. The pending file records when
a given candidate was first seen, so the delay cannot be shortened by republishing or waiting
on an old `published_at`: a different candidate starts a new clock.
"""

import json
import os
import shutil
from datetime import UTC, datetime, timedelta

from . import manifest, store

DEFAULT_QUARANTINE_DAYS = 7
TIME_FMT = manifest.TIME_FMT
# A pending candidate of a `url:` app also keeps what the server said about it (see cmd_updateimage).
PENDING_KEYS = {"key", "tag", "first_seen", "sha256", "size", "chunks", "etag", "last_modified"}


def stamp(when):
    return when.astimezone(UTC).strftime(TIME_FMT)


def parse_stamp(text):
    return datetime.strptime(text, TIME_FMT).replace(tzinfo=UTC)


def candidate_key(release, asset):
    """Identity of a candidate: the digest when GitHub gives one, else tag, publish time, asset name and size (two
    assets of one release have a clock each)."""
    return asset.sha256 or f"{release.tag}|{release.published_at}|{asset.name}|{asset.size}"


def blocks(m, info, asset, attested=None):
    """Reasons the update must not proceed, whatever the user says.

    attested: for a tier 1 app, whether GitHub holds an attestation for the candidate; None when that cannot be known
    before the download (no GitHub digest to look it up by): the download is then looked up by its own sha256, and
    install_release refuses it unless its attestation verifies.
    """
    out = []
    if m.owner_id is not None and info.owner_id != m.owner_id:
        out.append(f"OWNER CHANGE: the repository is now owned by {info.owner} (account id {info.owner_id}), "
                   f"not the account pinned when it was added (id {m.owner_id})")
    if m.evidence_tier == 1 and asset.sha256 and not attested:
        out.append("EVIDENCE DOWNGRADE: tier 1 → 3 (no build attestation for this asset on GitHub)")
        return out
    if m.evidence_tier == 1:
        return out  # attested, or to be checked on the downloaded bytes
    new_tier = asset.base_tier
    if m.evidence_tier > 1 and new_tier > m.evidence_tier:
        out.append(f"EVIDENCE DOWNGRADE: tier {m.evidence_tier} → {new_tier} "
                   "(GitHub no longer provides a digest for this asset)")
    return out


def cautions(m, info):
    """Things the user must see, which do not block."""
    out = []
    if m.owner_id is None:
        out.append("this app was added before owner pinning: the owner account cannot be checked")
    if info.full_name.lower() != m.target.lower():
        out.append(f"the repository was renamed or transferred: {m.target} → {info.full_name}")
    if info.archived:
        out.append("the repository is archived")
    return out


def is_newer(m, release):
    return release.published_at >= m.published_at


def quarantine_ends(first_seen, days):
    return first_seen + timedelta(days=days)


def pending_path(name):
    return store.app_dir(name) / "pending.json"


def load_pending(name):
    """The recorded candidate, or None if absent or unreadable (treated as never seen)."""
    try:
        data = json.loads(pending_path(name).read_text(encoding="utf-8"))
        if (isinstance(data, dict) and {"key", "tag", "first_seen"} <= set(data) <= PENDING_KEYS
                and all(isinstance(v, int) if k == "size" else isinstance(v, str) for k, v in data.items())
                and not isinstance(data.get("size"), bool) and ("size" in data) == ("chunks" in data)):
            parse_stamp(data["first_seen"])
            if any(k in data and not manifest.SHA256_RE.fullmatch(data[k]) for k in ("sha256", "chunks")):
                return None
            return data
    except (OSError, ValueError):
        pass
    return None


def _write_pending(name, data):
    path = pending_path(name)
    store.atomic_write(path, json.dumps(data), 0o600)


# Each function below that changes the pending record does it under the app's lock: the caller must not hold it.


def note_seen(name, key, tag, now):
    """First-seen time of this candidate, recorded on first sight and kept afterwards."""
    with store.app_lock(name):
        prev = load_pending(name)
        if prev and prev["key"] == key:
            return parse_stamp(prev["first_seen"])
        _write_pending(name, {"key": key, "tag": tag, "first_seen": stamp(now)})
    return now.replace(microsecond=0)


def waits_for(pending, release):
    """Whether the pending candidate is an asset without a digest of this release (see candidate_key), whatever its
    name and size: it may have been replaced upstream since."""
    return bool(pending) and pending["key"].startswith(f"{release.tag}|{release.published_at}|")


def restart(name, key, tag, now, digest):
    """Start the quarantine again for a candidate whose content changed: its new clock and its new hash in one write,
    so a failure leaves the old record (and the next run notices the change again) rather than a clock with no hash."""
    with store.app_lock(name):
        _write_pending(name, {"key": key, "tag": tag, "first_seen": stamp(now), "sha256": digest})


def record_hash(name, key, digest):
    """Remember the sha256 of the pending candidate (tier 4: no GitHub digest to compare with later).

    The hash is compared with the download that is finally installed, so an asset swapped in place
    during the quarantine is noticed. Ignored when the pending candidate is not this one.
    """
    with store.app_lock(name):
        prev = load_pending(name)
        if prev and prev["key"] == key:
            _write_pending(name, {**prev, "sha256": digest})


def pending_image(name):
    """The candidate AppImage kept during the quarantine of a `url:` app."""
    return store.app_dir(name) / "pending.AppImage"


def keep_url_candidate(name, image, tag, now, digest, fingerprint, etag=None, last_modified=None):
    """Start the quarantine of a downloaded `url:` candidate: move `image` in place of the one kept before and record
    it, keyed by its sha256, with what the server said about it (so a later check can ask whether it still serves the
    same file). Under one lock, so no other command puts its record beside this image."""
    data = {"key": digest, "tag": tag, "first_seen": stamp(now), "sha256": digest,
            "size": fingerprint.size, "chunks": fingerprint.chunks}
    data |= {k: v for k, v in (("etag", etag), ("last_modified", last_modified)) if v}
    with store.app_lock(name):
        _clear_pending(name)
        os.replace(image, pending_image(name))  # a crash leaves no half-written pending image under its real name
        _write_pending(name, data)


def copy_url_candidate(name, pending, dest):
    """Copy the kept image to `dest`; False when `pending` is no longer the record, or the bytes are not the recorded
    ones: that candidate is dropped."""
    with store.app_lock(name):
        if load_pending(name) != pending:
            return False
        shutil.copyfile(pending_image(name), dest)
        if store.sha256_file(dest) == pending["sha256"]:  # the copy that is installed is the one checked
            return True
        _clear_pending(name)
        return False


def refresh_pending_validators(name, digest, etag=None, last_modified=None):
    """The waiting `url:` candidate `digest` was downloaded again and is the same file under new validators: keep its
    clock, record the validators so the next check can ask the server cheaply again."""
    with store.app_lock(name):
        prev = load_pending(name)
        if not prev or prev.get("sha256") != digest:
            return
        data = {k: v for k, v in prev.items() if k not in ("etag", "last_modified")}
        data |= {k: v for k, v in (("etag", etag), ("last_modified", last_modified)) if v}
        _write_pending(name, data)


def clear_pending(name):
    with store.app_lock(name):
        _clear_pending(name)


def _clear_pending(name):
    pending_path(name).unlink(missing_ok=True)
    image = pending_image(name)
    image.unlink(missing_ok=True)
    image.with_name(image.name + ".part").unlink(missing_ok=True)  # left by an older appjail that copied it there


def installed():
    """Names of the manifests in the config directory, sorted."""
    base = store.config_dir() / "apps"
    if not base.is_dir():
        return []
    return sorted(p.stem for p in base.glob("*.toml") if manifest.NAME_RE.fullmatch(p.stem))
