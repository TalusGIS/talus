# Design note: calculated fields

**In Talus since:** v1.3.0 (December 2026) · **Decided:** 3 and 7 December 2026, by the project lead

This is the public version of the decision behind calculated fields. Section numbers match the working document, so
a comment that cites §4 points at §4 below. Sections that hold only working detail are left out, which is why the
numbers skip. For how to use the feature, see "Design fields" in [`guide-layers.md`](../guide-layers.md).

## §1 What it is

A field can be calculated: its value comes from one named operation over other fields of the same record, such as
joining a street number and a street name into an address, adding two measurements, or a next inspection date a
year after the last one. The operation and its inputs are picked from lists when the field is set up. The server
works the value out on every save, so it is the same whichever app saved the record: the portal, Talus Field,
ArcGIS Pro, QGIS, an import or a script. The forms show the result while it is being typed, as a preview.

## §2 Why it stops where it does

Calculations are common in field forms, and the usual way to offer them is an expression language: a formula typed
into a box and evaluated. Talus doesn't do that. Each calculation is one operation from a fixed list, its inputs are
chosen from the layer's own fields, nothing is nested, and nothing stored is parsed or evaluated as an expression. One
calculation can use another's result only through the field it writes. This keeps a calculated field something an
administrator can set up and read back without learning a language, and keeps the server's work predictable. The list
grows when real forms show a need for an operation, not toward a general language: a need for branching, nesting or
text templates is a question about scope, not a new operation.

## §4 Design

**Where it lives.** A calculation belongs to the field, beside its type and its rules, not to a form. It is data
enforcement, like a field's allowed range: it applies at every door that writes the layer.

**The server works it out.** The database computes calculated values when a record is written, after the field
defaults are filled and before the checks run. So a calculation can read a defaulted value, and the checks (types,
ranges, pick-lists, conditional requirements) judge the computed value like any other. Each operation is a fixed piece
of code in the database; the stored calculation only names it and the fields it reads. Calculations that read each
other run in order, and a set that would read itself in a loop is refused when it is saved, with the loop named.

**Two modes.**
- **On every save:** the value is recomputed whenever the record is saved. Whatever a client sent for the field is
  replaced, without an error, because desktop clients send whole rows back. The field is read-only in every form.
- **When a record is created:** the field is filled once, when the record is created and only if it is empty, so a
  value someone typed on purpose is kept. After that it is an ordinary field.

**Read-only where a client can be told.** A field calculated on every save is marked read-only in the portal's form
and Talus Field's, advertised as not editable through the ArcGIS-compatible service, and read-only in the QField
projects Talus generates. The data table's field calculator refuses it and says why. Where a client can't be told,
the server's value replaces what it sends.

**The preview.** The portal's form and Talus Field's show the result as the inputs are typed, including offline from
a downloaded pack. One shared set of test cases runs against the database and against the preview, so the two give
the same answer: decimals add as decimals (0.1 + 0.2 is 0.3), rounding goes half away from zero, dates are whole days.
The value the server saves is the one kept. A point's position in a layer's own coordinate system is worked out on
the server only.

**No clock.** No operation in this set reads the time of day. A stored value such as "days until due" would be wrong
the next morning without anyone saving the record. "Today" and "now" remain what they already were: defaults filled
when a record is created.

**Recalculate.** Setting a calculation on a layer that already has records doesn't change those records until each is
saved again. An administrator or the layer's owner can recalculate the layer: every record is saved again through the
same rules, so each record's version changes, and a field crew holding an unsynced edit to one of them is asked which
version to keep when it syncs. Recalculating is recorded in the administration log.

**Who sets it.** An administrator or the layer's owner, the same people who manage the layer's fields. A field that a
calculation reads can't be retired or deleted until that calculation is changed, and a calculated field can't also
have a default value.

## §5 The first operations, ranked by evidence

The order of the first operations comes from about 800 public field forms of the kind municipalities use (asset
inspection, stormwater, signs, trees, code enforcement and similar), from more than 500 owners, counting how many
owners used each kind of calculation. The most common pattern, a date or time stamp, Talus already had as a default. The rest, in the
order they were built:

1. copy a field;
2. join two to five text or pick-list fields with a separator, skipping empty ones;
3. look up a value in a table, with a result for anything not listed;
4. sort a number into ranges, such as a condition score into good, fair and poor;
5. add up fields, subtract one from another, multiply two, or multiply a field by a number;
6. round a number;
7. a point's X or Y;
8. the days between two dates, and a date plus a number of days.

An empty input gives an empty result, except that adding up fields adds what is filled. Operations the evidence
barely showed (counting filled fields, changing case, counting features within a distance) were left out. Lookups in
another layer, a value from the area a point falls in, and an address from a point's position all read beyond the
record being saved, so they are a later step, worked out on the server only.

## §6 Security

Setting a calculation and recalculating a layer are for an administrator or the layer's owner. A calculation reads
only the record being written, never another layer, and the server checks every input against that layer's own
fields. Nothing in a stored calculation is run as code: it names one of a fixed set of operations and the fields it
reads. The tests in `scripts/verify-invariants/` check that a signed-out caller, and a signed-in one who doesn't manage
the layer, can't set a calculation or recalculate a layer, that the server replaces what a client sends for a field
calculated on every save, and that the field calculator refuses one.

## §8 Choices that were made

- **Both modes, not only "on every save".** "When a record is created" is what people ask for when they want a
  starting value they can still change.
- **A typed value wins in "when a record is created".** The server fills the field only when it is empty.
- **The database computes, between defaults and checks,** rather than in the application or in a separate step that
  would run before the defaults.
- **The phone previews every operation in this set,** because each reads only the record being saved, the crew needs
  the result before saving, and the shared tests prove the two sides agree. An operation that fails any of those three
  is worked out on the server only.
