# Security invariant suite

Standing negative tests for the product's security invariants.
**Security tests prove the sad path fails** — for every "user X *can* do Y", assert "user Z
*cannot* do Y". Run on every build; a red *required* invariant is a release blocker, same class
as data loss.

## Run

    scripts/verify-invariants/run.sh

Requires the full stack up (`docker compose ps` healthy). The suite writes: it creates and
removes its own throwaway users and items.

## What the suite changes on your server

Three organization-wide settings get more care than throwaway users and items, because a test that
changed them could cost you something.

- **Public sharing.** Four scripts need public sharing on to test a public item. They turn it on
  only where no administrator has turned it off and nothing is marked public, which is a fresh
  install. On any other server where public sharing is off, those steps are skipped, each one is
  named in the output, and the script is listed under PARTIAL in the summary. Where public sharing
  is already on, one script (`inv29`) turns it off for about half a second to prove that turning it
  off stops serving; public maps answer "not found" for that moment. Every script puts the setting
  back exactly as it found it.
- **Backup destination.** One script (`inv26`) saves and then clears a made-up destination. It does
  that only where no destination is saved. Where one is saved, those steps are skipped and named,
  and the script is listed under PARTIAL.
- **Web sources.** One script (`inv64`) tests layers that are kept up to date from a web address. For
  about a minute it starts a small helper container on the stack's own network, from the image the
  server already runs, approves it as an inside host, makes one layer from it, and then removes all
  three. It turns the web sources switch off and back on only where the server has no web source, so
  no refresh is paused. Where web sources are switched off or not offered, those steps are skipped
  and named, and the script is listed under PARTIAL.
- **The export of everything.** One script (`inv66`) checks that only a signed-in administrator can start,
  stop, delete or download an export. It never starts one.

A script stopped with Ctrl-C still puts things back. A script that is killed outright, or a server
that loses power during a run, cannot. After a run that ended that way, look at Admin → Sharing.

Override targets via env: `API_BASE` (default `http://localhost:8000/api/v1`),
`PRIVATE_SLOT` (a `tal_<8hex>` layer the anon caller must NOT see).

## Exit codes & known gaps

- A test in `KNOWN_GAPS` (see `run.sh`) may fail without failing the build — the runner prints it
  loudly as a KNOWN GAP. This is how a *known-broken* invariant lives in the suite as a forcing
  function instead of being silently absent. When the fix lands, move the id out of `KNOWN_GAPS`
  and its RED becomes a real blocker.
- Any other failing test → overall exit 1.

There are no known gaps at this release.

## Coverage

Each `inv*.sh` script proves one invariant: a door that must refuse an anonymous caller, the wrong user,
or a forged identity. The comment at the top of each script says which, and what the script creates and
removes. `run.sh` runs them all and ends with a summary of what passed, what was skipped and why.
