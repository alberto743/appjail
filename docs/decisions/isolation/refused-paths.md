# Paths that are never granted

*Decision on [isolation](index.md).*

**Context.** A folder grant is the most common way to widen a jail, and the easiest to get wrong: granting `~/.config`
to share one application's settings also grants every other application's tokens.

**Decision.** A fixed policy refuses the known places of credentials and secrets, folders that contain those places,
paths below the home that are named like key files, over-broad folders, system
trees, shared temporary directories and appjail's own files in every mode, and places where a written file would later
run or be decoded outside the jail, or change how your other apps look, in read-write mode ([the filesystem
view](../../understand/isolation/filesystem.md)). There is no option to override it. The policy knows places and names,
not contents: a secret kept in an ordinary folder is not recognized.

One exception is made to the system trees: the mount points of removable media below the user's own `/run/media/USER`,
where udisks mounts drives on Fedora (Debian and Ubuntu use `/media/USER`, which is not a system tree). The rest of
`/run` holds the user's session bus, sockets and keyring, so it stays refused, as do `/run/media` and `/run/media/USER`
themselves and another user's directory there. The name is checked when the app starts, against the account running it;
a stored entry or a typed path is accepted for any name, because the policy does no I/O. At start the LABEL directory
must also be a mount point and the granted path must not be on the file system of `/run/media/USER`: with the drive
unplugged, the directory left at its place is part of `/run`, and the grant is refused.

**Consequences.** Some legitimate grants need a narrower path. An override would turn every refusal into a question of
whether to type it, which is the kind of decision [principle
7](../../understand/principles.md#7-you-decide-with-the-facts-in-front-of-you) says a warning cannot make.
