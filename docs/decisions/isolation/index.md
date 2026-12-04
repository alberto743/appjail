# Isolation

Decisions about the jail an app runs in. How it works is explained in
[Isolation](../../understand/isolation/index.md).

| Decision | Covers |
|---|---|
| [bubblewrap, not Firejail or sas](bubblewrap.md) | the sandbox engine, and the tools rejected for it |
| [Extract, never mount](extraction.md) | AppImages are extracted, never mounted or run outside a jail |
| [The tree is checked by metadata](tree-check.md) | what a start checks, and when the AppImage and the tree are hashed in full |
| [Nothing granted by default](default-grants.md) | a new app gets only a window |
| [Paths that are never granted](refused-paths.md) | the paths no grant can reach, with no override |
| [Grants bound by descriptor](grants-by-descriptor.md) | the race between checking a path and binding it |
| [A seccomp deny list](seccomp.md) | which system calls are refused, and how |
| [Landlock for abstract sockets only](landlock.md) | Landlock is used for abstract sockets only |
| [Environment variables in the manifest](environment.md) | the `[env]` table, and the names it refuses |
| [The jail ends with its command](lifetime.md) | when a jail ends, and the `linger` permission |
| [An app's terminal output is cleaned unless granted](terminal-output.md) | control sequences from an app, the `raw_terminal` permission |
| [Debuggers need the `devel` permission](debugging.md) | `ptrace` and one `personality` value for tracers and debuggers; `perf` stays refused |
| [Memory, CPU and process limits come from a systemd scope](resource-limits.md) | the `memory_max`, `cpu_quota` and `tasks_max` permissions |
| [No change under a running app](app-lock.md) | the per-app locks; `remove` and `reset` refuse while the app runs |
| [Narrowing the host's system view](host-view.md) | studied, not built: what narrowing `/usr` breaks and hides |
