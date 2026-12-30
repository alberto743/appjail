# The filesystem view

*Part of [Isolation](index.md). Previous: [bubblewrap](bubblewrap.md). Next: [seccomp](seccomp.md).*

## What it is

Inside its jail an app sees a filesystem that appjail assembled for it in a new mount namespace. Nothing of your
filesystem is visible unless it was placed there, and each piece is placed read-only unless there is a reason for it to
be writable.

| Path in the jail | What it is | Access |
|---|---|---|
| `/usr`, `/bin`, `/sbin`, `/lib`, `/lib32`, `/lib64` | the host's system directories, so the app's libraries and helper programs can be found ([below](#the-hosts-system-directories)) | read-only |
| `/etc` | only fonts, the dynamic linker's cache and configuration, the local time, `alternatives`; with `network`, the files that name resolution and TLS need (`hosts`, `nsswitch.conf`, `resolv.conf`, `ssl`, CA certificates); with `gpu`, the Vulkan and GLVND configuration; a generated `passwd` and `group` | read-only |
| `/app` | the extracted AppImage | read-only |
| `/home/app` | the app's private home, kept between runs in `~/.local/share/appjail/apps/NAME/home` | read-write |
| `/tmp`, `/run` | empty, private, discarded when the app exits; with `schemes`, `/run/appjail-link`, the [link relay](../desktop/menu-entries.md)'s queue | read-write |
| `/run/user/UID` | the runtime directory: only the Wayland socket and, per grant, the audio sockets, the filtered D-Bus socket, the filtered accessibility bus socket and the portal's document folder | as granted |
| `/proc`, `/dev` | the jail's own process list; basic devices only, plus GPU and camera nodes when granted | |
| folders and files you grant | at the same path, or under `/home/app` for paths in your home | read-only unless `:rw` |

The app's working directory is its home, and `HOME` points there, so an app that writes its settings to
`~/.config/...` writes them into its private home and finds them again the next time.

Everything else of yours (your home, your documents, other apps, appjail's own data and manifests) does not exist in
the app's world.

## Why it matters

Most of what a malicious program would want from you is in files: credentials, keys, browser sessions, documents, the
history of your shell. Equally important is what it would *write*: a program that can add a line to `~/.bashrc`, drop a
file in `~/.config/autostart` or `~/.local/bin`, or install a systemd user unit gets to run again later, outside any
sandbox. The filesystem view decides both.

## How appjail uses it

### The extracted tree

AppImages are normally mounted with FUSE, which does not work well inside user namespaces. appjail instead extracts the
AppImage once, in a [helper jail](index.md#helper-jails) with no network, validates the result (no device files, no
set-id bits, an `AppRun` that resolves inside the tree) and records a hash of the whole tree. Other symbolic links may
point anywhere: neither the check nor the hash follows them (the search for the menu icon follows a link, but only
inside the tree), and in the jail they lead only to what the app may see. The hash covers every path, type, permission,
content and link target. The stored AppImage must still match its pinned hash, or appjail refuses to run it; and the
tree must still match its recorded digest, or appjail extracts it again from the verified image, with a warning. A tree
that fails this check is never run.

Hashing everything takes seconds for a large app, so it is not done before every start
([decision](../../decisions/isolation/tree-check.md)). After each full check appjail records the metadata of the
AppImage and of every entry of the tree (inode, size, times, mode, link count); before a start it compares them, which
takes milliseconds. Any change to a file sets its change time, which a program cannot put back, so a difference sends
the start to the full check. The full check also runs after extraction, after `update`, and when the last one is 30
days old.

### Granting folders and files

You can give an app a folder (`perms APP --add-dir ~/Documents/notes`, read-only; `:rw` for read-write), a folder for
one run only (`run APP --dir PATH`), or a single file for one run (`run APP --file PATH`, which also passes its path in
the jail to the app). Opening a file from the desktop's menu entry does the same as `--file`. A path in your home
appears at the same place under `/home/app`; a path elsewhere appears at the same path.

Some paths are never granted, whatever the mode. They fall into four groups; the complete lists are in
[the policy reference](../../reference/policy.md#paths-that-are-never-granted).

- **Secrets**: `~/.ssh`, `~/.gnupg`, cloud, container and package-registry credentials, password stores, messaging
  sessions, browser profiles, mail, shell histories, and any folder that contains one of these places, such as
  `~/.config` (grant a subfolder instead). Below your home, also a path you name that ends like a key file (`*.pem`,
  `*.kdbx`, ...); a folder is not searched for such files, so one inside a folder you grant is visible.
- **Too broad**: `/`, your home and its parents, `~/.config`, `~/.local`, `~/.cache`, and the system trees (`/etc`,
  `/usr`, `/proc`, `/run`, ...).
- **Shared temporary directories**, `/tmp` and `/var/tmp`. Programs keep their unix sockets there (the X server's,
  tmux's, agents'), and a bind mount does not stop a process from *connecting* to a socket, even read-only. A single
  regular file there can still be granted: a file carries no socket.
- **appjail's own files**, which hold the pins and the manifests.

Other paths are refused **read-write** only, because something outside the jail later runs or decodes what is written
there: `~/.local/bin`, `~/.local/lib` (where your Pythons, appjail's included, look for modules), autostart entries,
systemd units, menu entries, icon themes, thumbnailers, file-manager scripts, and shell, editor and tmux startup files;
and the toolkit settings, themes and fonts your other apps apply, which the desktop parses outside any jail. A folder
that holds such a file counts as the file: `~/.config/git` is refused read-write because git reads
`~/.config/git/config`. Read-only grants of these remain possible.

There is no override. The way around a refusal is always a narrower grant.

### The host's system directories

`/usr`, `/bin`, `/sbin` and `/lib*` are the host's own, bound read-only. Apps are built for many systems and find their
libraries, loader, keyboard layouts, fonts, locales and helper programs there; appjail has no runtime of its own to put
in their place. What follows from it, measured in the Debian guest
([the evidence](../../develop/host-view-evidence.md)):

- **An app can run any program of the host in those directories**, for example `ln`, `bash`, `perl` or `strace`, as the
  jail's user, with the jail's namespaces, no network unless granted, no new privileges and the system-call filter. Real
  AppImages do: their start-up scripts call `ln`, `bash`, `dirname`, `readlink`, `basename` and `env`, GTK's image
  library on Ubuntu and Fedora runs `bwrap` and a loader in `/usr/libexec`, and htop starts `strace` for one of its
  screens.
- **An app can list what is installed**: the programs (about a thousand in `/usr/bin` of a desktop system), the menu
  entries in `/usr/share/applications`, the package names in `/usr/share/doc`, every library file with its version, and
  the distribution and release (`/usr/lib/os-release`). It cannot read your files, your `/etc` beyond the entries above,
  or other users' data.
- **Its behavior depends on the host**: a different system has different libraries and programs.

appjail keeps this view. Narrowing it was tried with four variants and traced runs of four real apps, and no variant was
both safe to make the default and cheap: a fixed short list of programs breaks Galculator and ImageMagick, a per-app
list works only for what was recorded, and a view of traced files alone needs a thousand mounts per app and still failed
one app. Hiding programs would also not hide the package names or library versions, which the apps need. See
[Narrowing the host's system view](../../decisions/isolation/host-view.md).

### Grants are bound by descriptor

A check made on a path and a bind made later on the same path are two lookups, and between them a symbolic link can be
swapped in: the check approves `~/Documents/notes`, then a component is replaced with a link to `~/.ssh`, and the bind
follows the link. This is a classic *time-of-check to time-of-use* race, and it was a real flaw in Flatpak
(CVE-2024-42472).

appjail opens each granted path once, then makes every check on the file it actually opened, through its descriptor:
its type, where it really is, whether that place is allowed. It then passes the descriptor itself to bubblewrap
(`--bind-fd`, `--ro-bind-fd`, added in bubblewrap 0.10 for this purpose), so the bind uses exactly the file that was
checked, whatever happens to the path afterwards.

With `network`, the jail starts inside a network namespace made by `pasta`, which closes every inherited descriptor. A
small wrapper between `pasta` and bubblewrap then opens each path again and refuses to start unless it is the same file
(same device and inode) that was checked; appjail keeps its own descriptors open meanwhile, so those numbers cannot be
reused by another file.

## Connections

- [bubblewrap](bubblewrap.md) builds the view; [namespaces](namespaces.md) make it the only one the app has.
- The runtime directory's contents depend on other grants: the Wayland socket for the window, the audio sockets, the
  filtered D-Bus socket, the document portal.
- The portal file chooser is the other way to give an app a file: you pick it in a dialog the app does not control,
  and the app gets that file alone.
- The [network namespace](namespaces.md) is why `/tmp` is not the only place sockets hide: abstract sockets live in
  the network namespace, which [Landlock](landlock.md) covers.
- Decision: [Extract, never mount](../../decisions/isolation/extraction.md).
- Decision: [Paths that are never granted](../../decisions/isolation/refused-paths.md).
- Decision: [Grants bound by descriptor](../../decisions/isolation/grants-by-descriptor.md).
- Decision: [Narrowing the host's system view](../../decisions/isolation/host-view.md).

## Limits

- What you grant, the app can read, and with `:rw` change or delete.
- The system directories are readable and their programs can be run by the app: they hold no secrets of yours, but they
  reveal what software is installed, with its versions ([above](#the-hosts-system-directories)).
- A file granted read-write with `--file` cannot be replaced, only rewritten in place: apps that save by writing a new
  file and renaming it over the old one fail on such a file. Grant its folder, or use the portal file chooser.
- A folder whose path contains `:` cannot be granted (the character separates the mode).
- `/run` is a system tree and is refused whole, except a mount point below your own `/run/media/USER` (where udisks
  mounts removable media on Fedora; Debian and Ubuntu use `/media/USER`) and what is inside it, while a volume is
  mounted there: the directory left at that place when the drive is gone is refused at launch. See
  [removable media](../../guide/files.md#removable-media-usb-drives-sd-cards).
- A secret is recognized by its place and, below your home, by its file name, never by its content. Both are those of
  the real file, after symbolic links are resolved.
  A key file kept in an ordinary folder you grant is visible to the app, and outside your home the name is not checked.
- The private home is persistent and is deleted only by `appjail remove`, or by `appjail reset`, which keeps the app;
  an app can keep state there between runs, as any app does.
- Silent disk corruption of the stored AppImage or the extracted tree is seen at the next full check (at most 30 days
  later), not at the next start, since a start compares only metadata. On a filesystem without a real change time (FAT,
  some network filesystems) the comparison is weaker. A process of your user outside any jail that holds a file of the
  tree mapped writable may change it without a new change time; that too waits for the next full check
  ([decision](../../decisions/isolation/tree-check.md)).

## References

- MITRE, [CWE-367: Time-of-check Time-of-use (TOCTOU) Race Condition](https://cwe.mitre.org/data/definitions/367.html).
- Flatpak security advisory
  [GHSA-7hgv-f2j8-xw87](https://github.com/flatpak/flatpak/security/advisories/GHSA-7hgv-f2j8-xw87) (CVE-2024-42472): a
  symbolic link swapped into a persistent directory let a Flatpak app reach host files; the fix introduced bubblewrap's
  `--bind-fd`.
- Linux manual pages [unix(7)](https://man7.org/linux/man-pages/man7/unix.7.html) (unix sockets, which a process can
  connect to when it can see their path), [open(2)](https://man7.org/linux/man-pages/man2/open.2.html) (`O_PATH`) and
  [symlink(7)](https://man7.org/linux/man-pages/man7/symlink.7.html).
- AppImage documentation, [FUSE](https://docs.appimage.org/user-guide/troubleshooting/fuse.html): why AppImages are
  normally mounted, and how they run without FUSE.
