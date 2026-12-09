# Design note: a layer kept up to date from a web address

**In Talus since:** v1.3.0 (December 2026) · **Decided:** 1 to 4 December 2026, by
the project lead

This is the public version of the decision behind layers that refresh from a web address. Section numbers match the
working document, so a reference to `decision-scheduled-url-pull.md §5` points at §5 below. Sections that hold only
working detail are left out, which is why the numbers skip; Security and Licence have no number in the working
document either. The labels F5.1 to F5.16 are the choices in §5. For how to use the feature, see
[`guide-layers.md`](../guide-layers.md).

## §1 The problem

Most organizations use data that another office publishes on the web: the county's parcels, the state's road
closures, a neighbouring city's zoning. Talus could already copy such a layer once, through **Import data**. After
that the copy went out of date until someone remembered to import it again.

The decision: a publisher gives Talus the address of a public ArcGIS feature layer or a GeoJSON document. Talus
makes a new layer from it and, on a schedule, reads the address again and brings the layer up to date. Nobody edits
that layer in Talus while the source is attached. Talus never writes to the source.

It is the web-address counterpart of the database pull
([`decision-sql-source-pull.md`](decision-sql-source-pull.md)), and it reuses that feature's schedule, its
background worker and its way of comparing rows.

## §2 What was there before

Two things in Talus already used a web address, and in both the Talus server stayed out of it:

- **A reference layer** is an address that each viewer's browser fetches while the map is open
  ([`decision-add-from-url.md`](decision-add-from-url.md) §3.4).
- **The one-time copy** in Import data is also made by the browser, which reads the other server and uploads the
  result as a file.

Both notes say the Talus server never connects to an address a user typed, and that having it do so "needs guarding
of its own". Both stay true for what they describe. A layer kept up to date is the one case where the server does
the fetching, because a scheduled refresh runs when nobody has the map open. This note describes the guarding.

## §5 The choices

- **F5.1 The server fetches, for these layers only.** Reference layers and the one-time copy still go through the
  browser.
- **F5.2 Addresses inside the organization's network.** A public address needs nobody's permission. An address
  inside the network is fetched only after an administrator has approved that host. The other option was to allow
  inside addresses for any publisher, as database pulls do. The project lead chose the tighter rule on 1 December
  2026: a database asks for a login the publisher must already hold, and a web address asks for nothing.
- **F5.3 What can be a source.** An ArcGIS feature layer or a GeoJSON document, public, read with ordinary web
  requests. There is no sign-in and Talus stores no password, token or key for a source. An address that carries
  what looks like a key or token is refused when it is saved. Not included: a CSV file at an address, WFS, OGC API
  Features, KML, and any service that needs a sign-in.
- **F5.4 What a refresh writes.** Only what changed. Each feature is recognised from one run to the next by a key:
  for an ArcGIS layer its GlobalID field, or else its ObjectID field; for GeoJSON a property the publisher names. With
  no key, a feature is recognised by its content. An unchanged feature is not written at all, a changed one is
  updated in place, a new one is added and one that has gone from the source is removed. A refresh is one database
  transaction: if anything goes wrong, nothing is written and the layer keeps its last good copy.
- **F5.5 Editing.** The layer can't be edited in Talus while its source is attached, so it never drifts from the
  source. The database enforces this. Detaching ends the refresh and leaves an ordinary, editable layer.
- **F5.6 How often.** By hand, nightly at a chosen hour, or every so many minutes with 60 as the shortest. The
  database holds the 60-minute floor as well as the form. **Refresh now** waits a few minutes after the last
  refresh, so Talus is never turned into a stream of requests at someone else's server. Data that must be current
  to the minute is what a reference layer is for.
- **F5.7 A scheduled import of a file on a disk or a network share** is a related request and is not part of this.
  Reading a path on the server is a different question from fetching a public address.
- **F5.10 Always a new layer.** A source is not attached to a layer that already exists, because the first refresh
  would replace what the layer holds.
- **F5.11 What an approval covers.** One host and one port, for the whole organization. Approving a host on one
  port does not open its other ports. The administrator's page shows how many sources use each approval. When an
  approval is removed, the sources that need it stop refreshing at their next run and say why.
- **F5.12 Encryption.** A public address must be `https`, with the certificate verified, always. An approved inside
  host is also verified, against the usual certificate authorities or against one the administrator pastes onto the
  approval, since many organizations run their own. Plain `http` is accepted only for an approved inside host, and
  only where the administrator ticked it on that approval. There is no "encrypted but not verified" setting.
- **F5.13 A source that answers with nothing.** An empty answer counts as a failed refresh and the last good copy
  stays, unless the owner has said that this source can be empty. Some feeds really are empty on some days, such as
  road closures.
