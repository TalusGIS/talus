# Changelog

All notable changes to Talus GIS are documented here. Versions follow semantic
versioning; entries describe the product surface, not internal development history.

## v1.6.0 (2026-12-25)

The portal's dialogs, pages and buttons rebuilt to one pattern, with one Import and one New layer in the Catalog. Transfer now moves everything a departing person owns. **A new api image. No database
migration.**

### ★ Read before upgrading

- **Upgrade with the command or by the standard procedure,** both in `docs/upgrade-runbook.md`, from 1.5.1, 1.5.0, 1.4.0, any 1.3 release, 1.2.0 or any 1.1 release. Coming from before 1.5.0, read the
  1.5.0 entry below as well: that release has a database migration.
- **Talus+ needs the 1.6.0 bundle.** Keep it outside the install folder.
- **Talus Field updates itself.** After the upgrade, open it once with a signal, close it fully and open it again.
- **Buttons have moved.** Nothing has to be set up again, and nothing people made is changed. The user guides in `docs/` describe the screens as they are now.
- **An account that still owns anything cannot be deleted.** Use Transfer… on the Users page first; it now moves everything the person owns.

### Changed

**The Catalog**

- **Import and New layer take the place of six buttons on the Layers tab.** Import asks first what you are bringing in: a file, a web address, an ArcGIS web map, an XLSForm or a list of addresses. New
  layer asks what kind: a blank layer, a table or a task layer. The Maps tab has Import as well, for an ArcGIS web map.
- **Talus+: the Dashboards, Stories and Reports lists have the Catalog's search and filters.**
- On a layer's table page, the button that adds features from a file is named **Import features**.

**Dialogs and pages**

- **Dialogs work one way across the portal.** Escape closes a dialog. A click beside it no longer does, and a dialog asks before it discards what you entered. Cancel is at the left and the one filled
  button at the right.
- **Manage lists its sections down the left and stays open when you save.** It says Saved, and asks before it drops something you entered. The same frame serves a layer, a map, a raster, a reference and
  a field project. Use in… opens on its choices.
- **Admin: the Users page has a search, and a ⋯ menu in each row** for Transfer…, Reset password, Disable and Delete. **Backups** is now **Backups & recovery,** and shows first what is in effect: the last
  good backup, the schedule, how long backups are kept, and encryption.
- **In a map, each tab of a layer's panel says where a change goes:** to this map only, or to the layer in every map that uses it. A change to the layer is saved with **Save to layer**.
- **Reset to default on the Style and Form tabs asks first.** It writes to the layer for every map, and on the Form tab it removes the layer's whole form.
- **Talus+: the dashboard, story map and report editors have a bar across the top with Save always in view,** and ask before unsaved work is lost.
- **Sign out asks first** when a map, dashboard, story map or report has unsaved changes.
- **Text, borders and focus marks are easier to see** in the light and the dark theme: small labels, the outlines of fields and buttons, and the off position of a switch.

**People and ownership**

- **Transfer moves everything a departing person owns.** On the Users page, Transfer… now moves rasters, field projects, picklists and groups and, on Talus+, dashboards, stories and reports, as well as
  maps and layers. It then lists what is left to do: a report the new owner cannot run until its layers are shared with them, a field project whose crews need a new file, and a picklist that was renamed
  because the new owner already had one of that name.
- **An account cannot be deleted while the person still owns any of these.** Before, only maps and layers held a delete back. The refusal names what is still owned.
- **Disable says first what will stop:** how many field projects' crews lose their connection, and how many scheduled reports pause.
- **A picklist, dashboard, story or report can be given a new owner by itself:** a picklist on the Domains page, the others in their Share dialog. A report is transferred by an administrator only.
- **A field project that has changed owners can no longer be regenerated,** because it still signs its crews in as the person who generated it. Generate a new one from its map and send crews the new
  file. The same holds while that person's account is disabled.

**Talus Field (Talus+)**

- **With a weak signal, the maps on the phone come first.** When the server is slow to answer, the list shows the packs already on the phone after a moment. After ten seconds it says that Talus is not
  answering and offers Try again.

### Fixed

- **Editing a user no longer changes what it could not read.** If the server could not read a person's role or groups, saving their record could make them a viewer or take them out of their other
  groups. Neither is sent now unless you choose it.
- **Import: a coordinate system belongs to the file you chose it for.** One chosen for a file was also used for the next file picked in the same window, which could put a layer in the wrong place. The
  same went for a time zone.
- **Talus+: New ▸ Dashboard, Story map or Report, chosen from inside an editor of the same kind, opens an empty editor.** It kept the open item on screen as the new one, and Create made a copy of it.
- **Talus+: opening a story or a dashboard that shows a map no longer leaves "recovered" unsaved changes on that map.** Restoring them and saving could write the story's or the dashboard's view into the
  map.
- **Talus+: Tasks ▸ Assign no longer reopens a task that was completed in the meantime.**
- **Talus+: the New menu offers Dashboard, Story map and Report to publishers and administrators only.** A viewer was offered all three, and each opened a page that said the editor isn't available.
- **Smaller fixes:** a Test result in Admin's Geocoders or Delivery targets no longer shows in the next form opened; Import drops a Check that answers after the address was changed; Import's "Existing
  layer" lists every layer, not only those the Catalog's filters were showing; Transfer… offers only people who can sign in; when the first save of a map is refused, the reason is in the Save map dialog.

## v1.5.1 (2026-12-21)

Sign out in Talus Field, and backups that say so when they fail. **A new api image. No database migration.**

### ★ Read before upgrading

- **Upgrade with the command or by the standard procedure,** both in `docs/upgrade-runbook.md`, from 1.5.0, 1.4.0,
  any 1.3 release, 1.2.0 or any 1.1 release. Coming from before 1.5.0, read the 1.5.0 entry below as well: that
  release has a database migration.
- **Talus+ needs the 1.5.1 bundle.** Keep it outside the install folder.
- **Talus Field updates itself.** After the upgrade, open it once with a signal, close it fully and open it again.

### Changed

- **Talus Field: Sign out is always in Settings,** with or without a signal. It asks first, and says what happens
  to the packs and to edits that have not synced. A signed-out phone opens no pack until its person signs in again;
  the edits wait and sync then.
- **Talus Field: on a shared phone, nobody's unsynced edits are removed without a question.** When a different
  person signs in, the app says whose edits are waiting and how many, and offers to keep them.
- **Talus Field: Remove says how many unsynced edits go with the pack.**

### Fixed

**Backups**

- **Failed backups no longer pile up.** A backup that failed was tried again every hour, and each try could leave
  another copy of the databases, by default on the server's own disk. Now an incomplete copy is removed at once,
  and a complete one is kept only until a later run has stored a newer one. Files that earlier releases left are
  not removed.
- **`scripts/talus-doctor.sh` goes by the last backup that succeeded,** and warns when the newest one failed. It
  counted a failed one as a backup.
- **A backup that breaks off,** on a full disk for example, no longer leaves a database connection open.

**Talus Field**

- **You are told when a photo did not upload.** After a save, the message closed together with the form, and nobody
  saw it.
- **The storage probe and "Opening map…" have a way back.** In the installed app, the only way out was to close it.
- **The screens fill the phone from edge to edge.** A thin border showed around the list of maps and Settings.

## v1.5.0 (2026-12-20)

Import an ArcGIS web map, a faster layer list, and fixes to sharing, sign-in and working without a signal. **A new
api image and one database migration.** No record is changed by it.

### ★ Read before upgrading

- **Check the sharing of anything you meant to keep private.** Faults in earlier releases could leave an item public
  after you made it private. See Security, below.
- **Save your maps before the upgrade.** Unsaved changes to a map that an earlier release kept in a browser are not
  offered back.
- **After the upgrade, reload the portal twice in every browser.** The first reload can still run the old one, which
  can show old copies. People who use Talus Field then open it once while they have a signal.
- **Upgrade with the command or by the standard procedure,** both in `docs/upgrade-runbook.md`, from 1.4.0, any 1.3
  release, 1.2.0 or any 1.1 release. Coming from before 1.3.0, read the 1.3.0 entry below as well.
- **This release has one database migration, so back up first.** It lets a username be used again after its person
  was removed, and changes no record.
- **Talus+ needs the 1.5.0 bundle.** Keep it outside the install folder.

### Added

- **Import an ArcGIS web map.** A publisher can import a public ArcGIS web map from the Catalog. Its layers arrive
  in order as references to the services they already use, with filters, pop-ups, labels, bookmarks and the starting
  view, and a report lists everything that did not come across. Any feature layer can be copied into Talus instead,
  keeping its single-symbol, unique-value or number-range colors. The Talus server fetches nothing: your browser
  does the reading.

### Security

- **Sharing is saved as it is shown.** Two faults could leave an item public after you made it private: the portal
  could show an old copy of the sharing when the server was slow, and the Talus+ sharing dialog could put back the
  earlier choice when your sign-in renewed. Save now sends exactly what is on the screen, says so when it fails, and
  tells you if somebody else changed the sharing meanwhile.
- **A publish to Open Data is made whole or not at all.** One that broke half way left the item public, said that it
  had failed, and was missing from the activity report.
- **Admin no longer says that public sharing is off when it may be on.** If the server's answer was lost while the
  switch was turned on, the page went on saying that nothing was served publicly.
- **The portal no longer keeps copies of lists and records in the browser.** On a shared computer, the next person
  to sign in could be shown some that the person before had opened. Unsaved changes to a map are now offered only to
  the person who made them.
- **Sign out no longer stops at a question.** The sign-in service could ask "Do you want to log out?" and stay
  signed in until somebody answered. On a shared computer, close the portal's other tabs too: one left open can go
  on for a few minutes.
- **A saved password or token is never sent to an address it was not entered for.** If you change the address of a
  database connection, a locator or the mail server, Talus asks for the password or token again.
- **Export everything cuts keys and passwords out of more places:** addresses in descriptions, metadata and group
  summaries, and a key inside an address that is part of another one.
- **The Helper sends diagnostics only while their preview is on the screen** (Talus+). Ctrl+Enter could send them
  before the preview was shown.

### Fixed

**Without a signal**

- **Talus Field starts without a signal after the portal was opened in the same browser.** Opening the portal, or
  signing out of it, removed the files Field needs to start; packs and unsent work were not touched. If a browser
  has lost them, Field fetches them again the next time it starts with a signal.

**Work that was lost or refused**

- **When the server or the sign-in service does not answer for a moment, the page and what you typed stay,** and
  most pages say what could not be refreshed.
- **A form no longer refuses a value that Talus would accept, or freezes while it checks a custom pattern.** Names
  with accents were refused under some patterns. A long whole number that a browser would round is refused in words;
  use a text field for it.
- **A person is added whole or not at all.** When the sign-in or permission service failed in the middle, the person
  could sign in but saw nothing that was shared with the organization.
- **A username can be used again after its person was removed.** Adding them was refused with "already exists".
- **Large batch geocoding, and an import that fails during a backup, no longer hold up other people's requests.**

**Wrong results**

- **A layer refreshed from an ArcGIS service no longer misses a feature** when the service changes while it is read.
- **A dashboard fits the window.** In one narrower than about 1,340 pixels the right side was cut off, so boards
  look different there than before. At any width, figures, dates, pie names and gauge scales that were cut off or
  written over each other are now whole, smaller or shortened with dots. A phone still scrolls sideways.
