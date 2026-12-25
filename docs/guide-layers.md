# Layers, tables, and your data

This guide covers the data you keep in Talus: creating hosted layers and geometry-less tables, designing their fields
and picklists, importing and exporting data, working in the data table, and what each record's detail shows. It applies
to Talus Community and Talus+ alike.

> **Before you import anything, keep a backup of the source data in its original form.** An import makes a copy in
> Talus. The original file or service is your way back if a column, a coordinate system or a row does not come through
> the way you expected.

## Who can do what

| Role | Can |
|---|---|
| Viewer | Open layers and tables shared with them: the data table, filters, export, record detail and edit history |
| Editor | Everything a viewer can, plus add, change and delete features and rows, import features into an existing layer, run **Calculate**, and add attachments, on layers shared with them for editing and within the owner's editing settings |
| Publisher | Everything an editor can, plus create layers, tables, references and picklist domains, and use **Import**. You own what you create and manage it from its **Manage** dialog |
| Administrator | Manage any layer, and edit a layer even when its owner has turned editing off |

Anyone signed in can reuse any picklist domain; creating a new one needs the Publisher or Administrator role. Sharing
is covered in `guide-portal.md`.

## Create a layer or a table

1. In **Catalog**, open the **Layers** tab and click **New layer**, or the **Tables** tab and click **New table**.
2. **Kind:** choose **Blank layer** or **Table**. **New table** starts at the next step.
3. **Details:** enter a **Title** and, for a layer, pick a **Geometry**: **Point**, **Line** or **Polygon**.
   Under **Schema**, choose **Define fields manually** or **Import a schema**.
4. **Coordinate system** (layers only): search by name or EPSG code and click the coordinate system your data uses.
   If you pick anything other than WGS 84, you can tick **Advanced — keep the layer in this coordinate system**. Normally Talus
   stores geometry in WGS 84 and converts to and from your system. Native storage keeps coordinates exactly as entered
   in your projected system, which matters for survey-grade data. The map looks the same either way, and this choice is
   only offered here. Pick the system your data is really on, datum included: Talus converts a layer as what it
   says it is. Data on a plain NAD83 or a NAD27 system is treated as that era's coordinates and is corrected so
   that it lines up with newer data and with GPS positions (by up to a few feet for plain NAD83, far more for
   NAD27). If your data is on NAD83(HARN) or NAD83(2011), choose that system, not the plain NAD83 one of the same
   name. Layers on NAD83(HARN) and NAD83(2011) are drawn where their coordinates put them; the difference between
   those two adjustments (a few centimetres) is not modelled.
5. **Fields:** add fields (next section). If you chose **Import a schema**, click **Import schema file** and pick a CSV,
   GeoPackage, or Esri XML Workspace file.
6. **Sharing:** choose who can see it, then click **Create layer** or **Create table**. Nothing is saved until you
   click it.

You can also start from a file on a map: **Add layers** → **File** opens this wizard already filled in from a
zipped Shapefile, GeoPackage, GeoJSON or CSV file, and imports the features after **Create layer**.

## Design fields

Every layer has built-in fields: an ID, **Notes**, and the created-by, created-at, updated-by and updated-at fields that
Talus fills in. The fields you add are owner-defined. Add them in the wizard, or later under **Manage** (the gear on the Catalog
row) → **Fields**.

In **Add a field**:

- **Field name**: lowercase letters, digits and underscores, starting with a letter. It can't change later.
- **Field alias**: the label people see.
- **Type**: **Short Integer**, **Long Integer**, **Float**, **Double**, **Text**, **Date** or **Date and time**. The type can't change later.
  Use **Text** for long identifiers such as parcel numbers: a browser cannot hold every whole number of more than about 16
  digits exactly, and Talus refuses one it would have to round.
- **Format** (optional): for text, a preset (phone, ZIP, email, URL) or **Custom pattern (advanced)…**; for text and
  numbers, **Picklist (coded values)** or **Yes / No**.
  Some custom patterns are checked only when the record is saved, not while you type. A pattern applies to new and
  changed values: a value stored before it does not stop the rest of the record from being edited.
