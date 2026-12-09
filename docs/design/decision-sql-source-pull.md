# Design note: read-only copies of tables from a SQL database

**In Talus since:** v1.0.0 (November 2026), and the betas from v0.9.0-beta.10 (October 2026) · **Decided:** 25
September to 2 October 2026, by the project lead

This is the public version of the decision behind database pulls. Section numbers match the working document, so a
comment that says `decision-sql-source-pull.md §11.2` points at §11.2 below. Sections that hold only working detail
are left out, which is why the numbers skip; Security and Licence have no number in the working document either.
Comments also use its short labels: F1 to F12 are the choices in §4, s0 to s4 the build stages in §9, S3-A to S3-F
the parts of §11, and L1 to L6 the rows of §11.2. For how to use the feature, see
[`guide-databases.md`](../guide-databases.md).

## §1 The problem

Many organizations don't keep their GIS data in a SQL database, but they need data from databases that other systems
own: work orders, permitting, utility billing, asset management. They want one of those tables on a map, or joined or
related to a layer, and kept fresh without someone uploading a CSV file again every month. The decision: Talus keeps
a **read-only copy** of a table or view and refreshes it from the source. Talus never writes to the source database.

The first proposal covered SQL Server only. In late September 2026 the project lead judged that a typical Talus
organization is as likely to run PostgreSQL or MySQL, so the design allowed for several database types from the
start. PostgreSQL was built first, then SQL Server, then MySQL and MariaDB. Oracle is listed and not built.

## §3 How it works

1. A publisher saves a **connection**: a server, a database and a login that can only read.
2. Talus lists the tables and views that login can see, read from the database's own catalog.
3. The publisher creates a **pull**: one table or view, a list of columns, and optionally a key column and two
   coordinate columns.
4. A background worker builds one query from those choices, reads the rows in batches and writes them into the copy.
5. The copy is an ordinary Talus table or point layer. Sharing, the audit trail, tiles, joins and relates all work
   as they do for any other layer, because nothing downstream knows the rows came from a pull.

The worker is a kind of background job of its own, the fourth beside maintenance, batch geocoding and bulk import,
with its own lock so that only one copy of the server runs pulls. What differs between database products sits behind
one interface, called a dialect in the code: the driver, the catalog reader, name quoting and the type mapping.

Turned down, and not planned: writing to the source; a live link that queries the source each time a map is drawn,
which would put someone else's database in the path of every map tile; transforms, merging of sources or scripting
(this is not an extract-transform-load tool); geodatabase versioning.

## §4 The choices

- **F1 The unit of a pull** is one table or view and a chosen list of columns, with no free-text SQL and no filter
  box. If the shape is wrong, the database administrator makes a view, as they already do for other software.
- **F2 and F10 Refresh** writes only the rows that changed. A source with no key is matched by the content of each
  row, because other vendors' tables often have no usable key and can't be changed (§11, S3-A).
- **F3 Editing.** A copy can't be edited in Talus while its source is attached, so it never drifts from the source.
  Detaching ends the refresh and leaves an ordinary, editable table.
- **F4 The SQL Server driver** is python-tds: MIT-licensed and pure Python, with nothing native to install (§8).
- **F5 Shape columns.** Reading a geometry column directly was planned as a later stage and is not built. A shape
  column is listed as skipped, and points come from two coordinate columns or from geocoding an address column.
- **F6 Schedule and failure.** Nightly by default, hourly at the most frequent, or only on demand. A failed run
  keeps the last good copy and marks it stale. A run is never half applied.
- **F9 Dates and times.** A date stays a date. A date-and-time value becomes text in ISO 8601 form with its offset,
  because a Talus date field holds no time of day and dropping the time without saying so would lose data. The
  publisher may keep the date only, or mark a column as stored in UTC; otherwise the connection's time zone applies.
- **F11 Who may connect.** Publishers, each to their own databases. The first proposal was administrators only. The
  project lead changed it on 1 October 2026: many people in one organization hold logins to different departmental
  databases, and an administrator can't manage those for them. See Security.

## Security