- **Gauges and charts are drawn again** after a filter that matched nothing is taken off.
- **The Tasks page shows the tasks of the person and layer you chose,** also when answers arrive out of order.
- **The two sides of a story's Before/After swipe stay at the same view** when a reader moves the map.
- **A saved map's notes are always drawn,** and an ArcGIS layer shows its fields' display names and real dates in
  pop-ups and tables.

**Upgrades and recovery**

- **An upgrade works on a server whose `admin` account was removed, and does not make the account again.** It
  stopped at that point before. `docs/install-runbook.md` says how to make an administrator on purpose.
- **The upgrade command is safer:** two cannot run on one server at once, the server is checked again after you
  answer its question, the safety copy is written to the disk before anything is changed, and a copy that is not
  whole is never put back.
- **The commands that the upgrade and the doctor print work as printed.** The doctor names an upgrade that did not
  finish, and says to run it with `sudo` instead of calling the install broken.

### Changed

- **The list of layers, and maps of ordinary layers, open faster.** The server was doing needless work before every
  permission check and every map tile.
- **The map sends your sign-in only with requests for this server's own tiles and rasters.**
- **Documentation:** the README and FAQ say that when two people save the same feature from ArcGIS Pro, QGIS or
  QField, the later save wins. They said every second save was stopped, which is true in the web app and Talus
  Field.

## v1.4.0 (2026-12-17)

Color a layer by number range, a layer's own colors in ArcGIS Pro and QGIS, and QGIS's OGC connection working on
an installed server. **A new api image and one database migration.** No record is changed by it.

### ★ Read before upgrading

- **Upgrade with the command or by the standard procedure,** both in `docs/upgrade-runbook.md`, from 1.3.2, 1.3.1,
  1.3.0, 1.2.0 or any 1.1 release. Coming from before 1.3.0, read the 1.3.0 entry below as well.
- **This release has one database migration, so back up first.** The upgrade command takes its own safety copy; the
  standard procedure starts with a backup. The migration lets a third kind of style be saved and changes no record.
- **Talus+ needs the 1.4.0 bundle.** Keep it outside the install folder.

### Added

- **Color a layer by number range.** In **Style**, choose **Number ranges** and a number field, such as year built
  or pavement condition. Talus makes the ranges from equal-sized groups or equal steps, or you type the edges; 2 to
  10 ranges, with an optional starting number so that a placeholder such as a year of 0 is not drawn as the oldest.
  The ranges show on the map, in the Layers panel, exports, dashboards, public maps and, with Talus+, Talus Field. A
  QField project made from the layer takes one color and says so, as it does for categories.
- **A layer opened in ArcGIS Pro, QGIS or ArcGIS Online through its FeatureServer link arrives in its Talus
  colors:** one color, categories or number ranges, with the same legend words. Widths, dashes, fill and outline
  come across; point icons arrive as plain circles. Until now every Talus layer arrived in one blue. A project that
  already holds the layer keeps the style it has; add the layer again to take the new one. In QGIS, a record that
  falls in no range is not drawn; `docs/connect-desktop.md` says how to add a class for it.

### Security

- **A public map's colors no longer give a signed-out visitor a list of your organization's people.** A layer
  colored by a list of people, such as a task layer's "Assigned to", put every person's sign-in name and name into
  the map's style. A visitor now sees those records under "Other or no value". Signed-in people see the map as
  before.

### Fixed

**Things that failed**

- **QGIS can now open a layer through the OGC API Features connection on an installed server.** The connection
  pointed QGIS at an API description that an installed server does not publish, so QGIS stopped with "Download of
  API page failed". Each OGC connection now publishes a short description of its own, and QGIS reads it. A
  connection file downloaded from "Use in…" before this release works as it is.
- **A layer stays on the map when the field its style reads is retired.** The layer vanished from the map while its
  legend stayed. It is now drawn in its default color.
- **A server error shows its error code.** When the server failed in a way it did not expect, the message read
  "Request failed with status 500", or "HTTP 500" on Talus+ pages and in Talus Field, with no error code, and the
  server's log did not file the fault under one, so neither the Helper nor an administrator could find it. The
  message now reads "Something went wrong on the server" with the code, a page that shows a failure with its status
  shows the code beside it ("Save failed (HTTP 500, error code 1a2b3c4d)"), and the log records the fault under it.

**Wrong results**

- **Talus Field, online, draws a layer colored by category in its colors.** Every record was drawn in the gray
  "No value" color.
- **Talus Field's datum search asks you to sign in, or download a pack, when the phone has neither.** It said it
  needed a connection.
- **A saved style shows its colors at once.** The layer could stay gray until the map was moved.
- **Labels turned on show at once.** The features already in view could stay unlabeled until the map was moved.
- **The PNG export's legend no longer cuts the end off its longest line.**

### Changed

- **A join view can no longer show who edited the joined table.** Its "created by" and "updated by" columns are no
  longer offered when you make the view, and a request for them is refused; they can still be used to match the
  join. A view made before this release that shows them keeps them.
- **Documentation:** the maps guide describes number ranges, and the desktop guide says what carries over to Pro
  and QGIS.

## v1.3.2 (2026-12-15)

Fixes only. **A new api image and two database migrations.** No record is changed by them.

### ★ Read before upgrading

- **Upgrade with the command or by the standard procedure,** both in `docs/upgrade-runbook.md`, from 1.3.1, 1.3.0,
  1.2.0 or any 1.1 release. Coming from before 1.3.0, read the 1.3.0 entry below as well.
- **This release has two database migrations, so back up first.** The upgrade command takes its own safety copy; the
  standard procedure starts with a backup. The migrations rebuild the index that a lookup calculation reads by:
  under a second for a layer of 300,000 records in our test.
- **Talus+ needs the 1.3.2 bundle.** Keep it outside the install folder.

### Fixed

**Work that was lost**

- **Talus Field keeps the open form** when signal comes back after the app was opened without it, and when your
  sign-in session ends while you are working. The form was closed and what was typed lost. The pack stays open; the
  sign-in card waits until you go back to the map list.

**Saves that were refused**

- **"A date plus days" that lands past the year 9999** leaves the field empty. The record could not be saved at all.
  A result before the year 1 is empty too, where a wrong date was saved without a word.
- **A long text in a field another layer looks up by** (over about 2,700 characters) is saved. The save was refused.
- **A "required when" rule on a field that was later retired** no longer stops a save. A server that reached this
  state on v1.3.0 is mended by the upgrade.

**Wrong results**

- **The form's preview of "a date plus days"** agrees with what is saved for a year before 100.

**Slow**

- **A value looked up from a large layer is read through its index.** Since v1.3.0 it was read by going through that
  layer record by record on every save: close to half a second for each lookup on a layer of 330,000 records, which
  could make Recalculate and large imports very slow.

**Things that failed**

- **Talus Field no longer stays on "Offline" after the signal is back.** The map list could go on saying Offline,
  with Try again doing nothing, until the app was closed and opened again.
- **A pack rebuilt while a phone downloads it** no longer ends in "ask for a rebuild" or "HTTP 409". The phone
  fetches the new build, or says the pack is being rebuilt and carries on when you press Resume.
- **A pack download carries on when you open a map.** It stopped after about five minutes, the list showed it as
  paused, and Resume said it was already downloading.
- **A Talus Field form with a date or a date-and-time field no longer slides sideways on an iPhone.** The date boxes
  were drawn wider than the screen.
- **Talus Field's "Changed by someone else" screen fits the phone** when a value or a field name has no place to
  break (an asset tag, an email address): the long word wraps. The screen had to be dragged sideways to read
  "Theirs". A photo or file with a very long name no longer pushes Remove off the screen.

## v1.3.1 (2026-12-13)

Fixes only. **A new api image, and no database migration beyond v1.3.0's.**

### ★ Read before upgrading

- **Upgrade with the command or by the standard procedure,** both in `docs/upgrade-runbook.md`, from 1.3.0, 1.2.0 or
  any 1.1 release. Coming from before 1.3.0, read the 1.3.0 entry below as well.
- **Talus+ needs the 1.3.1 bundle.** Keep it outside the install folder.

### Security

- **Slow downloads can no longer stall the server.** About ten slow downloads at once could leave everyone else
  waiting. Where a raster is public and downloadable, no sign-in was needed.
- **Removing access takes effect whole.** When one share in a change was removed a moment before by someone else,
  the rest of that change could be left in place: a share kept that should have gone.
- **Export everything leaves out more keys.** A key after a `#` in a web address, a key whose name is partly
  encoded, and a user name or password written into any address are now removed, as a key after a `?` already was.

### Fixed

**Work that was lost**

- **The portal no longer throws away unsaved work when the sign-in renews,** about every four minutes. It affected
  the feature form, the form and pop-up editors, sharing, settings and other screens.
- **A refresh from a web address or a database no longer erases a value calculated when the record was created.**

**Saves that were refused**

- **A required field that the server fills in,** such as a running number, no longer blocks Save.
- **Retiring or deleting a field that the form requires** is now refused, with the reason. Until now it was allowed,
  and some records could no longer be saved.
- **Talus Field, on a map with no downloaded pack, saves after the first few minutes.**

**Wrong results**

- **A running number set on a field that already holds numbers** goes on from the highest one.
- **Restoring one layer brings back the labels worked out from a running number.** A field whose calculation was
  added after the backup is left empty, and the restore says to run Recalculate.
- **On a view layer, "is" on a date-and-time field finds its records.**
- **A Yes/No condition left at Yes in the form editor is saved as Yes.**
- **A web source refreshed only by hand reads times in the time zone the dialog names.**
- **An X or Y filled in when a record is created** follows coordinates that were typed.

**Things that failed**

- **A GeoJSON source with a nested or mixed property loads.**
- **A GeoJSON file holding one very large shape is imported again.** 1.3.0 refused a shape of more than 100,000 points.
- **Make tasks says which records have no location,** where it answered with a server error.
- **A view filter that is not a date or a number gets a sentence,** where it got a server error.
- **Deleting a layer while an export or a backup reads it** no longer holds up everyone who opens it.
- **A layer delete that has to stop part way** puts the layer's owner and shares back and changes nothing, where it
  could leave the layer without its owner.
- **The upgrade command** says so when the Talus+ bundle is in the install folder, and no longer takes another
  program for an upgrade after a power cut.
- **Applying a Talus+ bundle again for the same release** starts the api on the bundle's image, where it could
  keep running the old one.
- **Talus Field:** resuming a pack download uses far less memory on the server, and the automatic sync waits while a
  feature is being moved.

## v1.3.0 (2026-12-08)

Forms and tasks, a date-and-time field, layers kept up to date from a web address, one export of everything, and
one command to upgrade. **A new api image and seven database migrations.**

### ★ Read before upgrading

- **Upgrade with the new command, or by the standard procedure,** both in `docs/upgrade-runbook.md`, from 1.1.0,
  1.1.1, 1.1.2, 1.1.3 or 1.2.0. A server on one of these runs the new release's own copy of the command, as "The first time"
  there says. This release adds seven database migrations; the command takes its safety copy first, and the
  standard procedure asks for a `pg_dump -Fc` before it applies them.
- **Talus+ needs the 1.3.0 bundle.** An earlier bundle is refused.
- **OGC API Features now serves each field as its own property.** A script or project that read
  `properties.props` reads the fields by name instead.