- **Required**, a **Default value**, and **Rules**: a **Minimum**/**Maximum** for numbers and dates, **Min length**/**Max
  length** for text. Date fields have **Default new features to today’s date**, ticked by default.
  A today or now default fills in on a new record. When an existing record is opened in a form, an empty field with
  that default stays empty, unless the field is required and the form makes it read-only; then it is filled with the
  current date or time, so the record can be saved. Calculate, and an edit from another program that leaves the field
  out, still fill an empty today or now field on existing records with the date or time of that change.

Click **Add field** to add it. Values are checked whenever a record is saved.

On an existing field, use the arrows to reorder, **Rules** to change its rules (**Check impact** first shows how many
rows already break the new rule; those rows keep their values until next edited), **Retire** to hide it from forms
while keeping its values, and **Delete** to remove a field that holds no data. There is no rename control.

**Calculated** fills a field from others of the same record, with one operation picked from a list: copy a field; join
text fields with a separator; look up a value in a table; sort a number into ranges; add up fields, subtract one from
another, multiply two, or multiply a field by a number; round a number; a point's X or Y; the days between two dates;
or a date plus a number of days. Choose **On every save** to have the server fill the field whenever a record is saved,
from any app, and keep it read-only in every form, or **When a record is created** to fill it once if it is empty and
leave it editable after. A set of calculations that would read itself in a loop is refused, and so is a calculation on
a field that a refreshed layer fills from its source: add a field of your own and calculate that one. Forms show the result as
you type; the value the server saves is the one kept. After you set a calculation on a layer that already has records,
choose **Recalculate now** to fill them: each record's version changes, so a field crew with an unsynced edit to one of
them is asked which version to keep.

Five more are worked out by the server alone, so a form shows them read-only with **Filled in when saved** (in Talus
Field without signal, **Filled in when synced**): a value from another layer or table, matched on a key; a value from
the polygon the record sits in; a value from the nearest feature of another layer, up to a mile away (pointed at your
address points, this fills in an address); a running number with a prefix and a number of digits, such as HYD-00042;
and the date and time a field became a value, such as when Status became Completed. Only an administrator or someone
who owns both layers can set up one that reads another layer. Its value is as of the record's last save; recalculate
the layer to bring every record up to date. Anyone who can add or edit records in your layer can read the copied field
of any record in the other layer, by typing its key or placing a feature, even if they can't see that layer, so choose
the copied field with that in mind. A running number fills new records as they are saved and, when you recalculate, any
existing record without one, oldest first; a number is never changed or given again. A form can't show or require a
field depending on one of these values.

To reuse a schema, use **Export CSV** or **Export GeoPackage**, and **Import from CSV**, which also accepts a single-table
GeoPackage or an Esri XML Workspace. You review a preview before **Import … fields**. Picklist fields in an imported
schema are flagged; add them yourself and bind a domain.

## Create and reuse picklists (domains)

