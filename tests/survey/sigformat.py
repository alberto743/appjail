# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Say which format the signature assets of the repositories found by signatures.py are in.

Not a test: run it by hand in a test guest, never on the host (it uses the network). Give it the JSON files that
`signatures.py --json` wrote; for each repository with a signature asset it asks the API for the latest releases (one
request each, from the 60 an hour) and downloads the signature files only when they are small (at most 4 KiB), never
an AppImage. A file is read as data and classified by its first bytes, never run or parsed further:

    armored GPG     starts with `-----BEGIN PGP SIGNATURE-----`
    minisign        starts with `untrusted comment:`, or is its base64 (what the Tauri updater publishes)
    binary OpenPGP  the first byte is the header of a signature packet (tag 2)
    other           anything else, with the first bytes shown (printable ones only)

    python3 tests/survey/sigformat.py SURVEY.json [SURVEY.json ...]
"""

import base64
import binascii
import json
import re
import sys
import urllib.request

API = "https://api.github.com"
SIG = re.compile(r"\.(asc|sig|minisig|gpg|sign)$", re.IGNORECASE)
MAX_SIZE = 4096
UNSAFE = re.compile(r"[^\x20-\x7e]")


def get(url, raw=False):
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "survey"})
    with urllib.request.urlopen(request, timeout=30) as reply:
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
    repos = set()
    for path in sys.argv[1:]:
        with open(path) as f:
            repos |= {repo for repo, row in json.load(f).items() if row.get("sig_any")}
    counts = {}
    for repo in sorted(repos):
        try:
            releases = [r for r in get(f"{API}/repos/{repo}/releases?per_page=5") if not r.get("draft")]
        except OSError as e:
            print(f"{repo}: {e}")
            continue
        found = False
        for release in releases:
            assets = [a for a in release.get("assets", []) if SIG.search(a.get("name", "")) and a.get("size", 0) <= MAX_SIZE]
            if not assets:
                continue
            for asset in assets[:2]:
                try:
                    kind = classify(get(asset["browser_download_url"], raw=True))
                except OSError as e:
                    kind = f"error {e}"
                print(f"{repo}: {UNSAFE.sub('?', asset['name'])}: {kind}")
                key = kind.split(":")[0]
                counts[key] = counts.get(key, 0) + 1
            found = True
            break
        if not found:
            print(f"{repo}: no small signature asset in the latest releases")
    print(counts)


if __name__ == "__main__":
    main()