### Added

- **Forms and tasks.** A field can be filled by the server: from the record's other fields, from another layer (a
  value looked up by key, the polygon a feature sits in, the nearest feature), as a running number, or as the time
  a status was reached. **+ New task layer** makes a task list in one step, and **+ Layer from an XLSForm** makes a
  layer from a survey form. Talus+: the Tasks page and Make tasks from assets; in Talus Field, the Inbox, Start,
  Pause, Complete and Decline, and related records added on the phone.
- **A date-and-time field**, stored as one instant and shown in each viewer's own time zone, in the portal, Talus
  Field, QField projects and the import doors.
- **A layer kept up to date from a web address.** Give Talus the address of a public ArcGIS feature layer or GeoJSON
  file; it refreshes a read-only layer by hand, nightly, or every so many hours. An address inside your network works
  only once an administrator approves its host.
- **Export everything.** Admin → Export everything writes every layer as a GeoPackage, with photos and lists of
  maps, people and sharing, into one archive that opens without Talus.
- **One command to upgrade.** `scripts/talus-upgrade.sh` takes a safety copy, upgrades, and goes back by itself if
  the new release fails its checks. A server on 1.1.0 to 1.2.0 can use it for this upgrade (see "The first time" in the
  upgrade runbook).

### Security

- **An uploaded GeoPackage can no longer keep the server busy.** A GeoPackage uploaded by a signed-in publisher
  could keep the server busy for minutes or longer. Uploaded GeoPackages are now read in a separate process with
  limits on time and memory.

### Fixed

- **If you use database pulls.** In versions 0.9.0-beta.10 through 1.2.0, on an installation that ran database
  pulls, an edit made in the portal could be recorded in the edit history without the name of the person who made
  it. The history row itself was written, with the time and the change. In the same period, a request that failed
  part-way could keep the part it had already saved. This release fixes both. Nothing needs doing when you upgrade.
  An installation that never set up a database pull is not affected. To see which history rows have no name, see
  "Edit history rows without a name" in the upgrade note.
- **A refused request no longer repeats what was sent.**
- **Talus Field keeps an open form when the sign-in renews.** It was lost about every five minutes online.
- **Talus Field no longer loses a save around photos:** a save made while photos were waiting to sync, and the
  rest of a save when the connection dropped while its photos were uploading.
- **A record made in Talus Field can be edited without a Refresh.**
- **The Users page and the last-administrator check counted only the first 100 holders of a role.**
- **An import or a refresh no longer stores a malformed position as a point at 0.**
- **Importing a GeoPackage written by QGIS, GDAL or Talus's own export no longer refuses rows** of its whole-number
  and yes/no columns.
- **The GeoPackage import refuses more kinds of file that are not a plain layer.**
- **Seeing whether a layer or raster is public now requires being able to view it.**
- **Talus Field gets a new device credential when its pack has changed,** and an expired credential no longer
  counts against the limit, so a renewal is not refused.
- **Talus Field no longer overwrites a photo waiting to sync with a later one.**

### Changed

- **Updated dependencies**, among them react-router, DOMPurify, httpx and uvicorn.
- **Documentation:** the guides describe each new feature, the release check and the export; new design notes.

## v1.2.0 (2026-12-01)

Optional release notices, the right version on Admin → Health, and a tighter check on one layer setting. **A new
api image and a database migration.**

### ★ Read before upgrading

- **Upgrade by the standard procedure** in `docs/upgrade-runbook.md`, from 1.1.0, 1.1.1, 1.1.2 or 1.1.3. Take the
  `pg_dump -Fc` its first step asks for: this release adds a database migration, which the procedure applies.
- **Talus+ needs the 1.2.0 bundle.** An earlier bundle is refused.

### Added

- **Release notices, off unless you turn them on.** An administrator can let the server ask GitHub once a day
  whether a newer Talus release exists. Nothing about your server is sent. When one is out, administrators see it on
  **Admin → Health**, with links to its release notes and the upgrade steps, and a small dot on the Admin tab. A new
  install asks during setup; an upgraded install asks on Admin → Health. Security fixes go to the latest release
  only, so it is worth knowing when one appears.

### Fixed

- **Admin → Health shows the release you are running.** Earlier releases showed "Talus 0.1.0" there and in the
  server's logs.
- **Reading which field titles a layer's pop-ups now requires being able to view the layer.** A signed-in user who
  could not view a layer could read the name of that one column.

### Changed

- **Documentation:** the FAQ and the security overview describe release notices; `SECURITY.md` says security fixes
  go to the latest release; `docs/design/` gains five design notes and a glossary of the terms used in code
  comments; a correction to the database-pull guide.
- **Updated Python dependencies**, among them FastAPI, Pillow and pyarrow.

## v1.1.3 (2026-11-25)

Two small changes to maps. **A new api image. No database migration.**

### ★ Read before upgrading

- **Upgrade by the standard procedure** in `docs/upgrade-runbook.md`, from 1.1.0, 1.1.1 or 1.1.2. Take the
  `pg_dump -Fc` its first step asks for.
- **Talus+ needs the 1.1.3 bundle.** An earlier bundle is refused.

### Changed

- **Every legend in the Layers panel starts shown.** Since v1.1.1 a legend of more than 12 values started hidden
  until you clicked the caret on its layer's row. It now starts shown like any other, and the panel scrolls. The
  caret still hides a legend you don't want to see.

### Fixed

- **A layer's display field is checked each time it is used.** If the starred field was later retired, or a view
  was redefined without that column, pop-ups and search results were still pointed at the old name and fell back
  to the feature's internal id. They now use the layer's first text field, the same as a layer with no star.
- **On a public map, a visitor who is not signed in is not pointed at an editor column.** If a layer's starred field
  was "created by" or "updated by", which visitors are never sent, their pop-up was titled with the feature's
  internal id. It is now titled with the layer's first text field. Signed-in users see no change.

## v1.1.2 (2026-11-25)

One fix for public maps. **A new api image. No database migration.**

### ★ Read before upgrading

- **Upgrade by the standard procedure** in `docs/upgrade-runbook.md`, from 1.1.0 or 1.1.1. Take the `pg_dump -Fc`
  its first step asks for.
- **Talus+ needs the 1.1.2 bundle.** An earlier bundle is refused.

### Fixed

- **On a public map, a pop-up is titled with the layer's display field for a visitor who is not signed in.** It was
  titled with the feature's internal id, while a signed-in user saw the display field, for example a parcel's
  address. Nothing needs setting again: the display field each layer already has is used.

## v1.1.1 (2026-11-25)

Three fixes to the web map, reported by people trying the public demo, and one to the installer. **No database
migration.**

### ★ Read before upgrading

- **Upgrade by the standard procedure** in `docs/upgrade-runbook.md`, from 1.1.0. Take the `pg_dump -Fc` its first
  step asks for.
- **Talus+ needs the 1.1.1 bundle.** The 1.1.0 bundle is refused.
- **No 1.1.1 bundle was issued.** Talus+ servers go straight to 1.1.2.

### Fixed

- **The Layers panel stays inside the map.** On a map with long legends the panel ran past the bottom of the page.
  It now scrolls, and a layer drawn by value has a caret on its row that shows or hides its legend. A legend of more
  than 12 values starts hidden.
- **The attribute table opens for a visitor who is not signed in.** On a public map it showed "Loading…" and never
  finished. Signed out, the table is read-only and has no Export button; public data can be downloaded from the Open
  Data page.
- **A click identifies the polygon under it, not its neighbours.** A click inside one parcel could also return the
  parcels beside it. Points and lines are as easy to hit as before.
- **The installer recreates the edge on every `--edge` run**, so an upgraded server serves the new release's web
  settings without the manual step the v1.1.0 note asked for.

### Changed

- **Bug reports go to GitHub Issues**, with a form. Questions and suggestions stay in Discussions, and security
  reports stay private.
- **Design notes.** `docs/design/` holds public versions of the design decisions that comments in the code refer
  to, starting with the visible range of a layer.

## v1.1.0 (2026-11-24)

Layers can be set to draw only at the zooms you choose. This release also tightens two picklist permissions and
fixes the map's scale readout. **A new api image. No database migration.**

### ★ Read before upgrading

- **Upgrade by the standard procedure** in `docs/upgrade-runbook.md`, from 1.0.0. Take the `pg_dump -Fc` its first
  step asks for.
- **Talus+ needs the 1.1.0 bundle.** The 1.0.0 bundle is refused.
- **Creating a picklist now needs the publisher or administrator role** (see Changed).

### Added

- **Visible range.** A layer can be drawn only between two zooms. Its owner or an administrator sets a default on the
  layer; anyone who can edit a map can give that map its own range, which replaces the layer's. Set it from the new
  **Visibility** tab in the layer inspector or **Visible range** in the layer's ⋯ menu, with named steps from Region to
  Buildings and the approximate scale at the map's centre. Outside its range a layer draws nothing and asks for none of
  its tiles, so a zoomed-out view of a large layer, such as a county's parcels, stays quick. The Layers panel greys
  the layer and says "Shown from zoom 14"; click that line to zoom in. **Zoom to** lands where the layer is drawn,
  and the printed legend leaves out layers that are not drawn. The range changes the drawing only: the table, export
  and the data are the same at any zoom, and it is not an access control.
- **Raster layers have the layer menu**, with **Zoom to** and **Visible range**.

### Changed

- **Creating a picklist (a domain) needs the publisher or administrator role**, like creating any other item.
  Before, any signed-in account could create one. Using existing picklists is unchanged.
- **A picklist's Used by list names only the layers you can view**; an administrator still sees all of them. Before,
  any signed-in account could see the name of every layer that used a picklist.
- **Questions, bug reports and suggestions** can go to GitHub Discussions as well as by email. Security reports still
  go to `security@talusgis.com`, never to Discussions.
- **Talus+ browser files are kept apart from the core app** and are fetched only when a page uses them. Search
  engines are asked not to list them or the Talus Field app.

### Fixed

- **The map's status bar shows the true scale.** It read twice the real figure.
- **The Sketch toolbar's Polygon button is no longer cut off.**

## v1.0.0 (2026-11-15)

Talus 1.0. The core is complete and validated against real municipal data; it ships as versioned releases with
digest-pinned images and per-release SBOMs. **1.0.0 is installed fresh**, and in-place upgrades, by the same procedure
as every release before it, begin here. This release adds streamed basemaps, a simpler Import data dialog and dates
that read as dates; moves every service to a current release; ships the U.S. datum correction files; and carries a
round of security fixes. **A new api image. Four database migrations.**

### ★ Read before installing

- **1.0.0 is installed fresh.** A server that ran a 0.9.0 beta is not upgraded in place: install 1.0.0 on a clean
  server (`docs/install-runbook.md`). In-place upgrades, by the upgrade runbook's standard procedure, begin with 1.0.0.
- **Why:** 1.0.0 moves the database, the sign-in server, the authorization service and the edge to current
  releases. The database's move changes the operating system under it, and a database created under the old one
  cannot simply be started on the new one.
- **Four database migrations, V115 to V118.** A new install applies them with the rest.
- **Talus+ needs the 1.0.0 bundle.** Its `BASE_IMAGE_REF` names this release's image; an older bundle is refused.

### Security