A domain is a reusable list of codes and labels. A publisher or an administrator creates one from the **Domains** page
(**New domain**) or inside **Add a field** (**Picklist values** → **Create new**). Anyone can reuse one: choose **Use
existing**. Editing a domain updates every field that uses it. On the **Domains** page, a domain's owner or an
administrator can add values (**Add value**), reorder, and **Retire**/**Restore** them, and can hand the domain to
another owner with **Transfer ownership…**.

**Used by** lists the fields that use a domain on the layers you can view; an administrator sees all of them. A domain
that is used anywhere can't be deleted, even where the layers using it are ones you can't see, and a value in use must
be retired instead of deleted.

On a layer with two picklist fields, **Depends on** narrows one list by the other's value.

## Relate a layer to a table

A relate shows a table's matching rows on a feature's record detail. In **Manage** → **Relates** (point, line and
polygon layers only), choose the **Table**, **This layer’s key**, **Table’s key**, a **Display name** and
**Cardinality**, then **Add relate**. A relate is navigation only: no constraint is created, nothing cascades, and
deleting it changes no data.

## Turn on attachments and set editing rules

Both live in **Manage** → **Settings**.

- **Attachments** is off by default. While on, editors can attach images, PDFs, Office documents,
  plain text and CSV files, up to 25 MB each and 50 per feature. Turning it off blocks new attachments for everyone
  and keeps existing ones.
- **Editing**: while off, the layer is read-only for everyone except administrators. Under it,
  **Add features**, **Edit attributes**, **Move or reshape** and **Delete features** set what anyone with edit access
  may do, administrators included.
- **Delete protection**: while on, nobody can delete it, administrators included.

## Track tasks for a crew

Talus can hold a list of tasks for a crew to work through. A task layer is an ordinary point layer: who sees and edits
its tasks is its sharing, as for any layer.

1. In the **Catalog**, choose **New layer**, then **Task layer** (publishers), name it and click **Create task
   layer**. Talus makes the layer with its fields:
   **Task**, **Status** (Unassigned, Assigned, In progress, Paused, Completed, Declined, Cancelled), **Assigned to**,
   **Due date**, **Priority**, **Notes**, **Reason** (shown and required only when a task is declined), **Asset layer**
   and **Asset ID** (the asset a task is for), and **Assigned at** and **Completed at**, which the server fills when the
   status becomes Assigned or Completed. **Assigned to** is a picklist of your organization's people, made with the
   layer; add people who join later on the **Domains** page, with their Talus username as the code and their name as
   the label. Picklists can be seen by everyone signed in to your portal, so these names and usernames can too. If
   you share a task layer with the public, visitors who are not signed in do not see this list, but each task still
   shows the username of the person it is assigned to. The layer's form has two inboxes for Talus Field:
   **Assigned to me** and **Unassigned**.
2. Share the layer with the crew's group (`guide-portal.md`); crew members need the Editor role. Editing is on.
3. Put the layer on a Field-ready map (`talus-field-runbook.md`).

You can relabel the statuses or add one on the **Domains** page. Keep the codes `assigned` and `completed`: the two
times are set from them, and Talus recognises a task layer by them.

With Talus+:

- **Tasks**, in the top bar, lists a task layer's tasks and shows them on a map, filtered by person, status and due
  date. Select tasks to assign them to someone (an unassigned task becomes Assigned) or to change their status. If a layer
  that may hold tasks could not be loaded, the page names it and offers **Try again**.
- To make tasks for assets, open the asset layer's table in a map, select the records, and choose **Make tasks**: one
  task per record, at its location and linked to it, with a due date, a priority and, if you choose, the person it is
  assigned to. Everyone who can see the task layer sees where each asset is and its ID.
- In Talus Field, a crew member opens their list from **Inbox**; a task that has arrived since they last opened it is
  marked **New**. A task's sheet has **Start**, **Pause**, **Complete** and **Decline** (which asks for the reason), and
  **Start inspection**, which marks the task In progress and opens the asset's sheet, with its related records and
  **Add**.

**What a task records.** Every change to a task, like every change to any record, is kept in its **History**: who made
it, when, from which app, and each field's value before and after. **Assigned at** and **Completed at** hold the times
the status became Assigned and Completed. Where a crew member captured features is recorded only on layers that carry
the GNSS fields. Talus keeps no record of where a crew is between edits and has no report of time per person.

This is task assignment, not a work-order or asset-management system. Talus does not track costs, labour or materials,
schedule maintenance, take requests from the public, measure service levels, route crews or track where crews are, and
it sends no alert when a task is assigned. Neither a filter nor an inbox is a permission: anyone who can see the layer
can see every task on it.

## Make a layer from an XLSForm

An XLSForm is a form written as a spreadsheet: a **survey** sheet with one row per question, a **choices** sheet with
the answers a question offers, and a **settings** sheet. Several field data apps use the format. Talus can read one and
make, in one step, the layer you would otherwise set up by hand.

1. In the **Catalog**, choose **Import** on the **Layers** tab, then **An XLSForm** and **Next** (publishers), and
   pick the `.xlsx` file, up to 5 MB.
2. Talus shows what it will make and a report of every row: converted, changed on the way, or not converted. A row that
   changed or did not convert says why, what to do in Talus instead, and links to the part of this section that
   explains it. Nothing has been made yet.
3. Change the layer's name if you like and choose **Make the layer**. You can save the report as a CSV file.

What Talus makes:

- a point, line or polygon layer from the form's first location question, or a table if the form has none;
- a field for each question, with its label; a required question is required;
- a picklist for each list a single-choice question uses, named "Form list" with the list's name and the layer's ID.
  Picklists can be seen by everyone signed in to your portal, so their names and choices can too;
- the form's groups, its read-only questions, and its "show when" and "required when" rules where each is one
  condition on a picklist, yes/no or text field;
- limits on a field where a constraint is a plain range of numbers or dates, a length, or a pattern;
- a calculation where the form's calculation is one of the operations under **Design fields**; a calculation wrapped
  in `once()` becomes **When a record is created**;
- for each repeat, a table related to the layer by the parent record's ID, so Talus Field can add related rows offline.

Everything belongs to you and is shared with no one until you share it. Each import makes a new layer; it never changes
one you made before. Talus reads the file's values only: it never works out a spreadsheet formula, never runs the
form's expressions, and never fetches anything the form points to (pictures, CSV files for lookups, web addresses).
Hints, appearances and messages have no place in a Talus form; the report lists which of those columns your form used.

### Questions Talus does not keep

Notes (Talus forms have no text-only items; put the words in a group's title or a field's label); details of the
device or session, such as a device ID or an email address (Talus records who made and changed each record, and when);
sound, video and other files (turn on attachments, and the crew attaches files to the record); ranking questions;
choices read from a file; question types Talus does not know; rows with no name; and questions the form keeps out of
its data (`bind::esri:fieldType` set to `null`). A layer or table takes at most 200 fields from one import.

### Location questions

A record in Talus has one location. The first location question outside a repeat becomes the layer's. A second one,
or one inside a repeat, is not kept; for a second place, use another layer.

### Expressions that do not convert

Talus stores no expressions and runs none. The import reads each expression once and keeps it only when it matches one
of the operations or conditions above; otherwise the field is made without it and the report says so. The usual cases:

- A "show when" rule that compares a number, joins two conditions with `and`, or reads two questions: the field is
  always shown. A required field whose rule did not convert is made not required, so it never blocks a save the form
  would have allowed.
- A calculation that is not one operation, or that looks a value up in a CSV file: the field is made and left empty.
  For a lookup, load the CSV as a table and set up a lookup calculation (**Design fields**).
- A default worked out from other answers: a Talus default is a fixed value, today, now or the person's name. Use a
  calculation instead.
- A record name built from several answers: choose the layer's display field, or add a calculation that joins text.

Set up what you need by hand in **Manage** → **Fields** and in the map's **Form** tab.

### Repeats

Each repeat becomes a table with a **Parent record** field, and a relate from the layer keyed on the parent record's
ID. A repeat inside a repeat is not converted, and neither is any repeat in a form with no location question, because a
relate goes one level deep, from a layer with locations to a table. A repeat's count and its "show when" rule are not
kept: the crew adds as many related rows as they need. Rules and calculations in a repeat can read only the repeat's
own questions.

### Choices and cascading lists

A list on the choices sheet becomes a picklist when a single-choice question uses it. A choice filter of the
cascading kind, where a column of the choices sheet must equal an earlier picklist answer (`district=${district}`),
becomes dependent choices. A code that appears twice in one list is kept once. A picklist made by an import holds at
most 2,000 choices.

### Changed on the way

- A multiple-choice question becomes a text field holding the chosen codes, separated by spaces.
- A time question becomes a text field (HH:MM).
- Start and end times are filled with the time the record is first saved. Talus also records when each record was made
  and changed.
- A username question is filled with the person's name as Talus shows it.
- A photo question turns on attachments and the form's photo prompt; the crew attaches photos to the record.
- A group inside a group joins the outer group, and a group's "show when" rule is copied onto each of its questions.
- A name Talus keeps for its own columns (such as `notes` or `id`), or one already taken, gets another key; the label
  is unchanged.
- A single-choice question with an Other choice gets Other in its list, without the box to type what Other is.

## Import data

There are two import paths:

- **Catalog → Layers → Import** (publishers): built for large files, in four steps. **Source**: choose **A file**
  or **A web address**. **File** or **Address**: pick the file, or paste the address and click **Check**.
  **Target**: **New layer**, or **Existing layer** to add the features to a layer of
  the same geometry type. **Options**: read the summary and click **Import**. The upload runs as a background job,
  and the dialog shows rows processed, inserted and refused. Closing the dialog does not stop the job, but progress
  is only shown in the dialog. **Cancel import** stops it at the next batch, and rows already imported stay. Rows that
  fail are refused with a reason, a sample is listed (`row …: reason`), and the rest are imported. New layers from this
  path are stored in WGS 84.
- **Import features** in a layer's data table (editors): for smaller files. Talus first runs a dry run showing how many features
  are ready, which rows will be skipped and why, and which columns match no field. Click **Import … features** to
  insert the valid rows. Geometry is reprojected to the layer's coordinate system, and columns are matched to fields by
  name.

**Keep a layer up to date from a web address.** In **Import**, choose **A web address**, paste the address of a public ArcGIS
feature layer or a GeoJSON file and click **Check**. **Copy once** imports the layer as before, and the copy doesn't
change afterwards. If the service gives fewer features than it counted, nothing is imported and Talus says so; try again. **Keep up to date** has the Talus server read the address on a schedule: nightly at an hour, every so
many hours (one hour is the shortest), or only when you click **Refresh now**. The schedule keeps a time zone, your
browser's when you set the source up; a time in the source that carries no time zone of its own is read in that zone
too. A layer kept up to date is always a new
layer, and it can't be edited in Talus while its source is attached. Your sources are listed under **Catalog → Data
sources → Web addresses**, where you can change the schedule, refresh, or **Detach**. Detaching ends the refresh and
leaves an ordinary layer you can edit. Only public sources work: no sign-in, and no key in the address. If the address
is inside your organization's network, an administrator must approve that host first. If a refresh fails, the layer
keeps its last good copy and the list says why.

| Format | Import (Catalog) | Import features (data table) | Needs |
|---|---|---|---|
| Shapefile | Yes | Yes | All parts in one .zip. Choose the coordinate system if the .prj has no EPSG code |
| GeoPackage (.gpkg) | Yes | Yes | |
| GeoJSON (.geojson, .json) | Yes | Yes | |
| CSV | Yes | Yes, point layers only | A lon/lat pair (WGS 84), or an x/y or easting/northing pair plus a chosen coordinate system |
| KML / KMZ | Yes | No | Coordinates. Overlays and network links are skipped |
| GeoParquet | No | Yes | WKB geometry and an EPSG coordinate system |
| ArcGIS feature layer or GeoJSON URL | Yes | No | A public service that allows browser access. A copy, not a link. ArcGIS date fields are copied as dates (the day in UTC); the time of day is not kept |

A geometry-less table can't take a file import. Add rows with **Add row**.

## Work in the data table

Click a layer's name in **Catalog** to open it, with **Table** and **Fields** views.

- **Columns** shows or hides columns. **Filters** builds conditions; click **Apply**, or **Clear all**. Click a column
  header to sort ascending, again for descending, and a third time to clear. Set **Rows** per page (up to 5,000).
- A value that is a date, or a date and time, is shown in your browser's date format and without seconds: *Sep 26, 2024*, or *Sep 25, 2024, 8:52 PM*. A time stored with a time zone is shown in your own time zone, so the day can differ from the stored one. A time stored without a zone is shown as written, and a date on its own never shifts. Hover over the value to see it exactly as stored. Filters, sorting, **Export** and the edit forms use the stored value. A record's detail and a map's pop-ups show dates the same way.
- The **Export** menu downloads **CSV**, **GeoJSON** (always WGS 84) or **GeoPackage** (layers only). Under **Output
  CRS** you can reproject CSV and GeoPackage. With rows selected, only those export. Otherwise the export follows your
  filters.
- **Calculate** writes into one owner-defined field: **X coordinate**/**Y coordinate** for points, **Length** for
  lines, **Area** or **Perimeter** for polygons (geodesic, in the unit you pick), or **Set value** for any layer. It
  applies to the selected rows, or to all filtered rows. Click **Preview count**, then **Apply**.
