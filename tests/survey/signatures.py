# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Survey a random sample of the appjail-db catalog for the evidence its GitHub releases carry.

Not a test: run it by hand in a test guest, never on the host (it uses the network). It reads the catalog from
raw.githubusercontent.com (not counted by GitHub's API limit), draws a seeded sample of its `github:` apps, and asks the
API for each repository's latest releases: one request per repository, from the 60 an hour an unauthenticated client
has (a token in GITHUB_TOKEN raises the limit to 5000; it is sent to api.github.com only). It reads only the names and
digests of release assets, and downloads no binary. It answers one question: how many
apps that ship AppImages publish a detached signature, a Sigstore bundle or a hash list, and how many of the
signed ones lack a GitHub build attestation (which is tier 1 and needs no GPG tier).

    python3 tests/survey/signatures.py [--sample N] [--seed N] [--attest N] [--json FILE]

What it cannot see: a signature embedded in the AppImage itself (its `.sha256_sig` and `.sig_key` sections) needs the
file; a signature or hash given on a web page or in the release notes; signed tags. The result is a lower bound.
"""

import argparse
import json
import os
import random
import re
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit

CATALOG = "https://raw.githubusercontent.com/alberto743/appjail-db/main/catalog.json"
API = "https://api.github.com"
SIG = re.compile(r"\.(asc|sig|minisig|gpg|sign)$", re.IGNORECASE)
SIGSTORE = re.compile(r"\.(sigstore(\.json)?|intoto\.jsonl|pem|cert|bundle)$", re.IGNORECASE)
SUMS = re.compile(r"(sha256|sha512|sha1|md5|checksums?|sums)[^/]*$", re.IGNORECASE)
UNSAFE = re.compile(r"[^\x20-\x7e]")


def request(url):
    """A request for `url`, with the token only for the API's host, and not for a host the API redirects to."""
    out = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "survey"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and urlsplit(url).scheme == "https" and urlsplit(url).hostname == "api.github.com":
        out.add_unredirected_header("Authorization", f"Bearer {token}")
    return out


def get(url):
    with urllib.request.urlopen(request(url), timeout=30) as reply:
        return json.load(reply)


def classify(release):
    """What one release carries, from its asset names."""
    assets = release.get("assets", [])
    raw = [a.get("name", "") for a in assets]
    names = [UNSAFE.sub("?", n) for n in raw]
    images = [a for a in assets if a.get("name", "").lower().endswith(".appimage")]
    image_names = {a["name"] for a in images}
    return {
        "appimage": bool(images),
        "digest": any(a.get("digest") for a in images),
        "sig_paired": any(SIG.search(n) and n.rsplit(".", 1)[0] in image_names for n in raw),
        "sig_any": any(SIG.search(n) for n in names),
        "sig_exts": sorted({SIG.search(n).group(1).lower() for n in names if SIG.search(n)}),
        "sigstore": any(SIGSTORE.search(n) for n in names),
        "sums": any(SUMS.search(n) and not SIG.search(n) for n in names),
        "image_digest": next((a["digest"] for a in images if a.get("digest")), None),
    }


def survey(repo):
    releases = [r for r in get(f"{API}/repos/{repo}/releases?per_page=5") if not r.get("draft")]
    for release in releases:  # the latest release that has an AppImage
        info = classify(release)
        if info["appimage"]:
            info["release_id"] = release["id"]  # sigformat.py looks at this one
            return info
    return {"appimage": False}


def attested(repo, digest):
    """True or False as the API answers (an empty list is no attestation), None when it could not be asked."""
    try:
        return bool(get(f"{API}/repos/{repo}/attestations/{digest}").get("attestations"))
    except urllib.error.HTTPError as e:
        return False if e.code == 404 else None
    except (OSError, ValueError, AttributeError) as e:  # the network, or an answer that is not the documented object
        print(f"{repo}: no answer about attestations: {str(e)[:60]}", file=sys.stderr)
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--attest", type=int, default=10, help="most attestation lookups")
    ap.add_argument("--json")
    args = ap.parse_args()

    with urllib.request.urlopen(CATALOG, timeout=60) as reply:
        catalog = json.load(reply)
    apps = catalog["apps"]
    kinds = {}
    for app in apps:
        kind = (app.get("source") or "none:").partition(":")[0]
        kinds[kind] = kinds.get(kind, 0) + 1
    print(f"catalog revision {str(catalog.get('revision'))[:12]}: {len(apps)} apps; sources {kinds}")
    github = sorted({a["source"].partition(":")[2] for a in apps if (a.get("source") or "").startswith("github:")})
    print(f"{len(github)} distinct GitHub repositories")
    sample = random.Random(args.seed).sample(github, min(args.sample, len(github)))

    rows = {}
    for repo in sample:
        try:
            rows[repo] = survey(repo)
        except urllib.error.HTTPError as e:
            rows[repo] = {"error": e.code}
            if e.code in (403, 429):
                print("rate limit reached; stopping", file=sys.stderr)
                break
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            rows[repo] = {"error": str(e)[:60]}

    done = [r for r in rows.values() if "error" not in r]
    images = [r for r in done if r["appimage"]]
    print(f"\nsampled {len(rows)}; answered {len(done)}; with an AppImage in the latest releases: {len(images)}")
    for key, label in (("digest", "GitHub digest on the AppImage (tier 3)"),
                       ("sig_paired", "a detached signature named after an AppImage"),
                       ("sig_any", "any .asc/.sig/.minisig/.gpg/.sign asset"),
                       ("sigstore", "a Sigstore bundle or certificate asset"),
                       ("sums", "a checksum list")):
        print(f"  {sum(1 for r in images if r.get(key)):3d}  {label}")

    signed = [repo for repo, r in rows.items() if r.get("sig_any")]
    lookups = 0
    for repo in signed:
        digest = rows[repo].get("image_digest")
        if not digest or lookups >= args.attest:
            continue
        lookups += 1
        rows[repo]["attested"] = attested(repo, digest)
    print("\nrepositories with a signature asset:")
    for repo in signed:
        r = rows[repo]
        print(f"  {repo}: {','.join(r['sig_exts'])} paired={r['sig_paired']} sigstore={r['sigstore']} "
              f"attested={r.get('attested', 'not looked up')}")
    if args.json:
        with open(args.json, "w") as f:
            json.dump(rows, f, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