- A raster the server opens, whether just uploaded or already stored, is read with one named driver and never
  follows a reference inside the file to another file or address.
- A raster upload that names its own overview file is refused whatever case the reference is written in (the
  check compared one case only).
- A very long or deeply nested filter sent to the ArcGIS-compatible service can no longer tie up the server.
- A personal access token no longer counts as holding every role on the doors that also serve signed-out visitors.
  Before, a viewer's token could read the metadata of layers, maps and rasters the viewer could not open, and some
  doors told it it could manage items it did not own.
- A Talus Field device credential cannot edit through the ArcGIS-compatible service.
- A generated field project's credential edits only that project's layers.
- Only a source layer's owner or an administrator can change what a view of it exposes.
- A ranged read of the basemap file is streamed in pieces instead of being read whole into memory.
- A request is exempt from the rate limit only after its token has been validated.
- Every request body has a size ceiling: 32 MiB, with upload doors keeping their own.
- Uploaded GeoPackages and zipped Shapefiles are read within time and size limits; exports and attachment
  thumbnails have memory ceilings; backups copy large files without holding them in memory.
- Deleting a group removes its shares on every kind of item that can be shared with one.
- `/health` no longer returns the database's own error text.
- The administrative audit log cannot be changed or deleted by the database role that serves requests. (V117)
- New optional setting, off by default: `KEYCLOAK_ADMIN_ALLOW_FROM` answers the sign-in server's own
  administration pages only to the addresses listed.
- With the Keycloak admin restriction on, the sign-in host also refuses encoded-slash and dot-segment paths.
- No long-lived offline tokens; sign-in and admin events are recorded for 30 days; a person cannot change their
  own email.
- The installer writes the realm file readable only by its owner where that can be done safely.
- A page shown inside a frame is the embed view or nothing.
- The map library is MapLibre 5.24.1, the upstream patch release whose sanitizer for the text a map shows is an
  allow-list of tags, attributes and link protocols.
- The database, the sign-in server, the authorization service and the web edge are on current releases
  (PostgreSQL 16.16 with PostGIS 3.7.0, Keycloak 26.8.2, OpenFGA 1.22.1, Caddy 2.11.9).

### Added

- **Streamed basemaps.** Admin → Basemap → **What this portal lists** has three choices: **Streamed**,
  **Downloaded**, or **Streamed and downloaded**. Streamed maps are OpenStreetMap (standard, gray and dark), USGS Topo
  and Imagery. Nothing is stored on your server: each viewer's browser fetches them from the publisher, which sees the
  viewer's internet address and the area viewed. A new installation starts on Streamed, with new maps opening on
  OpenStreetMap, so there is a street map from the first sign-in. Choose **Downloaded** and no viewer's browser is sent
  to the internet for a map background.
- **Talus Field follows the same setting (Talus+).** Online, a crew sees the streamed maps the organization
  offers; from a pack with no signal, Light, Dark and Gray draw as before.
- **Import data is three short steps:** Source, Target, Options.
- **The map says when you are outside the downloaded basemap,** and where an administrator can fix it.
- **A file too large for the map's Add from file says why** and offers Import data, which takes far larger files.
- **A support page.** `docs/support.md` says where to write, what each edition gets, and what is not promised.
- **The U.S. National Geodetic Survey's datum correction files ship with the product** (NAD27 to NAD83, and NAD83
  to NAD83(HARN); public domain), in the database and in the api image alike.

### Changed

- **Layers on a NAD27 or a plain NAD83 coordinate system are corrected the same way in every state** when drawn
  with other data. Their positions can differ from the betas' by up to about 3 ft, and by about 2 m in Hawaii; NAD27
  imagery, which the betas converted with no correction file, by metres more. Stored coordinates are unchanged. Pick
  the coordinate system the data is really on.
- **Layers on a NAD83(HARN) State Plane or UTM zone are drawn with** layers on NAD27, original NAD83, NAD83(2011)
  and GPS coordinates of the same place. In the betas they were drawn about 0.6 to 1.3 m (2 to 4 ft) away, depending
  on the state; layers on HARN latitude and longitude were not affected.
- **Layers on Canada's original NAD83(CSRS), and on the zones built on it, are drawn with the others too.** In the
  betas they were drawn about 1.2 m (4 ft) away.
- **`NOTICES` names the EPSG dataset's owner and its terms of use,** and the three records Talus has marked
  deprecated in the coordinate library's reference database; the api image's own notices say the same.
- **The web edge accepts request headers up to 128 KiB,** as before; Caddy 2.11's own default is 16 KiB.
- **The database migration tool no longer checks for updates over the network.**
- **Dates and times read as dates and times** in the popup, the data table, the record drawer and dashboard lists,
  in the viewer's own time zone. Stored values are unchanged.
- **One typeface everywhere:** form controls, the map's own text, and dashboard charts and gauges.
- **psycopg 3.3.9** (from 3.3.6), which fixes a crash when fetching arrays after a connection closes.
- **Documentation:** the security overview, the FAQ, the runbooks and the user guides were read against the
  product and corrected where they had drifted; they describe streamed basemaps; the restore runbook's new-server
  scenario is rewritten; the Talus Field runbook says what a pack's basemap is.

### Fixed

- **A layer stored in its own coordinate system draws at the widest zooms,** and a box, a shape filter, an address
  search or a Talus Field pack extent reaching far outside that system's area is handled, instead of being converted to
  meaningless coordinates. (V118)
- **Single-item recovery brings back a layer or table with its field values, and a web map.**
- **The restore drill no longer stops on a server whose settings name optional modules.**
- **The restore drill reads stored files from the backup destination in effect**, set in Admin → Backups or in
  `.env`, and checks that it got as many as the server holds. It no longer needs a separate S3 client image, which
  could no longer be downloaded.