- For a table, **Add row** opens the row form. Open a row and use **Edit this row** to change it, or **Delete row**.
  Features on a layer are edited on a map (`guide-maps.md`).

## Read a record's detail

Clicking a row opens its detail: a location line (the point, or the center of the extent, in WGS 84), every attribute,
**Attachments** with enlarge and download, one section per relate listing the related rows, and **History**.
**History** shows each change: when, who, from which client, and each changed field's old and new values. It is shown
to signed-in users who can view the layer, never to anonymous visitors.

## When someone else saved first

Every record carries a version, and a save based on an outdated version is refused rather than overwriting the other
person's work (see `faq.md`). That is how the Talus web app and Talus Field work. A save from ArcGIS Pro, QGIS or
QField isn't checked this way, and the later one wins (`connect-desktop.md`). On a map, you see *"This … changed while
you had it open"*, with the choice of **Discard mine & reload** or **Overwrite with mine**. For a move the first
choice reads **Cancel**; for a delete, **Cancel** or **Delete anyway**. In a table's row form you see *"Someone else
changed this row — close and reopen it to edit the latest version."*

## Create a view

A view is a read-only, separately shared lens on one layer. In the source layer's **Manage** → **Views**, tick the
**Columns to expose**, optionally **Filter rows** (rows must match all conditions) and **Join a table**, enter a
**Title**, and click **Create view**. The view appears in the Catalog marked **View** and is shared on its own. Its rows
can't be edited, and the view itself can't be changed after creation: to change it, delete it and create a new one.

