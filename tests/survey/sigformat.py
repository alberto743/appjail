# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Say which format the signature assets of the repositories found by signatures.py are in.

Not a test: run it by hand in a test guest, never on the host (it uses the network). Give it the JSON files that
`signatures.py --json` wrote; for each repository with a signature asset it asks the API for the release that survey
looked at (one request each, from the 60 an hour, or the 5000 of a token in GITHUB_TOKEN) and downloads the signature
files only when they are small (at most 4 KiB), never an AppImage. A file is read as data and classified by its first
bytes, never run or parsed further:

    armored GPG     starts with `-----BEGIN PGP SIGNATURE-----`
    minisign        starts with `untrusted comment:`, or is its base64 (what the Tauri updater publishes)
    binary OpenPGP  the first byte is the header of a signature packet (tag 2)
    other           anything else, with the first bytes shown (printable ones only)

    python3 tests/survey/sigformat.py SURVEY.json [SURVEY.json ...]
"""

import base64
import binascii
import json
import sys
import urllib.request

from signatures import API, SIG, UNSAFE, request

MAX_SIZE = 4096


def get(url, raw=False):
    with urllib.request.urlopen(request(url), timeout=30) as reply:
        return reply.read(MAX_SIZE + 1) if raw else json.load(reply)


def packet_tag(first):
    """The OpenPGP packet tag in a first byte, or None when it is not a packet header (RFC 4880, section 4.2)."""
    if not first & 0x80:
        return None
    return first & 0x3F if first & 0x40 else (first >> 2) & 0x0F  # new format, old format


def classify(data):
    if data.startswith(b"-----BEGIN PGP SIGNATURE-----"):
        return "armored GPG"
    if data.startswith(b"untrusted comment:"):
        return "minisign"
    try:
        if base64.b64decode(data.strip(), validate=True).startswith(b"untrusted comment:"):
            return "minisign (base64)"
    except (binascii.Error, ValueError):
        pass
    if data and packet_tag(data[0]) == 2:
        return "binary OpenPGP"
    return "other: " + UNSAFE.sub("?", data[:40].decode("latin-1"))


def main():
    repos = {}
    for path in sys.argv[1:]:
        with open(path) as f:
            repos |= {repo: row.get("release_id") for repo, row in json.load(f).items() if row.get("sig_any")}
    counts = {}
    for repo, release in sorted(repos.items()):
        if not release:
            print(f"{repo}: the survey names no release: run signatures.py again")
            continue
        try:
            assets = get(f"{API}/repos/{repo}/releases/{release}").get("assets", [])
        except (OSError, ValueError, AttributeError) as e:
            print(f"{repo}: {UNSAFE.sub('?', str(e))}")
            continue
        signatures = [a for a in assets if SIG.search(a.get("name", ""))]
        for asset in signatures:
            if asset.get("size", 0) > MAX_SIZE:
                kind = "too large to read"
            else:
                try:
                    kind = classify(get(asset["browser_download_url"], raw=True))
                except OSError as e:
                    kind = f"error {e}"
            print(f"{repo}: {UNSAFE.sub('?', asset['name'])}: {kind}")
            key = kind.split(":")[0]
            counts[key] = counts.get(key, 0) + 1
        if not signatures:
            print(f"{repo}: the release has no signature asset any more")
    print(counts)


if __name__ == "__main__":
    main()