- **Restoring into the existing stack drops and recreates each database first, then restores the stored files**
  (the runbook's commands could leave a database half restored, and a file replaced since the backup missing).
- **Each version of a field project's file is backed up;** Admin → Backups & recovery shows each backup's ID, and
  `restore-item.sh --list` shows what a backup holds.
- **An install or upgrade never changes an existing administrator account.**
- **A documented two-address `KEYCLOAK_ADMIN_ALLOW_FROM` no longer stops later installs;** the preflight names a
  `.env` line the shell cannot read.
- **The public on/off switch on a layer is recorded in the audit log.**
- **Talus Field (Talus+): deleting a feature from a pack works when the crew member is signed in,** and a delete
  that cannot be sent no longer blocks the rest of the queue.
- **Talus Field (Talus+): deleting online never discards queued edits;** a renewal whose reply is lost no longer
  wipes the phone.
- **A generated QField project opens on its own layers,** not on one fixed place.
- **A raster opened from the catalog is drawn on the map.**
- **An untouched new map no longer asks "Leave this map?".**
- **"No basemap installed yet" no longer shows over a streamed map.**
- **A double-click on Next in Import data no longer runs the import.**
- **Five messages name the page that exists** (Admin → Sharing & access, Admin → Connections), and the public
  download line names GeoPackage.
- **The report editor's two notes about maps on sheets say what the server does (Talus+).**
- **Reports (Talus+): scheduled documents are kept separately from requested ones.**
- **A successful basemap upload no longer ends on an error screen.**
- **The "No basemap installed yet" notice names Admin → Basemap,** where the page is.

## v0.9.0-beta.20 (2026-11-08)

The map's PDF print is georeferenced, its north arrow follows the map, and the doctor script's one false warning on
Linux is gone. **A new api image. No database migration.**

### ★ Read before upgrading

- **No migration.** The database schema is unchanged. Take the `pg_dump -Fc` the upgrade runbook's first step asks
  for anyway — it is the rule for every upgrade.
- **A new api image.** The upgrade pulls it. A server that pulls from the registry with a sign-in signs in for the
  pull and runs `docker logout ghcr.io` afterwards, as the runbook describes.
- **Talus+ needs the beta.20 bundle.** Its `BASE_IMAGE_REF` names this release's image; an older bundle is refused.
- **Talus+ servers coming from beta.18 or earlier:** if the upgrade's overlay step prints `Permission denied` under
  `web/dist` or `web/dist.prev-*`, run that `rsync` with `sudo`, this once. A server already on beta.19 needs no `sudo`.

### Added

- **The Print tab's PDF is georeferenced.** The one-page map PDF carries ISO 32000 geospatial registration — the form
  GDAL, QGIS, Avenza Maps and Acrobat read — so it opens as a map: Avenza shows your position on it in the field, and
  QGIS places it over the layers it was printed from. Always on; the Print tab says so. A tilted (pitched) view exports
  as seen and is not georeferenced; the Print tab says that too. No new dependency.

### Fixed

- **The PDF's north arrow turns with the map.** A rotated map printed an arrow that always pointed up the page; it
  now points to north.
- **`scripts/talus-doctor.sh` reads the `.env` file mode on Linux.** Every Linux server printed a garbled
  `WARN .env is mode …` line; the check now reports the mode and says ok when it is `600`.

### Changed

- **Documentation:** the README, the FAQ and `docs/guide-maps.md` describe the georeferenced PDF; the FAQ answers
  "can I take a map into the field on my phone?".

## v0.9.0-beta.19 (2026-11-06)

User guides for every part of the portal, a Helper that answers from them, geocoding from a table already in
Talus, working pop-ups for signed-out visitors on public maps, and an import fix for date fields. **A new
api image. No database migration.**

### ★ Read before upgrading

- **No migration.** The database schema is unchanged. Take the `pg_dump -Fc` the upgrade runbook's first step asks
  for anyway — it is the rule for every upgrade.
- **A new api image.** The upgrade pulls it. A server that pulls from the registry with a sign-in signs in for the
  pull and runs `docker logout ghcr.io` afterwards, as the runbook describes.
- **Talus+ needs the beta.19 bundle.** Its `BASE_IMAGE_REF` names this release's image; an older bundle is refused.
- **Talus+ servers coming from beta.18 or earlier:** if the upgrade's overlay step prints `Permission denied` under
  `web/dist`, run that `rsync` with `sudo`, this once. The beta.19 bundle step hands the web app to the install user
  afterwards.
- **Two things behave differently.** The coordinate-system picker's short list is now WGS 84, Web Mercator and NAD83
  on every deployment; search for your own zone by name or EPSG code. `scripts/basemap/extract-basemap-pmtiles.sh` has
  no default area any more: set `BASEMAP_BBOX=west,south,east,north`.

### Added

- **User guides.** Twelve documents in `docs/`, starting at `docs/user-guide.md`, which says which guide answers which
  question: the portal, layers and tables, maps, geocoding, imagery, administration, database pulls, dashboards,
  reports, story maps and the Helper. Each ends with what the feature deliberately does not do and what to do when
  something goes wrong.
- **Two runbooks the product already pointed at:** `docs/sso-runbook.md` (single sign-on and a second factor) and
  `docs/basemap-provisioning-runbook.md` (the street basemap, including on a network with no outbound access).
- **Geocode addresses takes a table or layer already in Talus.** The Input step asks where the addresses are: a file,
  as before, or a table or layer in the catalog that you can see. The result is a new point layer copied at that
  moment; it does not update when the table changes or a database pull refreshes it.
- **The Helper names the documents it cites in a form the product recognises** (Talus+). From the first public
  release a cited document opens at that release's tag; a beta build shows the document's name.
- **A shipped check for the new geocoding source:** `scripts/verify-invariants/inv50-batch-geocode-source-authz.sh` —
  a publisher who cannot view a table cannot geocode from it.

### Fixed

- **A signed-out visitor to a public map or an embedded map gets a working pop-up.** It read "Error loading feature"
  for every point, line and polygon layer. The pop-up lists the layer's active fields under the owner's labels.
- **The public attachment list no longer names the person who uploaded a file** to a signed-out caller. A signed-in
  viewer still sees it.
- **A feature layer copied from an ArcGIS URL keeps its date fields.** A layer with a date field refused every row.
  GeoJSON columns are now typed from a sample of the rows, not the first row alone.
- **Talus+: the web app is owned by the install user after the bundle step**, so the next core upgrade's overlay does
  not need `sudo`.
- **Talus+: the bundle no longer carries an 18 MB file that was never part of the product.**
- **The shipped suite's field-pack check no longer races the pack worker** on a fast server.

### Changed

- **No place, person or product is named in shipped code.** Error messages, placeholders and examples are neutral; the
  two behaviour changes are under *Read before upgrading*.
- **DOMPurify 3.4.17** in the web app, clearing two published advisories.
- **README:** bugs and suggestions go to `support@talusgis.com`; keep a backup of your source data before you move it
  into Talus.
- **`docs/tester-note-databases.md` is gone;** `docs/guide-databases.md` replaces it.
- **The release build's package-index signature check prints one line when it passes.**

## v0.9.0-beta.18 (2026-10-22)

A console report for when the portal cannot answer, the other services' error logs in the Helper's snapshot, a
snapshot that states the present before the history, bounded container logs, and the field app's fixes from a day
of phone testing. **A new api image. No database migration.**

### ★ Read before upgrading

- **No migration.** The database schema is unchanged. Take the `pg_dump -Fc` the upgrade runbook's first step asks
  for anyway — it is the rule for every upgrade, not only the ones with migrations.
- **A new api image.** The upgrade pulls it. A server that pulls from the registry with a sign-in signs in for the
  pull and runs `docker logout ghcr.io` afterwards, as the runbook describes.
- **Talus+ needs the beta.18 bundle.** Its `BASE_IMAGE_REF` names this release's image; an older bundle is refused.
- **Every container is recreated once at this upgrade's `up -d`.** Container logs are now bounded (below), and the
  setting lives on each long-running service, so Docker rebuilds each container the first time. Expect about a
  minute in which the portal does not answer; upgrade when that is acceptable. Later upgrades do not repeat it.
- **Two new pieces appear in the stack:** a one-shot `logs-init` service and a `servicelogs` volume (the error logs
  below). Nothing to configure.
- **`scripts/talus-doctor.sh` ships.** Run it from the install directory when the portal will not load; it prints a
  report with no secrets in it. The runbooks name it.
- **`scripts/apply-realm-settings.sh` is in the tarball from this release on.** The installer has called it on every
  run since beta.16, but the file itself was missing from the shipped tree — fresh installs lost nothing (the first
  boot carries the same settings); an upgraded server now receives a changed sign-in setting as intended.

### Added

- **A console report for when the portal cannot answer.** `scripts/talus-doctor.sh`, read-only, thirteen checks —
  services, host disk, memory and time sync, the edge and the api through it, the certificate's days and issuer,
  the configured name, clock agreement with the database, migration head, last backup, `.env` mode and key names,
  api log counts — every line scrubbed of secret shapes before it prints, so the report can be pasted into a
  ticket or the Helper's question box.
- **The other services' error logs in the Helper's snapshot** (Talus+). The database, the sign-in server and the
  edge write bounded error logs to a shared volume; the Helper's diagnostic snapshot carries the last fifty lines
  of each, errors and warnings only, with addresses, statements and identities masked — never an access log,
  never a statement. Previewed before it leaves the server, like every other section.
- **The snapshot states the present first** (Talus+). A `status_now` section — what is down, which issues are
  open, the newest backup, and that older records are history — leads the snapshot, so the Helper reads today's
  state before last night's.
- **Talus Field:** location starts when a map opens; the camera is back beside *More* on a feature's sheet; a
  search result says which field matched (*· Light type: Cobra head*) and finds coded values by their label; an
  address can be searched by pressing the keyboard's Search key or tapping *Search addresses for …*; when the
  server is down but the signal is up, Home says *Talus is not answering right now* and lists the maps with a pack
  on the phone; *Copy attributes* carries the Notes.
- **The guided setup's closing words** name the two first-hour steps nothing announced before — Admin → Basemap
  for the street basemap and Admin → Connections for the advertised address — and the Talus+ block says the AI
  assists need an activation file uploaded.

### Fixed

- **The certificate probe recognises the appliance's own certificate authority by the certificate's short lifetime**,
  not by its old name, so a server whose CA is named for the deployment no longer reports a certificate
  "expiring in 10 hours" every day.
- **A dead address locator says so.** A search whose every locator failed answers with an error code instead of an
  empty result; the map's search box shows it; type-ahead reports the locator unavailable.
- **Container logs are bounded** — 20 MB in five files per service. They grew without limit on every install.
- **Search in the field app never shows a record's internal identifier as its name**, and never matches on one.

### Verification

- The release's third-party source fetcher verifies the PostgreSQL repository's **signed** package index — the
  signing key committed beside it and pinned by fingerprint; a bad signature stops the build. This release's tag job
  is the check's first live run.
- The Helper's invariant gains a leg for the service-log section; the field app's pure tests number 96.

### Talus+ bundle `talus-plus-v0.9.0-beta.18`

- The field app changes above; the Helper's `service_logs` and `status_now` sections on the client side.
- Talus AI's matching prompt (helper-diagnose-v5) is already deployed.

## v0.9.0-beta.17 (2026-10-21)

Diagnostics an administrator can act on, open-source notices in the product and the release, a before/after
swipe step in story maps, and a field app that keeps its session. **A new api image** — the first since
beta.14 — and **one database migration.**

### ★ Read before upgrading

- **One migration (V114, a table for recent warnings).** Take a `pg_dump -Fc` before upgrading, as the
  upgrade runbook's first step says; the installer applies the migration.
- **A new api image.** The upgrade pulls it. A server that pulls from the registry with a sign-in signs in
  for the pull and runs `docker logout ghcr.io` afterwards, as the runbook describes.
- **Talus+ needs the beta.17 bundle.** Its `BASE_IMAGE_REF` names this release's image; an older bundle is
  refused by the installer's check.
- **Sessions now stay signed in for 4 hours of idle time** (was 30 minutes), so a field crew away from the
  phone is not signed out. The installer applies the release's realm settings on every run, so an upgraded
  server gets this without a separate step.
- **An IP-mode install's overlay is refreshed by the installer** on every run. Nothing to do.
- **The built-in certificate authority is now named for the deployment** — "Talus GIS (<portal address>) -
  <year> ECC Root" — on servers that **create** it from this release on. An upgraded server keeps the CA it
  already has; nobody re-trusts anything.
- **The Talus+ step touches only the services the bundle names** (today the api). Earlier releases restarted
  every service at that step, which on a fresh install briefly interrupted sign-in. Fixed; nothing to do.

### Added

- **Diagnostics an administrator can act on.** Admin → System gains a **certificate** probe (days until the
  portal certificate expires; amber inside two weeks for a public certificate) and a **clock** probe (the
  api against the database and the sign-in server; red past a minute, where sign-ins start failing).
  **Recent warnings survive a restart**: the "what went wrong recently" record is kept in the database as well
  as in memory, so the server that just restarted can still say why. **Failed pulls and imports** — the last
  ten of each — are a section of the Helper's diagnostic snapshot. **Every server error shows an error code**
  (the request id's first eight characters); paste it into the Helper with diagnostics on and the answer is
  about that request. The snapshot is still previewed, section by section, before it leaves the server.
- **Open-source notices, in the product and in the release.** The api image writes its own `NOTICES` at build
  (every component, its licence text, and where the source of each GPL/LGPL/MPL component is published);
  every web build ships `third-party-licenses.txt`; the sign-in screen, the account menu and — for anonymous
  visitors — a quiet **Licenses** link beside *Sign in* open them, and **Source code** points at this
  release's tag. Each GitHub Release carries the image's notices and the verified source archives of its
  copyleft components and Debian packages. An operator who replaces an LGPL component can rebuild with
  `TALUS_THIRD_PARTY_CHECK=report`; the notices then open with MODIFIED BUILD.
- **Story maps: a before/after swipe step and a full-pane image step** (Talus+). A step can compare two layer
  sets with a divider the reader drags; an image step can fill the pane; each step may set the map's
  bearing and pitch. Saved stories load unchanged.
- **Generate a record sheet from the identify popup** (Talus+): the popup's title row carries the sheet
  icon; one click queues the sheet and offers the report.
- **The field app:** an explicit tap on the map's title (or *Back to maps*) shows the map list even when
  there is one map; the session renews on the app's own cues (back online, back in the foreground, a
  token's expiry) and a refused refresh sends the crew to sign in once; a refused sign-in says which
  address to open — and, for the installed app, that the certificate authority must be trusted first.
- **A refused sign-in says which address to open** on the portal too (the navbar's *Sign in* and the sign-in
  card), instead of a button that does nothing.

### Fixed

- **Reports:** the objectid prints plain in the fields table and in a DOCX `{{field:objectid}}` — an
  identifier, not a quantity (Talus+).
- **The installer applies the release's realm settings on every run**, so an upgraded server receives a
  changed template (the 4-hour idle time above is the first such change).

### Verification

- Story-map schema checks: 54 legs (legacy defaults echoed; bearing, pitch and image-mode ranges refused with
  422; a swipe step naming a layer the map lacks refused; round-trip).
- The AI helper's invariant gains a leg for the per-request records; the throwaway licence the verify scripts
  mint now includes the field module, so running them no longer removes Talus Field from a development server.
- The release's third-party source fetcher refuses a Debian file name that is not a plain file name and any
  file the package's `.dsc` does not list.

### Talus+ bundle `talus-plus-v0.9.0-beta.17`

- Carries the api image's `NOTICES` as a signed member and says where the matching release publishes the source;
  refuses a base image without notices.
- The story-map swipe and full-pane steps, the popup sheet icon, the Helper's diagnostic sections above, the
  field app's session and first-touch changes.
- **The Helper answers a pasted error code from that request's own records** once Talus AI carries the
  matching prompt (helper-diagnose-v3).

## v0.9.0-beta.16 (2026-10-06)

A guided first install, and the first round of fixes from beta feedback: unique-value styling on your own
layers works again, saved dashboards, stories and reports are listed in the Catalog, a feature layer can be
imported from its URL, and the word is *license*. Same api image as beta.14 and beta.15; no migration.

### ★ Read before upgrading

- **Same api image as beta.14 and beta.15.** An install from either upgrades in place by re-running the
  installer over the new tree, as the upgrade runbook describes. No database migration.
- **Talus+ needs the beta.16 bundle.** Most of this release's dashboard fixes live in the bundle. Because the
  three releases share an api image, the installer cannot tell their bundles apart: applying an older bundle
  here would bring back the older web app. Use the bundle named for this release.
- **The installer makes a last name optional** in your sign-in realm on its next run (so an account named
  "Dispatch" works). Nothing to do; existing accounts are untouched.

### Added

- **A guided first install.** `scripts/talus-setup.sh` with no arguments, on a machine with nothing installed,
  asks for the administrator's name, email and password and the address people will type, verifies a Talus+
  bundle found beside the release (with your license or activation file), installs unattended and writes
  `talus-summary.txt`. The first administrator is the account **admin**; the email signs in too. A run that
  stops partway — the image pull needs a sign-in, say — is resumed by running the same command again. The
  install runbook and the README quickstart lead with it.
- **Import from an ArcGIS feature layer URL.** Catalog → Import data → *ArcGIS feature layer URL*: paste a
  public feature layer (`…/FeatureServer/0`, `…/MapServer/0`, a `/query?where=` URL) or a GeoJSON document,
  **Check** shows its title, geometry, count and an estimate of the copy's size, **Import** copies it once
  into a new Talus layer. Your browser does the fetching; the Talus server never calls the other server.
  Public services only — Talus holds no ArcGIS token. A **Reference** remains the way to draw a live service.
- **Saved items in the Catalog** (Talus+). Dashboards, Stories and Reports are Catalog facets beside Maps,
  where a saved map is found; `/dashboards`, `/stories` and `/reports` still open the full lists.
- **One-word account names.** A last name is optional in the Talus realm, so a shared counter sign-in named
  "Dispatch" is a complete account and meets no profile page at first sign-in.

### Fixed

- **Unique-value styles drew every feature grey on a hosted layer.** A layer styled by *Types (unique values)*
  showed the right legend and an all-grey map, because its tiles did not carry the styled field. They do now.
  (Reported by a user during the beta.)
- **"A pulled copy is locked for editing"** on the Databases tab now says what it means: while a pull is
  attached its copy in Talus is read-only, and *Detach* turns it into an ordinary table you can edit.
- **License, not licence**, everywhere a person reads it: the Admin page, the installer, the runbooks and
  the FAQ. Commands, flags and file names are unchanged.
- **Installer:** a password the realm would refuse is refused as soon as it is typed; a failed settings write
  stops the run instead of passing silently; when the guided setup is driving, every failure message names
  the guided setup as the way back; `.env` stays private after a guided run.

### Verification

- The Talus Field sync-token check's never-admin leg now asserts the property it names (a Bearer admin
  overriding editing rules is refused), instead of passing on an unrelated refusal.

### Talus+ bundle `talus-plus-v0.9.0-beta.16`

- **Editors keep your work.** The dashboard, story and report editors reloaded the saved copy every five
  minutes when the session token renewed, discarding unsaved widgets, steps and sections. They load once now.
  (Reported by a user during the beta.)
- **Dashboards:** the List widget pages through its rows and shows the count in a fixed footer; List and
  Filter widgets take a label; a Filter widget can start with its choice lists open; the Filter widget no
  longer overflows a narrow frame; the layer picker says why a Reference is not listed.
- **The Helper renders its answer's formatting** — code, bold, italic and lists — instead of showing the marks.

## v0.9.0-beta.15 (2026-10-04)

A shorter top bar with a **New** menu, and the security checks now run on real Talus+ servers. Same api
image as beta.14; no migration.

### ★ Read before upgrading

- **Same api image as beta.14.** An install from beta.14 upgrades in place by re-running the installer
  over the new tree, as the upgrade runbook describes.
- **Talus+ needs the beta.15 bundle.** The bundle carries the web app for Talus+ servers, including the
  new top bar. Because beta.14 and beta.15 share an api image, the installer cannot tell their bundles
  apart: applying the beta.14 bundle here would bring back the beta.14 web app. Use the bundle named for
  this release.

### Changed

- **A New menu, and three fewer tabs.** *New Map* becomes a **New** menu: **Map**; **Database pull** for
  publishers; and on Talus+ servers **Dashboard**, **Story map** and **Report**. (Where Map would be the
  only entry, it stays a plain *New map* link.) *Stories*, *Dashboards* and *Reports* leave the top bar;
  their lists are unchanged at `/stories`, `/dashboards` and `/reports`. The tabs no longer wrap onto
  two lines on a narrow window.
- The Talus+ runbook's verify step describes the New menu.

### Verification

- **The shipped security suite runs the Talus+ checks on real servers.** On a production install the
  Field and AI checks used to skip as a whole, because they looked for markers only a development setup
  has, and the suite still reported OK. They now ask the server itself what is installed and licensed,
  run every check they can, and name each one they cannot run. A new **PARTIAL** line in the summary
  lists checks that passed with some parts skipped. Parts that would change your server or use your AI
  service (replace the licence, paste or remove the AI token, redeem a code, make an AI request) run only
  on a development setup.
- **Three checks now confirm the refusal they test.** Each must see the request refused for the exact
  field it sends, not merely refused.

## v0.9.0-beta.14 (2026-10-03)

Talus+ licences can now arrive as an activation file. New api image; no migration.

### ★ Read before upgrading

- **New api image.** Upgrade in place by re-running the installer over the new tree, as the upgrade
  runbook describes.
- **Talus+ needs the beta.14 bundle.** The installer compares the bundle's api image with the one
  this release pins and refuses a bundle built for another release before anything changes.

### Added

- **Activation files.** A Talus+ subscription that includes the AI assists is delivered as one file:
  your signed licence plus a one-time activation code. Upload it once at Admin → Talus+ → **Licence**.
  The licence is verified and stored exactly as before; the code is used once and never stored. A
  bare licence file keeps working everywhere. The Talus+ runbook (§1, §6) describes it.
- **`talus-setup --licence` accepts an activation file** and places only the licence.

### Fixes

- **`talus-setup --plus` now really refuses a bundle built for a different release.** The check
  added in beta.13 compared image layers, which needs this release's api image on the server; on a
  Talus+ upgrade it is not there, so the check skipped itself and an older bundle was accepted.
  Bundles from beta.14 on name the api image they are built on, the installer compares that with the
  release's pin, and a bundle it cannot confirm is refused. Nothing changes on the server when it
  refuses.
- **Three invariant checks that look for secrets in the api log read the right time window.** On a
  server not set to UTC they had been reading an empty window, so they passed without looking.

## v0.9.0-beta.13 (2026-10-03)

Three install-path corrections from a line-by-line review of what a new administrator does first.
No image change and no migration.

### ★ Read before upgrading

- **Same api image as beta.11 and beta.12.** An install from either upgrades in place by re-running
  the installer over the new tree, as the upgrade runbook describes.
- **The Talus+ bundle for beta.11 is the matching bundle for this release** (it is built on the api
  image this release pins). The installer now checks that for you; see below.

### Fixes

- **The README's quickstart is now the install runbook's command.** The plain `./install.sh` it showed
  brings up the services without the web portal. The quickstart is `./install.sh --edge --tls-internal`
  followed by `scripts/talus-setup.sh`, and an install without the portal now says so plainly and
  prints the command that adds it.
- **`talus-setup --plus` refuses a bundle built for a different release, before anything changes.** It
  compares the bundle's api image with the one your release pins. Previously the runbook asked you to
  compare two version names by eye and nothing enforced it. A release that changes no image keeps the
  previous bundle, and its entry here names it.

## v0.9.0-beta.12 (2026-10-03)

Two fixes for Talus+ installs, both found installing and upgrading the first real bundle on the
project's fixture. Nothing else changes.

### ★ Read before upgrading

- **No database migration and no new image.** The api image is the one beta.11 pinned; this release
  changes the installer script only. An install from beta.11 upgrades in place by re-running the
  installer over the new tree, as the upgrade runbook describes. Rehearsed on the project's fixture
  with Talus+ installed: core first (16 seconds), then the plus bundle, ending licensed with every
  module and every service healthy.
- **The Talus+ bundle for beta.11 is the matching bundle for this release.** Its api image is built on
  the same base, so `talus-setup --plus talus-plus-v0.9.0-beta.11.tar.gz` installs on beta.12 unchanged.

### Fixes

- **`talus-setup --plus … --licence` now places the licence so the api can always read it.** The file
  was copied in with its original owner and permissions, so a licence kept private (mode 600) arrived
  unreadable to the api, which runs as its own non-root user, and Talus+ reported UNLICENSED. The
  licence is now written by the api's own user. Uploading a licence in the portal was never affected.
- **The upgrade runbook's overlay command now protects `compose.plus.fragment.yml`.** On a Talus+
  install the documented `rsync --delete` removed that file, which `.env` names, and the installer then
  stopped with "no such file". The stack kept running and re-applying the plus bundle restored it, but
  the command as written should not fail; it now excludes the file, like `.env` and the override.
- **The installer's closing line shows only the entitlement verdict** (`LICENSED: …` or `UNLICENSED`),
  never a log line.

## v0.9.0-beta.11 (2026-10-02)

The third database: MySQL and MariaDB join SQL Server and PostgreSQL as sources for a read-only,
scheduled copy of a table or view.

### ★ Read before upgrading

- **No database migration.** An install from beta.10 upgrades in place by re-running the installer
  over the new tree, as the upgrade runbook describes. Rehearsed on the project's fixture before this
  tag: a beta.10 install taken to this release in 27 seconds of installer time, the admin credential
  untouched, every service healthy, the api running at the pinned image, and the shipped verification
  suite green afterwards. The api image is rebuilt: it now carries the MySQL driver (pure Python, MIT).

### Your databases

- **MySQL and MariaDB** (Catalog → Databases → Add connection). One dialect serves both: the same
  per-user connections, read-only login, read-only session, never-list, catalog with keys, refresh
  and schedule as the other two sources. Keys come from the table's primary key or any single-column
  unique index; `TINYINT(1)` and `BIT(1)` arrive as booleans; unsigned integers widen honestly; `ENUM`,
  `SET` and `JSON` become text; binary and geometry columns are named as skipped.
- **Two sign-in plugins are refused in every TLS mode**, `mysql_clear_password` and `dialog`: a server
  asking for the password in clear text never gets it.
- **What each TLS mode means**, now stated in the tester note: `verify-full` checks the certificate
  chain and name; `require` encrypts and, with a pasted CA, checks the chain; `require` with nothing
  pasted does not check who answered, and MySQL's default sign-in sends the password through that
  tunnel on the first login, so treat it as a LAN-only setting; `disable` sends everything in clear.
  Pasting the server's own certificate as the CA is the recommended shape for a server that presents
  an auto-generated certificate.
- The remaining slot on the picker is Oracle.

### Fixes

- The administrator's recent-warnings panel no longer carries exception tracebacks.

## v0.9.0-beta.10 (2026-10-02)

The beta-window release: tables from the databases an organization already runs, per-layer
editing permissions, two more import doors, and the server side of Talus Field's offline work.

### ★ Read before upgrading

- **Ten additive migrations (V104 through V113)** run on install or re-install. Nothing is renamed
  or removed; the sign-in realm is unchanged from beta.9.
- **An install from beta.9 upgrades in place:** overlay the new tree with `.env` kept and re-run the
  installer with the flags you installed with, as the upgrade runbook describes. Rehearsed on the
  project's fixture before this tag: a beta.9 install taken to this release in 58 seconds of
  installer time, the ten migrations applied, the admin credential untouched, every service
  healthy, the api running at the pinned image, and the shipped verification suite green afterwards.
- **The api image carries a SQL Server driver** (pure Python, MIT) and a standard-library TLS channel
  for it. No new system packages, no new ports.

### Your databases

- **A read-only, scheduled copy of a table or view from SQL Server or PostgreSQL** (Catalog →
  Databases, publishers only). Connections are per user: a publisher's connection is invisible to
  every other publisher, the password is stored encrypted and never shown or logged again, and an
  administrator's overview lists hosts and owners, never secrets. Talus connects with a read-only
  login, opens a read-only session, and never writes to the source.
- **Points from two coordinate columns or from an address column**, the latter through the batch
  geocoder after the pull. A plain table needs neither.
- **Refresh writes only what changed.** Rows are matched by the source's primary key or unique
  index, or by content for a keyless view; a changed row keeps its Talus id. Nightly at an hour of
  your choosing or every few hours. A failed refresh keeps the last good copy and shows why; while a
  source is attached the copy is locked against editing in Talus, enforced in the database.
- **The pull follows its owner.** If the owner is disabled or set below publisher, the pull turns
  manual with a reason; a transferred layer arrives detached and editable; a removed user's
  connections go with them.
- **Refused by design:** Talus's own services and loopback as a source, by name and by address;
  free-text SQL and WHERE clauses (your DBA's view is the filter); MySQL and Oracle for now, listed
  but unavailable; Windows authentication to SQL Server for now.

### Editing

- **Per-layer edit permissions** (Manage → Settings → Editing): add, edit attributes, edit geometry,
  and delete are separate switches. Every door honours them: the web editor hides what a layer does
  not allow, the ArcGIS FeatureServer façade advertises and enforces them per request, and the
  attachment doors follow the attribute switch.
- **Draft autosave in the map editor:** unsaved changes are offered back on reopen (Restore / Discard).
- **Forms:** sections, per-field rules (visible-if, required-if, read-only), templates, and a saved-form
  preview on the layer's Form tab; the server enforces required-if on the write door.

### Data in

- **KML and KMZ join the import door** as the fifth format. An address-only Google My Maps export is
  named as such and routed to batch geocoding.
- **Batch geocoding at county scale:** work in chunks with honest progress (elapsed, rate), the
  output layer openable while running; house-number prefiltering and locality-aware scoring for the
  internal locator.
- **A bounding box on a native-CRS layer now filters correctly** across the feature door, export,
  statistics, the FeatureServer spatial filters, and the changes feed. Previously a 4326 envelope was
  compared against State Plane feet and matched nothing.

### Talus Field, the server side

The Field app itself ships in the Talus+ bundle; these are the doors it uses, in the core tree:

- **Device tokens** per pack (30 days, re-minted on refresh, revocable by the user or an
  administrator) that may create, update, and attach on the layers the pack names, never more.
- **A changes feed** (`GET /layers/{id}/changes`): rows changed since a watermark, gated like the
  feature door, so a phone refreshes a pack without re-downloading it.
- **The geocode read doors, the coordinate transform door, and the spatial-reference list accept a
  device token** as well as a session, so an offline capture in a State Plane layer converts at sync
  time with no sign-in.
- **A client that identifies itself as the field app** gets a plain 401 on an expired or revoked
  token, with a header naming which, instead of a browser sign-in sheet.

### Fixes

- The invariant suite reports an unavailable leg as a skip, not a failure.
- Minor: the layer Form tab's remove-field control uses the design-system icon.

### Talus+ (bundle)

Built from this version with `build-plus.sh`: Talus Field end to end (offline packs, GNSS metadata,
Bluetooth receivers on Android, the install card), dashboards, scheduled reports, story maps, the
AI assists, and the Field packs section of the portal.

## v0.9.0-beta.9 (2026-09-12)

The last release before the beta window opens: the install hardened, the pilot's scaffolding
gone, the operator documentation in the box, and the door for Talus+ built and keyed.

### ★ Read before upgrading

- **The sign-in realm is renamed, and this release is new-install only.** Sign-in now lives
  at `/realms/talus`; earlier releases used a development-era name. A deployment installed
  from beta.8 or earlier is **not** upgraded in place across this release: the installer
  retargets the sign-in addresses to the new realm and the identity service imports it
  fresh, so accounts from the old realm are not carried over. Install this release clean and
  bring your data in through the import doors. No deployment outside the project predates
  this release, which is why the rename happened now rather than after a customer had to
  migrate.
- **The api now runs as a non-root user.** On a re-run of the installer over an existing
  storage volume, ownership is adopted automatically — one logged step, once. `.env` is
  locked to mode 600 and, where the host allows it safely, owned by the api's user; the
  installer prints what it did and why if it could not.
- **The `--demo` flag is retired.** The artifact carries no demonstration data; a Talus
  install starts empty and fills with your own. `./install.sh --demo` exits with a message.
- **The database gains the tables the Talus+ modules use** (dashboards, scheduled reports,
  story maps, AI settings). On Talus Community they exist, stay empty, and nothing reads
  them; nothing to configure.
- **A production posture guard.** The api refuses to start in production with development
  settings in place, naming the setting. A clean install never trips it.

### The install, and what is no longer in it

- **The pilot's built-in layers are gone.** Every layer is now yours, provisioned on demand;
  the product ships no signs, lights, or county datasets of its own, and the catalog's empty
  state names the next step instead of ending in a blank page.
- **Quieter, harder install:** non-root api container, no development source mount in the
  shipped stack, `.env` locked down, storage ownership adopted, the identity realm kept
  coherent on every re-run, each step named in the install log.
- **Nine operator documents ship in `docs/`:** install, upgrade, Talus+, backups and hardening,
  restore, security overview, connecting QGIS / ArcGIS Pro / QField, the API guide, and the
  FAQ. The README describes the two tiers, Talus Community and Talus+, and air-gapped as a
  deployment mode of either.

### Data in

- **CSV joins the import door** alongside Shapefile, GeoPackage, and GeoJSON: coordinate
  columns are detected by family (a latitude/longitude pair or a projected easting/northing
  pair), identifiers with leading zeros survive as text, non-finite values never become
  coordinates, and a searchable coordinate-system picker replaces the code field. After an
  import you stay on the catalog list.
- **Owner-defined fields reach views.** A view exposes the fields its owner defined as typed
  columns on every door, filters on them, and the view builder offers them; a field a view
  depends on cannot be retired or deleted out from under it.
- **A layer-wide attachment listing** (`GET /layers/{id}/attachments`), authenticated and
  bounded, and a **bounded layer statistics door** for aggregates — both part of the
  documented API.

### Maps

- **Organization map defaults** (Admin → Settings → Basemap): a default extent and display
  units, drawn on a map or typed; new maps open there and the embed scale bar reads the
  units. A default basemap for the organization, separate from anyone's theme preference.
- **Point symbols:** an icon picker over a curated open icon set, point size, and a halo;
  icons appear in the legend, in map exports, and in field projects. Layers symbolize on
  their own fields, and owner-defined coded domains resolve in the Styles panel and the
  record drawer.
- **Unique-value styling caps a rebuilt class list at 200**, and descending sorts on
  owner-defined fields no longer lead with blanks.

### Talus+ becomes receivable

The subscription's modules are delivered as a signed bundle; this release ships the door.

- **`scripts/talus-setup.sh --plus <bundle> --licence <file>`** installs or upgrades Talus+ on
  a running deployment: the bundle's signature is verified against the key that ships in this
  tree before anything changes, the previous web app is kept for rollback, the licence lives
  on the storage volume and rides your backups, and the web edge is recreated so the new app
  is served. `docs/talus-plus-runbook.md` is the full procedure, including upgrading an
  existing Community deployment and going back.
- **The verifying key is real from this release on.** Licences and bundles are signed by
  Talus GIS LLC and verified locally; there is no activation server and no phone-home.
- **A licence status door for administrators** reports what is licensed and accepts a
  verified licence file; a file that is malformed, unsigned, or signed by another key is
  refused and nothing changes.

### Fixes

- Single-item restore no longer assumes a development administrator account exists.
- The identity realm imports from a directory mount, so the import file's name and the realm
  name can never disagree.
- CSV type detection makes one decision per column for both the preview and the load; a
  mixed column no longer refuses thousands of rows it had just previewed.
- Point layers with icons split into circle and icon layers by zoom, not by type, so points
  and their popups stop vanishing at the handover; a saved map holds its canvas until its
  basemap has landed.

## v0.9.0-beta.8 (2026-08-25)

Public sharing you can actually turn on.

### The switch is in the portal now
- **Admin → Settings gains the master switch for public access.** Sharing a map or layer to
  Public Access, embedding a public map in another website, and the Open Data catalog with its
  DCAT-US feed (what a site like data.gov harvests) all hang off one switch — and until now that
  switch was a configuration file on the server. Enabling a headline capability meant shell
  access, a text-file edit, and a container restart. Now an administrator turns it on where the
  rest of the organization's policy lives.
- **It takes effect immediately, in both directions — no restart.** Turning it on carries a
  deliberate confirmation that spells out what it means. Turning it off tells you how many items
  are currently shared publicly and stops serving them at once; each item keeps its sharing
  setting, so turning it back on restores them. (Map tiles a visitor's browser has already
  fetched can linger for up to a minute.)
- **Every flip is recorded** in the administrative activity report, with who and when.
- **Upgrades are safe by construction.** A deployment already serving public content keeps
  serving it across this upgrade; a fresh install stays closed until an administrator decides
  otherwise. Deployments that pin the server-side setting keep working unchanged — the portal
  setting simply takes precedence once used.
- **The share dialog now tells the truth about how to proceed.** When public sharing is off, it
  points at Admin → Settings instead of asking you to edit a server environment variable.

### Also in this release (fixes that just missed beta.7)
- **The share dialog explains an unavailable Public tier instead of hiding it.** The tier's row
  is always visible, greyed with the reason — previously it vanished entirely and left
  administrators hunting for a feature that was on screen the whole time in every other state.
- **Re-running the installer no longer promises a credential it will not print.** A re-run over
  an existing install says the administrator password is unchanged, rather than announcing a
  password reveal and then delivering none.

Database changes: one new column on the organization settings row (the public-sharing switch;
empty means "follow the server's configured default", which is what preserves existing
deployments across the upgrade).

## v0.9.0-beta.7 (2026-08-25)

Your first ten minutes, and the user list you live with afterwards.

### The install hands you a credential you can actually find
- **The administrator password is now the very last thing the installer prints.** It used to
  scroll out of view behind the closing notes — and it is the one string in that output you
  cannot recover.
- **Every installer failure names the exact command to resume with**, including the flags you
  originally used. Fixing a failed image pull no longer leaves you guessing what to type next.

### Change your own password, in the portal
- **Profile → Password.** Previously the only way to change a password was the administrator's
  reset dialog, which issues a temporary password and is written for resetting *someone else* —
  confusing when the person you were resetting was yourself.
- Your current password is required, so a stolen browser session cannot lock you out of your own
  account. Repeated wrong attempts warn you before the identity service's lockout engages.
- **The administrator reset dialog now adapts when you reset your own account**, and points you at
  Profile → Password if that is what you actually wanted.

### Users you can retire, and remove
- **Disable now works on every account.** Accounts created by a data import — the ones that exist
  so imported edits have an author, and that can never sign in — could not be disabled at all, and
  the failure reported "user not found" about a person visibly in the list.
- **You can now delete a departed user.** The user list no longer grows forever. Delete is offered
  once an account is disabled, and is refused while that person still owns maps or layers — it
  tells you what they own so you can transfer it first.
- **Deleting removes the sign-in account permanently.** If that person previously edited data,
  their record is kept so the edit history still reads correctly, and **their name is preserved on
  the work they did**. The portal tells you which of the two happened rather than implying an
  erasure that did not occur.
- **Accounts that cannot sign in are now labelled as such**, and are no longer offered password or
  role actions that could never work on them.

Database changes: one new column recording when an account was removed from the directory.

## v0.9.0-beta.6 (2026-08-24)

The first-contact release: everything here came from watching a first-time install fail, then
fixing what it hit.

### Reaching your portal — the whole chain, fixed
- **Renaming the portal now reconciles sign-in automatically.** The installer updates the
  identity service's client configuration to the current portal address on every run — the
  `Invalid parameter: redirect_uri` dead-end after a hostname change is gone.
- **`talus-setup`'s press-Enter option works on every install**, not just the appliance: the
  portal runs at the machine's network address (sign-in on port 8443) with the built-in
  certificate authority. LAN deployments with no DNS name now have a supported path.
- **An install that ends on the local-only default says so loudly** and names the one command
  that fixes it, instead of printing URLs that only work on the server itself.
- **Certificate choices report their outcome.** Choosing automatic public certificates on a
  host the internet can't reach now tells you issuance failed and how to switch to the
  built-in authority — instead of claiming success while serving nothing.
- **A failed image pull names the image and the way out**, and re-running the installer with
  the same flags resumes where it stopped.
- The sign-in page is titled **"Talus GIS"** (previously an internal realm label).

### First map — no more gray void
- **New maps open on USGS imagery until a local basemap is installed**, so a fresh portal has
  spatial context from the first second — and "use last map view" on the Basemap page has
  something to capture. Once your local basemap is installed, new maps open on the standard
  vector look; a map's own saved basemap always wins; air-gapped builds are unaffected.
- **Installing a basemap now reaches already-open map pages** — no reload required.

### Docs
- **`docs/install-runbook.md` ships with the release**: the full terminal-to-signed-in
  procedure — written, tested against a real first-time install, and rewritten from what
  that install taught us. Includes admin-password recovery and the certificate
  two-address gotcha.

No database changes.

## v0.9.0-beta.5 (2026-08-23)

### Upgrades
- **`docs/upgrade-runbook.md` ships with the release**: the standard back-up → overlay →
  re-run-the-installer procedure, per-version crossing notes (including the supervised
  object-store migration for pre-beta.3 installs), and the rules for hand-applied
  migrations. Written from a rehearsed beta.2 → beta.4 upgrade, not from theory.
- **The installer now removes retired service containers.** Upgrading across a release
  that retired a service (the object-store server, in beta.3) no longer leaves its old
  container running — the installer cleans it up by name, and is a no-op on fresh
  installs. Installs upgrading *onto* beta.3/beta.4 artifacts should still run
  `docker compose up -d --remove-orphans` once, per the runbook.

No other platform changes.

## v0.9.0-beta.4 (2026-08-23)

A documentation release: the artifact now carries what an operator needs *in the box*.

### The README is now the product's front door
- Quickstart is the real customer path — clone this repository (or download the release
  tarball) and run `./install.sh`; requirements are Docker and nothing else. Upgrade
  procedure inlined. Every link in the README resolves inside this repository.

### Operator docs ship with the release
- **`docs/dr-restore-runbook.md`** — the complete disaster-recovery restore procedure:
  decrypting encrypted sets, restoring all three databases + media, host-intact and
  host-loss scenarios, new-host reconfiguration, the automated from-zero restore drill,
  and single-item recovery. Includes *"Where your backups are — record this BEFORE the
  disaster."*
- **`docs/dr-hardening.md`** — taking backups from "works on this host" to "survives the
  host": choosing an off-host S3 target, least-privilege keys, immutability, encryption
  key custody (including generating `age` keys for the panel), the `.env` lifeboat, where
  your data lives on the host, and the trustworthy-off-host checklist.

No code changes; the platform is identical to v0.9.0-beta.3.

## v0.9.0-beta.3 (2026-08-23)

### Simpler storage — the bundled object-store server is gone
- **Media, rasters, and backups are now plain files** on the storage volume — one
  less service to run, one less credential set to hold, and your data is browsable
  and rsyncable with ordinary tools. Serving behavior is unchanged (including range
  requests for basemaps); an S3 client survives solely as the *off-host backup*
  path. Storage keys map 1:1 to file paths, so a later move to S3 is a plain copy.
- **⚠ Upgrade note (beta.1/beta.2 installs):** fresh installs are unaffected, but
  existing installs hold data in the removed object-store's volume and must migrate
  it to the storage volume **before** starting this version. The migration is a
  supervised one-time step — contact the project (see `SECURITY.md` for the
  channel) and we will walk it with you; it is backup-gated and verified by
  object-count comparison. Do not delete the old volume until the migration is
  confirmed.

### Choose where backups go — from the portal
- **Admin → Backups → Destination**: point backups at any S3-compatible store
  (Backblaze B2, AWS S3, Wasabi, MinIO, or a NAS with an S3 endpoint) — no
  configuration-file edit, no restart. A **Test connection** button proves reach,
  credentials, *and* write permission before you save; the secret key is stored
  encrypted and never displayed again. Reverting to the deployment default is one
  click, and backups already written stay where they are.
- **Honest-DR labeling throughout**: same-host backups say plainly they are not
  disaster recovery; endpoints require an explicit `https://` (or `http://` for a
  device on your own network, labeled as unencrypted transport).
- **Restore remains a deliberate, documented procedure** — the restore runbook
  gains *"Where your backups are — record this before the disaster."*

### Fixes
- **Raster backups could be silently empty** when the raster bucket name diverged
  from the backup job's default list — the backup now always follows the actual
  configured names. If you store rasters, take a fresh backup after upgrading.
- A fresh install's storage health probe no longer starts red before the first
  upload.
- Basemap archive replacement is now atomic — a reader sees old bytes or new,
  never neither.

### Verification suite
- Grows from 25 to **26 security invariants**: the backup-destination endpoints are
  deny-by-default proven (anonymous and non-admin refused; the secret never appears
  in any response), and the endpoint fence is asserted live. The restore drill and
  environment-artifact checks are fixed to be honest on filesystem storage.

## v0.9.0-beta.2 (2026-08-22)

### Bulk data import
- **Import wizard with background jobs**: load county-scale datasets (300k+ features)
  through the portal — streamed uploads at flat memory, per-job status, CRS selection,
  and attribute mapping. Import permissions are enforced server-side (publisher role
  required) and covered by the verification suite.

### Setup and hostname configuration
- **`talus-setup`**: one-question hostname configuration for appliance deployments —
  *"What hostname will users reach this portal at?"* A real name gives the portal and
  its sign-in sibling (`auth.<name>`) per-name TLS certificates on one address, with a
  choice of the built-in certificate authority (LAN default) or automatic public
  certificates. The command prints the two DNS records to create, DHCP-reservation
  guidance, and CA-trust steps; pressing Enter keeps (or returns to) IP mode at the
  machine's current address — also the supported path when the appliance's IP changes.
  Safe to re-run anytime. See `docs` for the operator guide.

### Network hardening
- **Internal service ports now bind to localhost by default** (database, API, sign-in
  service). The network sees only the web edge — ports 80/443 (plus 8443 in appliance
  IP mode). Local tools and diagnostics on the host are unaffected; deliberate
  re-exposure is a one-line override (`*_PUBLISH` in `.env`).

### Verification suite
- Grows from 23 to **25 security invariants**: import-job authorization gating and
  edge port exposure (no non-edge service published on a public interface) join the
  suite. A portability fix in the media-access check makes it honest on read-only
  installation trees.

### Supply chain
- **Every compose image is now digest-pinned** (the infrastructure images join the
  api image): identical bytes on every install, immune to tag drift.

## v0.9.0-beta.1 — first beta (2026-08-21)

The initial beta of Talus GIS: a self-hosted, open-source (AGPLv3) GIS platform for
municipal and small-organization use — a coherent portal over PostGIS, Keycloak, and
OpenFGA, installed with one command and operated without specialists.

### Platform
- **One-command install** (`./install.sh`): generated secrets, zero hand-edits, clean or
  `--demo` seeded modes, hardened `--edge` profile (TLS via Caddy, strict CSP enforced).
  The api image is pulled from ghcr, digest-pinned; no local build toolchain required.
- **Backups + disaster recovery**: scheduled encrypted backups to object storage,
  admin-editable cadence/retention, granular item restore, and a rehearsable
  restore drill (`scripts/restore-drill.sh`) that proves recovery on an isolated stack.
- **Verification suite** (`scripts/verify-invariants/`): 23 security invariants any
  operator can run against their own install — deny-by-default proven, not promised.
- **Upgrades**: installer-as-upgrader with pre-flight backup gating.

### Portal
- Catalog with search, filters, favorites, sharing tiers (private / groups / org /
  public), ownership transfer, delete protection, ISO metadata, and layer health.
- Web map authoring: multi-layer maps, bookmarks, saved viewpoints, identify popups
  (vector + raster band values), feature search, map export to PDF/PNG.
- Web editing: full toolbar (draw / vertex edit / delete), ArcMap-style snapping with
  exact coordinate preservation, select tools, per-feature edit history, optimistic
  concurrency.
- Open Data portal: anonymous browsing and downloads (CSV, GeoJSON, GeoPackage,
  Shapefile), DCAT-US catalog feed.

### Data
- Hosted vector layers in PostGIS (points, lines, polygons, nonspatial tables) with
  coded domains, contingent values, constraint rules, calculated geometry, join views,
  and filtered view layers.
- Bulk ingest through product doors: GeoJSON, CSV, Shapefile, GeoPackage, GeoParquet —
  county-scale proven (400k+ features).
- Raster store & serve: GDAL→COG ingest, dynamic tiles, WMTS, WCS values, export/clip.
- Feature attachments (photos/files) across web, desktop, and field clients.
- Geocoding: bundled Nominatim default, own-data locators, token-secured external
  locators, batch CSV geocoding to point layers.

### Interoperability
- ArcGIS-compatible REST doors: browse, query, edit, and append from ArcGIS Pro and
  Field Maps-compatible clients (GlobalID-aware applyEdits, attachments).
- QGIS first-class: direct layer access, attachment chute, generated field projects
  (QField) with crew tokens and QR import.
- OGC doors: WMTS, WCS; standard exports everywhere. Your data is never locked in.

### Security
- SSO via Keycloak (IdP brokering), relationship-based authorization via OpenFGA,
  API tokens with scoped service accounts, personal access tokens for field crews.
- Fail-closed by construction; anonymous access is a deliberate, per-item grant behind
  an org-level switch. Full write audit trail with actor attribution.
- Admin: user lifecycle without console access, bulk CSV import, MFA posture,
  system health page, org settings.

### Known limitations (beta)
- Bulk vector import UX is evolving; county-scale loads currently favor the documented
  scripted path.
- No 3D scenes, utility networks, parcel fabric, or heavy imagery analytics — these are
  deliberate non-goals; Talus targets the operational 80% of municipal GIS.
- Single Talus stack per host.
