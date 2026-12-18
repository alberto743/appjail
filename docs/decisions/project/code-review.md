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
  as accepted choices, and leaves out generated and recorded material (`site/`, `vm/`, `coderabbit-review/`).
- Changes are reviewed in the replay repository before they are merged, so the public repository receives no review
  traffic.
- The findings and their verdicts are kept in `coderabbit-review/`.

**Consequences.** A reported limit that the documentation already states is not a defect; one it does not state is a
documentation defect. The rules table grows when a new class appears.

**Revisit when** the reviewer is enabled on the public repository itself.
