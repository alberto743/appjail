# Evidence tiers, without a GPG tier

*Decision on [acquisition](index.md).*

**Context.** A hash proves that bytes are unchanged; it says nothing about who produced them. Different releases come
with different evidence: a build attestation, a digest published by GitHub, a hash given on a web page, or nothing.
Treating them alike either overstates weak evidence or refuses most apps.

**Decision.** Every app records an *evidence tier*: 1 for a verified build attestation, 3 for GitHub's per-asset
digest matching the download, 4 for trust on first use (a GitHub asset without a digest, anchored by the pinned owner
account; or a file or URL whose hash the user gave with `--sha256`), 5 for the bytes alone. An update that would lower
the tier is blocked. Tier 2 is reserved for signatures by a pinned GPG key and is not implemented.

**Why no GPG tier.** A signature proves a key, not its owner, so the first `add` would still trust the key's
fingerprint on first use. It would need a per-app fingerprint pin, a jailed `gpgv`, update rules (a new key blocks, a
missing signature is a downgrade) and a place to find the signature file. Attestations cover the projects that build
on GitHub, and the quarantine hash covers those that do not.

**What the catalog shows (December 2026).** A survey of two random samples of the `appjail-db` catalog (10,292 apps with
a `github:` source, 10,186 distinct repositories), made with `tests/survey/signatures.py`: the names and digests of the
assets of each repository's latest releases, read through the API; no binary downloaded. 86 repositories in the samples
ship an AppImage.

| Evidence next to the AppImage | Repositories | Share (95 % interval) |
|---|---|---|
| a GitHub digest on the AppImage (tier 3 is possible) | 77 | 90 % (81–95 %) |
| a checksum list | 27 | 31 % (23–42 %) |
| any asset ending `.asc`, `.sig`, `.minisig`, `.gpg` or `.sign` | 17 | 20 % (13–29 %) |
| a signature asset named after the AppImage (`NAME.AppImage.sig`) | 12 | 14 % (8–23 %) |
| a Sigstore bundle or certificate asset | 1 | 1 % |

- **No GPG signature of an AppImage was seen.** The signature files of the 17 repositories were then downloaded (the
  small ones only, at most 4 KiB, never an AppImage; `tests/survey/sigformat.py`) and sorted by their first bytes:
    - 13 repositories publish `NAME.AppImage.sig` files in **minisign** format (base64 text starting `untrusted
      comment:`), the updater signature of a toolkit such as Tauri, made for the app's own updater and checked against a
      key built into the app, not against one the user holds;
    - 1 publishes an armoured GPG signature, `Release.gpg`, which signs the index of a package repository, not the
      AppImage;
    - 3 publish signature files of other kinds for other files (a signed installer script and an update manifest, a
      pair of signed archives for a Docker image).

  So none of the 86 repositories signs its AppImage with GPG: at most about 4 % of such repositories do (95 % upper
  bound for 0 of 86). The formats were told apart by their first bytes only; no signature was verified.
- **Most signed releases have no attestation.** Of the 17 repositories with a signature asset, 3 had a build
  attestation for the latest AppImage and 14 did not. That is the case a GPG tier would serve, but it needs a signature
  made with a key whose owner appjail can know, and the data does not show one.
- **A checksum list is more common than a signature, and gives no more.** It is published by the same account as the
  AppImage, so it proves nothing the GitHub digest (90 %) does not.
- **A lower bound.** The survey cannot see a signature embedded in the AppImage itself (its `.sha256_sig` and
  `.sig_key` sections need the file), one given on a web page or in the release notes, or a signed tag. It reads the
  latest five releases of each repository and the catalog's own choice of apps. Samples of 40 and 48 repositories
  leave the intervals wide; the point is the order of magnitude, not the percentage.

**Consequences.** Most AppImages reach tier 3 or 4, which proves "unchanged, from the same account", not "safe".
Containment is what limits the rest.

**Revisit when** a wanted app signs its releases with GPG and has no GitHub attestation, or a larger run of the survey
(a token raises the API limit; run it in a guest) finds armoured or binary GPG signatures next to AppImages in more than
a few percent of the repositories. Before building, decide how the fingerprint would reach the user other than from the
repository that publishes the signature. The minisign signatures that most signed releases carry are a different
case: the key is the app's, built into its updater, and a tier for them would need the same pin and the same answer.
