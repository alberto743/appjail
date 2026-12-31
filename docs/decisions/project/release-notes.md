# Release notes: highlights and a list

*Decision on [the project](index.md).*

**Context.** Most work reaches `main` without a pull request (single commits, or local branches merged with a merge
commit), so GitHub's generated release notes, which list pull requests, would be nearly empty. Commit subjects follow no
fixed prefix.

**Decision.** The notes have two parts.

- **Highlights, written by the maintainer**: the text of the annotated tag. It says what is new, what behaves
  differently and what the user must do. A tag without text gives notes without this part.
- **The list, made by a script**: the commits since the previous tag, without merge commits, grouped by the files they
  touch: Security (the security modules, or a security subject), Interface (the CLI and the window), Logic (the rest of
  the source), Documentation, Tests, Other. Commits that touch only the project's working records (the settings of a
  coding agent, the review findings once kept in the tree) are left out. Commits that came through a pull request are
  left to GitHub's generated notes, which follow the labels in `.github/release.yml`.

**Why both.** The list alone was used up to 0.7.3. It is complete, but a release of a hundred commits does not tell a
user what to do after upgrading. The text is in the tag, so it cannot drift from the release it describes.

**Rejected.** Grouping by subject prefix (most of the history would land in "Other"); a changelog file (it drifts from
the tags).
