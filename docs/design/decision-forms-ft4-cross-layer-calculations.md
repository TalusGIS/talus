# Design note: calculations the server alone can make

**In Talus since:** v1.3.0 (December 2026) · **Decided:** 7 December 2026, by the project lead

This is the public version of the decision behind the second set of calculated fields. Section numbers match the
working document, so a comment that cites §4 points at §4 below. Sections that hold only working detail are left out,
which is why the numbers skip. The first set, and how a calculated field works in general, is in
[`decision-forms-ft2-calculations.md`](decision-forms-ft2-calculations.md).

## §1 What it is

The first calculated fields read only the record being saved. These five read something the record does not hold, so
only the server can work them out:

- **a value from another layer or table, by key:** a hydrant's pressure zone from a table of zones, matched on a zone
  code;
- **a value from the polygon the record sits in:** the ward, district, zone or parcel;
- **a value from the nearest feature** of another layer, within a distance; pointed at an organisation's own address
  points, this fills in an address;
- **a running number:** an ID with a prefix and padding, such as HYD-00042;
- **a completion stamp:** the date and time a field became a given value, such as when a job's status became
  Completed.

## §2 Why it stops where it does

Each of these is a single chore that otherwise needs someone to fix up the data after the fact. They follow the same
rule as the first set: one operation from a fixed list, its inputs chosen from lists, nothing nested, nothing typed as
an expression. A calculation may now name another layer, but only to read one field from one record of it. There are
no chains across layers and no totals over another layer (a count or sum of what is nearby was looked for in the
evidence and not found).

## §4 Design

**Where it lives.** Like the first set, a calculation belongs to the field and the database works it out on every
write, at every door: the portal, Talus Field, ArcGIS Pro, QGIS, an import, a script. The other layer is named by its
id in the stored calculation.

**What each one does.**
- **By key:** the record of the other layer whose key field holds the same text as this record's key field. If
  several match, the first one created wins. An empty key matches nothing.
- **In a polygon:** the polygon that contains the record's location (for a line or a polygon, a point on its
  surface). If polygons overlap, the first one created wins. Outside every polygon, the field is empty.
- **Nearest:** the nearest feature within a distance the owner sets, up to one mile, measured on the ground. Nothing
  in reach leaves the field empty.
- **Running number:** filled whenever the field is empty: a new record when it is saved, and an existing record when
  the layer is recalculated, so turning it on numbers the records already there, oldest first. A number, once given,
  is kept whatever a client sends, and is never given again, even after a delete.
- **Completion stamp:** set when a record is saved with the field at the value and it was not at that value before
  (or when a new record already has it). If the field later moves away, the stamp is kept; the next time it becomes
  the value, the stamp is set again. Times are stored in UTC, as every date-and-time field is.

**As of the last save.** A value read from another layer is a copy made when the record was saved. A change in the
other layer reaches this one when the record is saved again or the layer is recalculated. A value that fails a check
(an ID longer than a text limit, say) is refused like any other.

**Never blocking a save.** If the other layer cannot be read, the field is left empty and the record still saves.

**Modes.** The three that read another layer take the first set's two modes: on every save, or once when a record is
created. The running number and the stamp are set by the server alone, so they are read-only everywhere.

**In the forms.** The forms cannot know these values while a record is being filled in, so they never preview them.
The field is read-only and says it will be filled in when the record is saved (or, on a phone without a connection,
when it syncs). For the same reason, a form cannot show or require a field depending on one of these values; an inbox
in Talus Field may still list records by them.

**What stays in place.** A layer that a calculation reads cannot be deleted, and a field it reads cannot be retired or
deleted, until the calculation is changed. A layer's usage list shows the calculations that read it, to people who can
see the layers they are on.

**Large imports.** Each of these costs a little on every write. Measured on a test server, ten thousand points took
about a third of a millisecond each for a polygon value against three hundred polygons, and about a quarter of a
millisecond each for a lookup by key in a table of a hundred thousand rows, against a tenth of a millisecond with no
calculation. A lookup needs an index on the other layer's key to stay that fast, so one is made when the lookup is set
up.

## §5 Why these five

The choice comes from the same count of about 800 public field forms of the kind municipalities use, by owner, as the
first set. A lookup in a table by a key was the most common thing the first set could not do, then a value from the
area a point falls in, then a record ID, a nearest feature, and the time a status changed. An address from a point's
position was common too, and comes from the nearest of an organisation's own address points, with no outside service
called from the database.

**The record ID.** In many field apps an ID is built from the date and time on the phone, because a phone cannot keep
a shared counter without a connection. Every Talus write goes through the server, so a real running number is
possible. The cost is that a record made without signal shows its number only after it syncs.

## §6 Security

A calculation that reads another layer copies values from that layer into this one, where everyone who can see this
layer reads them. So only an administrator, or someone who owns both layers, can set one up. Anyone else gets the
same refusal whether the other layer exists or not.

There is a consequence the owner accepts when setting one up, and the editor says so in plain words when it is saved:
anyone who can add or edit records in this layer can read the copied field of any record in the other layer, by
typing its key or placing a feature where it is, even if they cannot see that layer. Only the copied field is ever
read, never the rest of the record.

The other layer must be a layer or table of its own (not a view of another layer), ready, and different from this one.
Nothing in a stored calculation is run as code: the database names the other layer only after checking it is the id of
a layer table that exists, and every other value is passed as data. The tests in `scripts/verify-invariants/` check
that a signed-out caller, a caller who only views the layer, and an owner of only one of the two layers are refused;
that "not yours" and "no such layer" read the same; that the server's values are stored whatever a client sends; that
a layer and a field a calculation reads cannot be deleted or retired; that the usage list shows only what the caller
can see; and that a form cannot depend on one of these values.

## §8 Choices that were made

- **All five, in this order:** by key, in a polygon, nearest, the completion stamp, the running number.
- **A running number on the server,** rather than an ID built on the phone from the date and time.
- **Allow the read through the copied field, and say so,** rather than check at every save who can see the other
  layer, which no other part of Talus does.
- **Refuse deleting what a calculation reads,** as for a view of a layer; a change of owner leaves the calculation in
  place, shown in the usage list.
- **Keep a completion stamp** when the field moves away from the value, and set it again on the next completion.
- **The first record created wins** when several match, and nothing in reach gives an empty field rather than an error.
- **Measure before shipping,** and make an index for each lookup; no limit setting was needed.
