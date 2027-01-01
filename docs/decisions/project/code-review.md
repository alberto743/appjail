# An automated reviewer, told the project's rules

*Decision on [the project](index.md).*

**Context.** The whole history was replayed in a separate repository, one pull request per release, and reviewed by
CodeRabbit. Of 564 distinct findings, 418 still held at the reviewed head. Most of them fell into a few recurring
classes:

- a read-modify-write of saved state without a lock or a single commit point;
- matching of text that a shell or a parser later interprets differently;
- error paths that fail open or leak descriptors;
- a loader so strict that a saved grant refused by a newer version cannot be removed;
- documentation that states a guarantee without its exceptions;
- tests that can pass without testing.

Each new feature had added instances of the same classes.

**Options.**

- Fix findings one at a time as they are reported.
- Fix them by class, and write each class down as a rule the code relies on.
- Drop the automated review.

**Decision.**

- Findings are fixed by class, in every place where the class occurs.
- Each class becomes a rule in [Rules the code relies on](../../develop/source-tour.md#rules-the-code-relies-on), with
  a test wherever a test can find violations.
- `.coderabbit.yaml` gives the reviewer those rules for each area of the repository. It names the documented limits
  as accepted choices, and leaves out generated material (`site/`, `vm/`).
- The maintainer's changes are reviewed in the replay repository before they are merged. On the public repository the
  reviewer sees only pull requests, which there come from contributors and from automation.
- The author of a change, agent or not, reviews it with the same blind spots that wrote it, and the author's tests share
  them. Neither the author's own review nor a passing suite replaces this one.
- Fixes are reviewed again, since they bring findings of their own. The review of a change stops when no major finding
  is open and each minor one is fixed, documented as a limit, or declined with its reason.
- A feature is reviewed before the next one starts, so that a class of defect is met once and not in every feature.
- What came of a finding is recorded in its pull request and in the message of the commit that fixes it. The findings
  of the history review and their verdicts were kept in the tree while they were worked on; they were removed when all
  were closed, and are in `coderabbit-review/` at commit `4b6bdf1`.

**Consequences.** A reported limit that the documentation already states is not a defect; one it does not state is a
documentation defect. The rules table grows when a new class appears.