## Add a reference

A reference points at a service another organization hosts: an ArcGIS feature or image service, a GeoJSON URL, or XYZ
tiles. In **Catalog** → **References**, click **New reference**, paste the URL, click **Check**, then **Create
reference**. Nothing is copied. To copy the data into Talus instead, use **Import**.

## Delete and recover

Use the delete button on the Catalog row. Deleting a layer warns *"The layer is released and its data is wiped. This
can’t be undone."* Deleting a view removes only the view. Talus has no recycle bin. Whoever runs the server can
bring a single deleted layer back from a backup taken before the deletion, with its rows, fields, settings and
sharing; its attachments and its change history do not come back (`dr-restore-runbook.md`).

## Limits, and what Talus deliberately does not do

- The Catalog's **Import**, on a standard install: a 2 GiB upload, 4 GiB unpacked, 2 million features per job. A URL
  copy is built in your browser and refused past 512 MB.
- **Import features** in the data table: 50 MB per file, 50,000 features per upload. On a map, **Add layers** →
  **File** has the same limits for a Shapefile or GeoPackage. A zipped Shapefile may unpack to at most 256 MB, and a GeoPackage's layer must be an
  ordinary table, not a view or a table with computed columns. It sends GeoJSON and CSV in batches.
- Exports stop at 250,000 features, and an export too large to build at once is refused with a request to
  filter it. **Calculate** works on up to 50,000 rows and has no formulas or expressions. It can't write a field that is
  calculated on every save.
