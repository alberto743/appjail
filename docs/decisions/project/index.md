# Project

Decisions about the platform appjail supports, its interface, and how it is built, released and maintained.

| Decision | Covers |
|---|---|
| [x86-64, Debian 13, Ubuntu 26.04 and Fedora 45](platform.md) | supported systems, and the paused arm64 work |
| [A window over the command line](gui.md) | the tkinter front end |
| [A drawn theme for the window](gui-look.md) | its look, dark mode and app icons |
| [One output vocabulary, errors on stderr](output.md) | how commands print |
| [Vulnerability reports through GitHub](security-reports.md) | the reporting channel and supported versions |
| [Release tooling pinned by hash](build-pins.md) | the build of a release |
| [Workflows pinned and kept narrow](workflows.md) | GitHub Actions, the CI runner |
| [Release notes: highlights and a list](release-notes.md) | the maintainer's text in the tag, then the commits by the files they touch |
| [Commit messages checked for personal data](commit-hygiene.md) | the hook and the CI check |
| [No compatibility promise before 1.0](compatibility.md) | saved state across versions, downgrades and older layouts |
| [An automated reviewer, told the project's rules](code-review.md) | CodeRabbit, its settings and how its findings are fixed |
| [Related projects](related-projects.md) | other tools that cover parts of the same need |
| [Flatpak compared](flatpak-comparison.md) | the security and functional gaps with Flatpak |
