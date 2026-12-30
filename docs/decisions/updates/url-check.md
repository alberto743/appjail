# URL apps are checked by sampling

*Decision on [updates](index.md).*

**Context.** An app added with `--url` has no release metadata: the only way to know whether it changed is to look at
the file. Downloading hundreds of megabytes at every check is wasteful, and most servers support conditional and ranged
requests.

**Decision.** `update` tries the cheapest test first, and each step either ends the check or leads to the next: a
conditional request for the first bytes with the stored `ETag` and `Last-Modified` (`304` means unchanged); then ranged
requests for fixed windows (the filesystem's superblock, the middle and the end, about 130 KB), hashed together and
compared, with the size, to the fingerprint recorded at install. Every window is asked with `If-Range` (the strong
`ETag` of the first answer, else its `Last-Modified`), so a file replaced during the check is answered in full, not
mixed into the fingerprint. When the first answer has neither, each later one must only cover the window asked for in a
file of the same size: a file replaced by one of that size during the check can give a mixed fingerprint, and in the
worst case the installed one, until the next check. A strong `ETag` also counts as different, even when the windows
match, if the recorded one is strong too and is another. Anything different, or a server that does not answer ranges,
means one full download in the jail, after
asking; when its hash is the installed one, only the validators are recorded. A changed file is a candidate keyed by its
hash and goes through the quarantine; the candidate is kept on disk and installed from there, after a last conditional
request confirms the server still serves it. `--verify` downloads a waiting candidate again and compares it,
without shortening its quarantine; with no candidate waiting, or when the server is seen to serve the installed file, it
changes nothing.

**Consequences.** The fingerprint detects a new version; it is not an integrity check. A change confined to bytes it
does not sample, with the same size and validators, is seen only by a full download. A tier 4 URL app (added with a
hash) stays tier 4 only when `update` is given the new hash with `--sha256`, at every run until the new file is
installed; otherwise a changed file is blocked, before a download when the cheap tests show the change. (During the
quarantine of a candidate, a run without `--verify` against a server without ranges only reports the wait, with the hash
or without.)