- **F5.14 When the owner or the layer changes.** A refresh runs as the layer's owner with nobody present, so it
  follows what happens to that person. If the account is disabled or its role is set below publisher, the source is
  paused: it refreshes by hand only and shows the reason. Enabling the account again resumes nothing; the owner
  sets the schedule again. If the layer goes to a new owner, the source goes with it, paused, and the new owner
  decides whether to turn the schedule back on. A database pull is detached in that case because a personal
  database login can't follow a layer to another person. Here there is no login, so the address can stay.
- **F5.15 Switching it off.** An administrator can turn the whole feature off for the organization. A deployment
  can also remove it in its configuration, or keep the feature and refuse every inside address.
- **F5.16 Limits.** A source may hold up to 500,000 features. One GeoJSON document may be up to 100 MB and one page
  of an ArcGIS layer up to 50 MB, counted after decompression. A request may take 60 seconds and a whole refresh 30
  minutes. An organization may have 100 such sources, and one refresh runs at a time. Past any limit the refresh
  fails and the last good copy stays.

## §6 Who sets it up, and where

A publisher or an administrator may set a source, the same role that may create a layer or import data. Each person
sees and manages their own sources. An administrator sees every source in the organization with its owner and may
detach any of them, but does not refresh or reschedule another person's source, because a refresh writes under its
owner's name. The other design considered was to let only administrators set a source. It was turned down: as with
database pulls, the administrator would become the queue for every refreshed layer.

A publisher starts in **Import data**, on the **Web address** tab: after **Check**, the choice is **Copy once** or
**Keep up to date**. Sources are listed under **Catalog → Data sources**, beside database pulls. The
administrator's page is **Admin → Data sources**, which also holds the switch and the approved inside hosts. Both
pages were called "Databases" and "Database sources" before this feature.

## Security

This feature makes the Talus server fetch an address that a user chose, on a timer, and store what it read. The
design started from the same two questions as the database pull: who chooses where the server connects, and can
anything else steer it?

- **Who chooses the address.** A signed-in publisher, at one screen. The address is stored, and a refresh reads it
  only from there. To anyone but its owner a source answers "not found". Nothing else in Talus can create or change
  a source: not an imported file, a map, or a layer design.
- **Only that address is fetched.** A GeoJSON document is read from the stored address and nowhere else. For an
  ArcGIS layer, Talus builds each page request itself from the stored address. An address that appears inside an
  answer is never fetched. This is why sources that page by handing out the next address are not included (F5.3).
- **Where the server will not connect.** Never, whatever is approved: the services of the Talus deployment itself
  (by name and by address), the server's own loopback address, link-local addresses including the cloud metadata
  address, and multicast, broadcast and reserved ranges. An address inside the organization's network is refused
  unless an administrator approved that host and port, and it is refused before any connection is opened.
- **The check is made every time.** The address is checked when it is tried, when it is saved, and again at every
  refresh, and the connection is opened to the address that was checked. A name that pointed at a public server
  when it was saved and points somewhere else on the night of a refresh is judged that night.
- **Redirects.** At most three, and each one is checked in the same way as the first address. A redirect from
  `https` to `http` is not followed, and neither is one from a public address to an address inside the network.
- **Limits.** The limits in F5.16 are counted as the data arrives, so an oversized or endless answer is cut off
  where the limit is reached.
- **No credential.** Talus sends no password, token, cookie or user-chosen header to a source, and identifies itself
  by product name only.
- **What is read.** The answer is read as JSON and nothing else. Field names and values pass through the same
  checks as an imported file, and a source can't add or remove a field by itself. For an ArcGIS layer, a changed
  field list fails the refresh and keeps the last good copy. For a GeoJSON file, a property missing from a feature
  leaves that field empty, as an import does, and a refresh in which every feature is refused fails and keeps the
  last good copy.
- **The content is someone else's.** From then on the other party decides what text and shapes the layer holds.
  The layer starts out shared with no one, and a source never shares anything by itself. Sharing it, or making it
  public, is the owner's decision, as for any layer.
- **Audit.** Creating, scheduling, pausing and detaching a source, approving a host, removing an approval and
  turning the switch are written to the administrative audit log. Every feature a refresh writes goes through the
  same history as a hand edit, under the owner's name and marked as a refresh. An unchanged feature writes nothing.
  A shipped check in `scripts/verify-invariants/` (inv64) tests these rules on a running server.

## Licence

- **Layers kept up to date from a web address are part of Talus Community.** The rule is that reaching your own
  data is core, and the experiences built on top of it are Talus+. Keeping a copy of the county's parcels current
  is data access.
- **One address check for the whole product.** The fetch is built on the address check in `api/app/netguard.py`
  that database pulls already use. The code that fetches a checked address is `api/app/netfetch.py`.

## §7 What this is not

- **Not a live feed.** The shortest schedule is an hour. A feed that changes by the minute stays a reference layer.
- **Not a data-integration tool.** There is no filter box, no calculated field, no merging of sources and no
  scripting. If the shape of the data is wrong, the office that publishes it changes what it publishes.
- **Two kinds of source.** Each further kind would be its own decision, judged by whether an ordinary map is wrong
  without it.
- **Read-only.** Talus reads the source and never writes to it.