This feature stores a login to someone else's database and opens connections from the Talus server. The design
started from two questions: who chooses where a connection points, and can anything else steer it?

- **Who may create a connection.** A publisher or an administrator, the same role that may create tables and import
  data. Connections and pulls belong to the person who made them; to anyone else they answer "not found". An
  administrator has an overview of every connection and pull (server and owner, never a password) and may remove a
  connection or detach a pull, but can't use another person's login.
- **The stored login.** The password is stored encrypted and is write-only: no screen and no API reply shows it
  again, and it is kept out of the logs. The login's own permissions are the limit of what Talus could ever read.
- **What a connection may reach.** A database on the local network is the normal case, so private network addresses
  are allowed. Always refused: the services of the Talus deployment itself (by name and by address), the server's
  own loopback address, link-local addresses, and multicast, broadcast and reserved ranges. The address is checked
  when the connection is saved, when it is tested and at every run, and the connection is opened to the address
  that was checked. A server's request to continue on a different host is not followed.
- **What Talus sends.** Only queries it builds itself, with table and column names taken from the database's catalog
  and always quoted. On PostgreSQL, MySQL and MariaDB the session is set read-only as well. A failure is reported in
  one of a fixed set of sentences, never in the database driver's own words.
- **Encryption.** TLS with the certificate verified is the default, and an organization's own certificate authority
  can be pasted in. The weaker modes are explicit choices, and the form says what each one gives up.
- **The copy** belongs to the person who made the pull and starts out shared with no one. From then on the normal
  access rules for a layer apply. Sharing the copy never shares the login, and a column left off the list is never
  copied.
- **Audit.** Changes to connections and pulls are written to the administrative audit log. Every row a refresh
  writes goes through the same history as a hand edit, under the pull owner's name and marked as a database pull.
  Two shipped checks in `scripts/verify-invariants/` (inv47 and inv48) test these rules on a running server.

## Licence

- **Database pulls are part of Talus Community.** The rule is that reaching your own data is core, and the
  experiences built on top of it are Talus+. Bringing an organization's own tables into its GIS is data access.
- **One address check for the whole product.** The code that decides where the server may open a connection
  (`api/app/netguard.py`) began in the Talus+ report-delivery module. It moved to the core on 1 October 2026, so
  that there is one copy and both uses share it.
- **Drivers.** The project checks every dependency's licence against an allowlist. python-tds and PyMySQL are MIT
  and pure Python; psycopg (PostgreSQL, LGPL) was already in Talus as an accepted exception. Drivers under the GPL,
  the LGPL or a vendor's own terms were passed over.

## §8 The trial against a real SQL Server

Before the SQL Server dialect was written, the plan was tried against a throwaway SQL Server on 1 October 2026. It
settled that python-tds is fast enough for large tables, with flat memory use; that its calls must run in a
worker thread to keep the server responsive; that keys can be read from system views a read-only login can see; and
that a shape column is not standard well-known binary as it arrives (F5). Windows sign-in could not be tried
without a Windows domain, and only SQL logins are supported.

**The F4 addendum: encryption.** python-tds encrypts only through a helper library that could not be installed
beside the version of the `cryptography` library Talus requires. Four ways out were weighed: hold `cryptography` at
an older version; change to an LGPL driver with encryption built in; carry the same encrypted channel on Python's
standard library; or wait for the driver to change. The project lead chose the third the same day
(`api/app/sqlsource/tds_tls.py`). It depends on the driver's internals, so the driver's version is pinned exactly
and a test fails if an upgrade moves them. It is to be deleted once the helper library catches up.

## §9 The order it was built in

**s0** moved the address check to the core (Licence). **s1** was connections, the catalog and a one-time pull into a
table, for PostgreSQL and then SQL Server. **s2** added points from two coordinate columns, and addresses through
the batch geocoder. **s3** added the schedule, the changed-rows refresh and the edit lock (§11), then the owner
rules (§11.2). **s4** added MySQL and MariaDB (§14). In the first plan "s4" was the shape-column stage (F5), which
is why some comments say geometry arrives in s4.

## §10 The first build

