# Catalogs are strict data

*Decision on [catalog](index.md).*

**Context.** A catalog is written by someone else, and every text in it ends up on your terminal. A catalog that could
carry commands, or that different versions of appjail read differently, would be a way in.

**Decision.** A catalog is one JSON document in a versioned format (`appjail-catalog`, version 1), parsed strictly: an
unknown key, a wrong version, duplicate names, a malformed source, more than 50,000 apps or 16 MiB refuse the whole
catalog. Texts are cleaned of terminal escape sequences and cut to fixed lengths; a source is data, never cut or cleaned
into another: one that is too long or holds a control character is refused. What is stored is appjail's own
serialization of what it validated, never the downloaded bytes. A hit is a suggestion: it prints the `appjail add`
command, and installing goes through `add` and its own review. An update of a catalog lists every app that moves to
another owner or host, with a loud warning, and the first 20 of the other source changes with a count of the rest, and
replaces nothing before you agree. A current catalog that is missing or cannot be parsed cannot be compared: the update
warns that the changes cannot be shown and asks all the same, since refusing would leave no way to repair it. When the
new catalog has the recorded hash, the file is put back without a question. One previous catalog is kept for
`index rollback`.

**Consequences.** Catalogs from other sources work the same way (`index add`). A catalog can list unwanted software;
that is the case appjail is built to contain, not a flaw of the catalog format.
