# The tree is checked by metadata, and hashed in full from time to time

*Decision on [isolation](index.md).*

**Context.** Before every start, appjail hashed the stored AppImage against its pin and the whole extracted tree against
the digest recorded after extraction. Both are bound by SHA-256 in OpenSSL, so another language would not make them
faster: Obsidian 1.2 s and Joplin 2.2 s on a CPU without SHA extensions, two thirds of the time until Obsidian's window
is drawn ([evidence](../../develop/performance-evidence.md)). What the per-run hash defends against:

| Who | Can change the tree? | Caught by the full hash | Caught by metadata |
|---|---|---|---|
| The app itself | No: the tree is bound read-only at `/app` | | |
| Another jailed app | No: appjail's own files are never granted ([policy](../../reference/policy.md)) | | |
| A process of the same user outside any jail | Yes, and it can also rewrite the recorded digest, the manifest or appjail itself | only when it does not rewrite the digest | the same, except writes through a shared mapping it already holds (below): not until the next full check |
| An accident: an edit, a sync or cleanup tool, a restored backup | Yes | yes | yes |
| Silent disk corruption on a filesystem without checksums, such as ext4 | Yes | yes | no, until the next full check |
| root: raw writes to the disk, a changed clock | Yes | yes | no; outside the threat model |

The per-run hash is a check against accidents and corruption, not against a deliberate attacker.

**Options.** Keep hashing everything before every start; hash in parallel or in native code (still bound by SHA-256);
compare metadata and hash only when it differs; a Merkle tree of per-file hashes.

**Decision.** A full check (the AppImage against its pin, the tree against its digest) runs after extraction, after
`update`, whenever the metadata differs, and when the last one is 30 days old or more (or in the future: a clock set
back). It starts with a snapshot of the metadata of the AppImage and of every entry of the tree, links not followed: the
path, inode, size, modification and change times in nanoseconds, mode and link count. When the check passes, one SHA-256
of that snapshot is recorded in `root.check.json` with the pin and the time. Before every start, appjail takes the
metadata again and compares; when it is the same, nothing is hashed. On any difference the full check runs as before:
a match refreshes the record, a mismatch refuses the AppImage or extracts the tree again from the verified image.
`appjail verify [APP]` runs the full check on demand, after a disk error or a restore from a backup.

The change time carries the weight: writing to a file or changing its inode information sets it to the current time
([inode(7)](https://man7.org/linux/man-pages/man7/inode.7.html)), including writes through a shared mapping
([mmap(2)](https://man7.org/linux/man-pages/man2/mmap.2.html)), and setting the other times sets it as well
([utimensat(2)](https://man7.org/linux/man-pages/man2/utimensat.2.html)), so an unprivileged process cannot put it back.
A file swapped for another has a new inode; a hard link changes the link count. One exception: for writes through a
shared mapping, [mmap(2)](https://man7.org/linux/man-pages/man2/mmap.2.html) promises only that the times "will be
updated after a write to the mapped region, and before a subsequent msync(2)", not at each write, so a process that
mapped a file writable before the snapshot may change it again without a new change time. Only a process of the same
user outside any jail can map the tree writable (a jail binds it read-only), and that process can already change the
manifest or appjail itself; such a change is caught by the next full check, not at the next start.

The kernel stamps change times from a clock that moves in ticks of 1 to 10 ms, so a change in the same tick as the
snapshot could keep every field the same; Git calls such entries racily clean
([racy-git](https://git-scm.com/docs/racy-git)). The snapshot is therefore taken before the hashes, so a change made
while they run is never recorded as verified, and only once the clock has passed the newest change time in the tree by
50 ms; right after an extraction that is a wait of up to 50 ms. A change time more than a second ahead of the clock
(a clock set back) is not waited for: no record is written and the next start makes the full check. When the tree is
extracted again after the hash, the new snapshot is kept only if the AppImage's metadata is still what it was before
the hash; a full check that fails removes the record.

One flat digest, not a Merkle tree: a Merkle tree tells which entry changed, so that only it is hashed or repaired, but
appjail never repairs part of a tree (a changed tree is extracted again whole), and the usual cause of a difference, a
store copied or restored, gives every entry a new inode, so a Merkle tree would hash everything too.

**Consequences.** A start hashes nothing in the usual case: the check costs 1 to 8 ms for the Electron apps and 69 to
186 ms for a tree of 20,000 small files, instead of seconds. A store copied or restored from a backup costs one full
check, then is fast again. Silent disk corruption between two full checks is not seen until the next one. A filesystem
that keeps coarser times on disk than in memory changes them when a file leaves the cache, which costs a full check, not
safety. A filesystem without a real change time (FAT, some network filesystems) weakens the check; appjail's data
directory belongs on a native Linux filesystem.

**Revisit when** a supported filesystem stamps change times so coarsely that the 50 ms guard is not enough, or appjail
needs to name the entries that changed.
