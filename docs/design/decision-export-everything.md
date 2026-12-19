# Design note: one export of everything

**In Talus since:** v1.3.0 (December 2026) · **Decided:** 5 December 2026, by the
project lead

This is the public version of the decision behind **Admin → Export everything**. Section numbers match the working
document, so a reference to `decision-export-everything.md §3` points at §3 below. Sections that hold only working
detail are left out, which is why the numbers skip; Security and Licence have no number in the working document
either. The labels F4.1 to F4.18 are the choices in §4. For how to use the feature, see
[`guide-administration.md`](../guide-administration.md).

## §1 The problem

Talus has always let you take your data elsewhere: every layer downloads as a GeoPackage, Shapefile, CSV or GeoJSON,
QGIS and ArcGIS Pro read every layer through the standard doors, and a backup holds everything. What was missing was
a single act. Getting a whole server's data out meant one download per layer, and the per-layer download stops at
250,000 rows because it builds its file in memory.

The decision: an administrator presses one button and Talus writes every layer, table and attachment into one
archive of files that open without Talus.

## §3 The design

### What the archive holds

One zip file:

| Part | What it is |
|---|---|
| `layers/` | One GeoPackage for each layer and each table, with every row |
| `attachments/` | The attached photos and documents, in a folder for each layer and each row |
| `web-maps/` and the like | The definition of each web map, story map, dashboard and report, as JSON. A record; no other software reads them |
| `metadata/` | Each item's metadata as ISO 19139 XML |
| `lists/` | CSV lists of every item with its owner, every account, the groups and their members, who shares what, and every pick-list value |
| `rasters/` | Imagery, as stored. Only when it is asked for |
| `README.txt`, `manifest.json` | What each part is; and every file with its size and SHA-256, every layer with its row count |

Not in it: how a layer looks and works in Talus (its colors and symbols, its form, its field rules and calculations,
and its links to related tables); the history of edits; server logs; backups; the basemap; reports already produced; and
a view's rows (a view shows another layer, whose rows are there; the list of items gives the view's columns and filter).
The README in the archive has the full list. And nothing secret, as Security below sets out.

### How a layer is written

- **Every row.** Rows are read in batches and written straight to a file on disk, so the size of a layer is bounded
  by the disk and not by memory.
- **A column for each field.** In Talus's database the fields a layer's owner defined sit together in one JSON
  column. Written out that way a layer would open as one column of braces. The export writes one real column per
  field, with the field's own type: text, whole number, decimal, date, yes or no.
- **Nothing dropped without saying so.** A value that does not fit its field's type is kept as text in a column
  beside it. A value stored under a name that is no field of the layer is kept in one last column. Both are counted
  and listed in the README.
- **Pick-lists.** A pick-list field holds its stored code, and the list is written in the place the GeoPackage
  standard gives for coded values. QGIS reads that and shows the words.
- **Geometry** in the layer's own coordinate system, unchanged, with a spatial index.
- **Attachments** are files in folders. Each layer's GeoPackage also holds a plain table listing them against their
  rows, so any software can join a row to its files.
- **Each layer is a snapshot of itself.** A layer is read inside one read-only snapshot, so its file shows it at a
  single moment even while people go on editing. Different layers are read at different moments, and the manifest
  gives each one's. A backup, not an export, is the copy of the whole server at one instant.

### How it runs

The export runs in the background, one at a time. Before it starts, Talus checks that the server has room for it
with a reserve left over, and refuses with both numbers if it does not. One archive is kept: a new export replaces
the old one when it is complete. An archive is removed after seven days. A canceled or failed export, and one cut
short by a restart, leaves nothing on disk.

### How the archive is handed over

The portal signs its requests with a token in a header, which an ordinary browser download cannot carry. Fetching the
file through the page instead would put the whole archive in the page's memory, which works for a few megabytes and
not for many gigabytes. So when an administrator presses **Download**, the page asks the server, signed in, for a
link that works once and for one minute, and points the browser at it. The browser then saves the file the ordinary
way, at any size.

## §4 The choices