- Geometry is two-dimensional point, line or polygon. Rasters are a separate item type (`guide-imagery.md`).
- No versioning (no branches, reconcile or post) and no topology rules.
- Field names and types are permanent. Relates create no database constraints.
- A calculation reads at most one field of one record of another layer, as of the record's last save; it can't count
  or total across a layer. A layer or field a calculation reads can't be deleted or retired, and a calculated field
  can't have a default value.
- Views are read-only and can't be edited after creation.
- Deleting is permanent inside the portal.

## If something goes wrong

- *"This file doesn't say which coordinate system it uses. …"*: the **Options** step of **Import** shows the
  coordinate-system search. Pick the system and click **Import** again.
- *"source geometry is …; the target layer is …"*: append to a layer of the same geometry type, or import as a new
  layer.
- *"these coordinates look like longitude/latitude degrees …"*: the chosen system is wrong. Choose WGS 84 (EPSG:4326).
- *"This service needs a sign-in. Talus holds no ArcGIS token …"*: only public services can be copied. Export a
  Shapefile or GeoPackage from the source and import the file.
- *"file too large (max 50 MB)"*: use **Import** in the Catalog instead. On a map, **Add layers** → **File** shows an
  **Open Import in the Catalog** button when a file is too large, or has too many features, for it.
- *"field '…' has data; retire it (set active=false) instead of deleting"*: click **Retire**.
- *"field '…' is used by view layer(s): …"* or *"… view layer(s) depend on this layer. Delete them first, then release
  this layer."*: delete those views first.
- *"This layer is protected from deletion. …"*: turn off delete protection in **Manage** → **Settings**.
- *"This layer does not allow adding features."* (or editing attributes, moving or reshaping, deleting): the owner's
  settings forbid it. Ask the owner.
- *"Export INCOMPLETE: …"*: narrow the export with a filter or selection and export the rest separately.
- *"attachment too large (max 25 MB)"* or *"feature already has the maximum 50 attachments"*: shrink or remove files.

## Related guides

- `guide-portal.md`: sharing, metadata and Open Data
- `guide-maps.md`: maps, styling and editing on the map
- `guide-geocoding.md`: turning addresses into points
- `guide-imagery.md`: rasters and imagery
- `guide-administration.md`: users, roles and backups
- `guide-databases.md`: pulling tables from a SQL database
- `connect-desktop.md`: QGIS, ArcGIS Pro and QField
- `api-guide.md`: scripting against the API
