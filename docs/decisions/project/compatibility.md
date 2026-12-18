# No compatibility promise before 1.0

*Decision on [the project](index.md).*

**Context.** appjail keeps state between versions: the manifests in `~/.config/appjail/apps/`, the quarantine records
and the index under `~/.local/share/appjail/`. Each release so far has grown that state: new permission keys (`mic`,
`camera`, `linger`, `display_size`), an `[env]` table, a new index layout. An older appjail refuses a manifest with a
key it does not know, so downgrading the program alone leaves such an app unable to start; a newer appjail that keeps
reading every older layout carries code that only old installations reach. The automated review asked for both
directions (a downgrade path for each new key, a migration for each old layout).

**Options.**

- Keep both directions: write only the keys an older reader knows, bump the schema when one is needed, and migrate
  every older layout.
- Keep only upgrades: migrate older state, accept that a downgrade needs the state of its time.
- Promise neither before 1.0.

**Decision.** Before 1.0 appjail makes no compatibility promise in either direction.

- A newer appjail writes the keys it needs under the current schema; an older one may refuse that manifest. Its
  error names the key; the fix is to run the newer version again, or remove the key by hand.
- An older layout of state that can be fetched again (the catalogs of the index) is treated as absent and fetched
  again; state that cannot (a manifest) is refused with an error that names what is wrong.
- What a change of format needs from the user is said where it shows: in the error or warning it causes (a missing
  catalog names `appjail index update`, a refused key is named), and in the Consequences below. The release notes list
  such a change by its commit subject only.

Bumping the schema for each new key was rejected: an older reader refuses an unknown schema just as it refuses an
unknown key, so the bump buys nothing for a downgrade. Migrations were rejected for now: each one is code that only
old installations reach, and before 1.0 there are few of them.

This is about the format of saved state. A grant that a newer appjail refuses on policy grounds is a different case:
it still loads, so that `perms` can remove it ([the manifest](../../understand/acquisition/manifest.md)).

**Consequences.** Downgrading is done by restoring the state of the older version as well, or by removing the keys
the older one names. An index in an older layout costs one `appjail index update`. A source that an appjail before 0.3
let you register under the built-in's name `appjail-db` costs more: until `appjail index remove appjail-db` drops it,
the built-in is skipped too; the warning names its location, so `appjail index add` can add it again under another
name, and the next `appjail index update` fetches the built-in again.

**Revisit when** 1.0 is released: from then on the format changes only with a migration, and a new key gets a default
that an older reader can do without.