| | Choice | What was decided |
|---|---|---|
| F4.1 | What is in it | The parts in §3. The lists include every account's name and email address; the README says so |
| F4.2 | Imagery | Left out unless asked for, with its size shown first. It is usually the largest part and often still exists where it came from |
| F4.3 | How it runs | In the background, one at a time, one archive kept, room checked first, removed after seven days |
| F4.4 | Who | Administrators only, signed in as a person. Every act is written to the audit log |
| F4.5, F4.8 | How it is described | Beside the other two kinds of copy, in the same words wherever it appears: a backup is a copy Talus can restore from; the upgrade's safety copy lets an upgrade go back; an export is a copy you can open without Talus |
| F4.6 | Licence | Core |
| F4.7 | A layer fed by a web address or a database | Its rows as they stand. The list of items gives the kind of source and its host, never its full address or a connection's details |
| F4.9 | How the archive is handed over | The one-use link in §3, with a signed-in download kept beside it for scripts |
| F4.10, F4.11 | "Export every row" for one layer | Not in this version. The background job is built so that a later version can offer it |
| F4.12 | Photos stored inside the GeoPackage | Turned down. Files in folders open with nothing installed; the table in each GeoPackage joins them to their rows |
| F4.13 | A layer's own fields | Real, typed columns, as §3 says. The per-layer download is unchanged for now |
| F4.14 | Pick-lists | The code in the column, the list in the GeoPackage's standard place |
| F4.15 | Field projects | Listed, but the project file is not in the archive: it carries a working access token |
| F4.16 | Encryption | The archive is not encrypted. It is meant to be opened with ordinary tools; the page and the guide say it is a plain copy of everything |
| F4.17 | Load on a busy server | It starts when the button is pressed and reads one layer at a time. There is no schedule: a scheduled export would be a second backup system |
| F4.18 | The verification suite | The suite's script for this feature only makes requests that must be refused. It never starts an export, because the suite runs on real servers |

Also decided: where the definition of a map or another item holds a web address it points at, such as an outside
layer's address, the archive writes the host and path and nothing after a `?` or `#`, because that is where an
address can carry a key. A link inside text a person wrote, such as a link in a dashboard's text, is left as
written, with one exception: the value of a part of it named as a key, such as `token=` or `apikey=`, is removed. A
key is not part of what anyone meant to write.

## Security

This is the one act that reads everything, so who may do it and where the result sits were decided first.

- **Who.** Every route needs the administrator role, read from the sign-in token itself, so it still refuses when
  the authorization service is down. It also needs a person: a service account is refused whatever role it holds.
- **What is never in the archive.** Passwords and their hashes; access tokens and their hashes; keys; the server's
  settings file; stored connection details, including a database connection's user name; the secret of a backup
  destination, a delivery target, a geocoder or the AI service; and a field project's file. The lists are built
  from a fixed set of named columns, and a test fails if any part of the export so much as names a column that
  holds a credential.
- **Where it sits.** In a folder of its own on the server's storage volume, open to the API's own account only. The
  web server in front of Talus does not have that volume, and no route sends a file from a path a request supplies:
  the file sent is the one in the folder named by the export's own id.
- **The link.** It is made only for a signed-in administrator, is 32 random bytes, works once, stops working after a
  minute, and names no export, so it cannot be pointed at another archive. Only its SHA-256 is stored. A wrong, used
  or expired link gets the same plain 404.
- **Names.** A layer's title and an attachment's file name are text people typed. Nothing a person typed is used as
  a path in the archive: each name is rebuilt from letters, digits and underscores and joined to an id the server
  made.
- **Spreadsheets.** A cell in a CSV list that a spreadsheet would run as a formula is written so that it is not.
- **The audit log** records each export started, finished, canceled, deleted and removed, and every download: which
  administrator, and by which of the two ways.

What the archive does hold is sensitive, and the page, the README and the guide say so plainly: every layer, shared
or not; every account's name and email address; the name of whoever made or last changed each row; and every photo,
with whatever it carries about where and when it was taken.

## Licence

Core. Taking your own data out whole is part of what makes an open-source GIS trustworthy, and it belongs to every
installation.

## What it is not

It is one plain export. It is not a tool for moving to another product, it does not write formats beyond GeoPackage
for layers, it is not kept in step with anything, and it does not run on a schedule.
