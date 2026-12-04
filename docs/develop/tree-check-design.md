# A check of the extracted tree by metadata: design

The design of work approved by the maintainer in December 2026, kept as the record of how it was planned. It is built:
the decision is [The tree is checked by metadata](../decisions/isolation/tree-check.md), and the behaviour is described
on [the filesystem view](../understand/isolation/filesystem.md#the-extracted-tree) and
[hashes and evidence](../understand/acquisition/evidence.md). Two things changed while building it: the snapshot is
taken before the hashes and after the clock has passed the newest change time (a change in the same clock tick would
otherwise go unseen), and the record holds one digest of the metadata rather than the entries.

## The problem

Before every start, `runner._prepare` hashes the stored AppImage (`store.sha256_file`) and the whole extracted tree
(`appimage.tree_digest`: every path, type, permission, content and link target). Both are CPU bound in OpenSSL's
SHA-256, so another language would not make them faster ([evidence](performance-evidence.md)):

- Obsidian 1.2 s and Joplin 2.2 s on a CPU without SHA extensions, about 2.6 ms per MB installed;
- two thirds of the time until Obsidian's window is drawn (1.60 s against 0.52 s without the hashes; 2.09 s against
  0.85 s from a cold cache).

## Who the check defends against

| Who | Can change the tree? | Caught today | Caught by metadata |
|---|---|---|---|
| The app itself | No: the tree is bound read-only at `/app` | | |
| Another jailed app | No: appjail's own files are never granted ([policy](../reference/policy.md)) | | |
| A process of the same user outside any jail | Yes, and it can also rewrite the recorded digest (`root.tree.sha256` sits next to the tree), the manifest or appjail itself | only when it does not rewrite the digest | the same |
| An accident: an edit, a sync or cleanup tool, a restored backup | Yes | yes | yes |
| Silent disk corruption (bit rot) on a filesystem without checksums, such as ext4 | Yes | yes | **no**, until the next full check |
| root: raw writes to the disk, a changed clock | Yes | yes | no; outside the threat model ("it trusts the platform", [the problem](../understand/problem.md#what-appjail-does-not-do)) |

The per-run hash is a check against accidents and corruption, not against a deliberate attacker. The check by metadata
gives up only the corruption between full checks.

## The check

**Recorded** right after extraction and after every full check, for every entry of the tree, links not followed: the
relative path, inode, size, mtime and ctime in nanoseconds, mode and link count. It is a file next to the tree, written
with `store.atomic_write`.

**Before every start**, walk the tree the same way and compare. On any difference (an entry added, removed or renamed,
or any field changed), hash in full as today:

- the full digest still matches: refresh the record and start (a store moved to another disk or restored from a backup
  changes every inode, so it costs one full hash, then is fast again);
- it does not match: extract again from the verified image, with the warning shown today.

**Why ctime carries the weight.** Every change to a file's content or metadata sets its ctime to the current time, and
an unprivileged process cannot set it back (`touch` and `utimensat` set only the access and modification times, and
change the ctime themselves). A swap for another file changes the inode, a hard link changes the link count and the
ctime, and writes through `mmap` update the times as well.

**Full checks still happen** after extraction, after `update`, whenever the metadata differs, and from time to time
(interval to be decided, below).

**Cost** ([evidence](performance-evidence.md#a-check-by-metadata-instead)): 1 to 8 ms for the Electron apps, cold cache
included; 69 to 186 ms for a tree of 20,000 small files.

## Limits to document

- Silent disk corruption between two full checks is not seen.
- On filesystems with coarse timestamps (NFS, FAT), a change in the same clock tick as the recording could keep the
  same ctime; the size and the inode still change in most cases.
- A root process, or the user changing the system clock, can defeat the check; both are outside the threat model.

## Code and documentation to change

- `appimage.py`: the record and the walk (next to `tree_digest`, which stays for the full check).
- `runner._prepare`: the metadata check first, the full check on a difference; `store.py`: the path of the record.
- The places that write the tree digest today: extraction in `runner._prepare` and the update flow.
- Docs: the filesystem view and hashes and evidence (behaviour), [the files reference](../reference/files.md) (the new
  file), a decision page with the threat table above, the limits, and the deferred row removed.

## Tests

- a file's content changed at the same size: noticed through the ctime;
- the mtime put back with `touch -d`: still noticed;
- a file swapped for another (new inode), a link re-pointed, an entry added or removed, a hard link made from outside:
  noticed;
- the store copied elsewhere (every inode new): one full hash that matches, the record refreshed, the next start fast;
- a full check that fails: the tree is extracted again, as today;
- the existing tamper tests (`test_runner.py`, the tamper test of `test_e2e.py`) still pass;
- `tests/bench/bench.py window` rerun: the time until Obsidian's first frame drops to the `skip` figure.

## Decisions of the maintainer

The three questions left open were decided in December 2026:

1. **How often the periodic full check runs:** every 30 days, besides extraction and `update`.
2. **An `appjail verify [NAME]` command** that runs the full check now (useful after a disk error or before trusting a
   restored backup): yes.
3. **The stored AppImage:** the same check by metadata (it is 20 to 40 % of the time: 0.46 s for Joplin); its full hash
   runs in the periodic check and in `verify`.