- **Counts are checked, not assumed.** A run is one database transaction. Before it is accepted, the copy must hold
  as many rows as the source less any that were refused, and when none were refused each column must hold as many
  filled values as the source's. If not, the run is undone and the last good copy stays.
- **A changed source fails by name.** A renamed or dropped column, or a changed type, stops the run and says which
  column. A field is never blanked without a word.
- **Where the page sits.** It was first built under Admin. On 1 October 2026 the project lead moved it to the
  Catalog as a tab of its own, **Databases**, beside References, with **Database pull** in the **New** menu. A
  reference is an address each viewer's browser fetches and a database source is a login the server uses, so the
  two stay apart. **Admin → Database sources** became the administrator's overview. Since the release that follows
  v1.2.0 both pages are called **Data sources**, because they also list layers kept up to date from a web address
  ([`decision-scheduled-url-pull.md`](decision-scheduled-url-pull.md)).
- **A connection's name** has to be unique among its owner's connections only. Two people may use the same name.

## §11 Refresh, schedule and the lock

- **S3-A What changed.** Beside each copy Talus keeps a small table of its own: for every copied row, the source
  key and a fingerprint of the row's content. A refresh reads the source and compares. An unchanged row is not
  written at all. A changed row is updated in place and keeps its Talus id, so relates and selections survive. A new
  row is added and a missing one removed. The key is a primary key or single-column unique index that the publisher
  picks; with no key the fingerprint is the identity. Turned down: bookkeeping fields hidden in the copy, which
  would show in field lists and exports; and replacing the whole copy each run, which would fill the history with
  rows that record no real change.
- **S3-B Schedule.** Manual, nightly at an hour in the connection's time zone, or every so many hours with one hour
  as the shortest. A pull has one run at a time, and a scheduled run acts as the pull's owner.
- **S3-C Failure.** The pull shows a "stale since" badge with the reason and tries again at its next slot, with no
  back-off: a nightly job that fails on Tuesday should run on Wednesday. The next success clears the badge.
- **S3-D The lock** (F3) is enforced by the database. A trigger refuses to turn editing on for a layer while a pull
  targets it, and the layer's settings answer with a message that says to detach the pull.
- **S3-E Geocoded addresses** are not refreshed with the pull. The geocoder's output is a separate layer, and tying
  the two together was left for later.
- **S3-F The run report** counts rows added, changed, removed, unchanged and refused.

### §11.2 When a pull's owner changes

A scheduled pull runs as its owner with nobody present, so it follows what happens to that person (decided 2 October
2026). The rule is applied when an administrator acts on the account; asking the sign-in service before every run
was turned down, because it would put a network call in a background loop.

| | Event | What happens to the owner's pulls |
|---|---|---|
| L1 | The account is disabled | Each pull turns manual and stale, with the reason and date. A run in progress is cancelled. The copy stays. |
| L2 | The account is enabled again | Nothing by itself. The owner sets the schedule again; a silent restart would be a surprise. |
| L3 | The role is set below publisher | As L1, naming the new role. The publisher role is the right to run pulls. |
| L4 | The copy goes to a new owner, or the owner is deleted | On transfer the pull is detached and the new owner gets an ordinary, editable table: a personal connection does not follow a layer to another person. A deleted user's connections go with the account. |
| L5 | A scheduled time arrives | From Talus's own records, the scheduler skips a pull whose owner is disabled or removed. |
| L6 | Who is told | The owner's Data sources tab and the administrator's overview show the schedule as manual with the reason, and the change is in the administrative audit log. |

## §14 MySQL and MariaDB

Added on 2 October 2026 as the third database type. One dialect serves both products, on the PyMySQL driver (MIT,
pure Python, version pinned exactly). Connections, the address check, refresh and schedule are the same as for the
other two. Particular to this one: the session is set read-only before any query runs; `TINYINT(1)` and `BIT(1)`
arrive as yes/no, unsigned integers are widened so no value is cut, and `ENUM`, `SET` and `JSON` become text. The
two MySQL sign-in methods that hand over the password as plain text are refused in every encryption mode.
