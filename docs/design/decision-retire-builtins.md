# Design note: retiring the pilot's built-in layers

**In Talus since:** v0.9.0-beta.9 (September 2026) · **Decided:** 28 August 2026, by the project lead

This is the public version of the decision to remove the three layers that were written into Talus when it was a
pilot. Section numbers match the working document, so a comment that says `decision-retire-builtins.md §2.3` points
at §2.3 below. Most comments cite it by a label instead of a number: "phase 1" and "phase 2" are in §3, and
"fork B" is in §4. Sections and forks that hold only working detail are left out, which is why the numbers and the
letters skip. This note is about code that was removed, so there is no feature to use. For the hosted layers that
took its place, see [`guide-layers.md`](../guide-layers.md).

## §1 Why remove them

Talus began as a pilot with three layers written into the code: `signs`, `street_lights` and `county_boundary`.
Each had its own database table and its own tile route. The two point layers also had their own routes for editing,
their own forms in the portal, and their own code-list tables.

Later Talus gained hosted layers: layers a publisher creates when needed, with fields, picklists, attachments and
styles all set in the portal. From then on the built-ins repeated what hosted layers already did. There were two
ways to save a feature, two picklist systems, two sets of tile routes and two sets of forms. Things made for hosted
layers, such as adding a field, did not reach the built-ins.

The decision was to have one kind of layer and remove the built-in half. It adds no feature, and it leaves fewer
special rules for the person who runs a server or reads the code.

## §2 What the built-ins were

### §2.2 All three, not two

The first proposal covered `signs` and `street_lights` only. The project lead decided that `county_boundary` would go
in the same change. If one built-in stayed, the idea of a built-in layer stayed with it, and none of the checks
written around that idea could be made simpler.

### §2.3 What was removed, and what was kept

Removed:

- **On the server:** the routes that created, read, changed and deleted signs and street lights, the route that
  served their code lists, the photo routes that worked only for signs, and the three tile routes with fixed layer
  names.
- **In the portal:** the three layer definitions written into the map, the two edit forms, and the client code for
  them. The map now builds every layer from the list of layers the person can view.
- **In the database:** the three tables, their seven code-list tables, their three change-history tables and their
  three tile functions.

Kept: **the search path for views.** Search has two paths. One is for hosted layers, whose owner-defined fields are
stored together and indexed for search. The other is for a layer whose attributes are ordinary table columns. That
second path looked like built-in code, because the built-ins were its best-known user. But a view is stored the same
way, so views use it too. The path stays and is now the view path. Only the lookup of the built-ins' code tables
inside it was removed. A view's search text is put together for each request, so it is not indexed the way a hosted
layer's is.

The same reasoning applies to styles. A view's owner styles it in the Styles panel just as a hosted layer's owner
does, so the style routes accept views as well as hosted layers.

## §3 The two phases

**Phase 1** rebuilt the three datasets as ordinary hosted layers, using the same routes a publisher uses: create the
layer, design its fields, define its code lists as picklist domains, turn on attachments, set the style and the
display field, and import the data. Comments and tests call these rebuilt layers "twins". Where a built-in did
something a hosted layer did not, hosted layers gained it. One example: a layer can be styled by a field its owner
defined, which is what lets a rebuilt signs layer be coloured by condition. While phase 1 ran, the built-ins were
still in place and nothing was taken away. The twins are development data: a release carries no sample data (fork C).

**Phase 2** removed the built-ins (§2.3) and dropped their tables in one database migration (fork B, §4). Since
then every layer in the catalog is a hosted layer or a view, and a layer id has one of two shapes, both made by the
server: `tal_` and eight hex digits for a hosted layer, `vw_` and twelve for a view. The routes that read a layer
by its id check the shape first, then check that the layer is registered in the catalog, and answer "not found" for
anything else. Code in other features that handled the built-ins' table layout or code tables, such as picklist
labels in a record's detail and the list of fields offered for styling, now handles hosted layers and views only.

## §4 The choices

The working document calls each choice a fork and letters them A to G. Forks E and F were about scheduling and test
accounts and are left out.

### Fork A: one change or two

Two phases were chosen. A single change would have touched the server, the portal, the database and the scripts at
once, and would have been hard to review. Phase 1 only adds, so it can be checked by itself. Phase 2 only removes,
after a search of the code shows that nothing still uses what is being removed. Each phase had its own review.

### Fork B: an installation that still holds data in the built-ins

The migration drops the three tables, so it must never run over real data. Two checks guard it:

- **The installer checks first.** Before any migration runs, it counts the rows in the three tables. If there are
  any, the upgrade stops with a message that says what to do, and nothing has changed.
- **The migration checks again.** It refuses to run while any of the three tables holds a row, however the upgrade
  was started. It also refuses if one of the old catalog entries is marked delete-protected, so that protection is
  only ever lifted in the portal, by a person.

The way forward is done by hand, on the version already installed: export each built-in's features, import them
into hosted layers with **Import data**, empty the three old tables, and run the upgrade again. Rows in the old
change-history tables do not stop the upgrade. That history goes with the tables; the export keeps the data.

Turned down: having the migration convert the old rows into hosted layers by itself. That would have meant writing
more special code for the very layers being removed.

This matters only to an installation that used the pilot layers before v0.9.0-beta.9. A new installation is not
affected: its tables are created empty and removed empty during the first install.

### Fork C: what became of the sample data

Two options: rebuild the pilot data as hosted layers, or drop it. Rebuilding was chosen, because it shows that the
product's own routes can hold a real dataset, and because the tests needed data to run against in any case. A later
decision took sample data out of the release, so the rebuilt layers are now used in development only.

### Fork D: the cover photo

A sign could have one photo marked as its cover photo. Hosted layers have nothing like it, and nothing else in Talus
does. Building a general cover-photo feature was turned down: it would be a new feature added only to keep an old
behaviour. Photos on a hosted layer are attachments, and a feature's attachments are shown with the feature.

### Fork G: the API routes

The routes for signs and street lights were part of the documented API. They were removed outright, with no period
of deprecation. Talus was before version 1.0, and an earlier change had already taken the built-ins out of the
catalog of any installation that had never used them, so a deprecation period would have kept routes alive with no
layer behind them. The same work is done through the general feature routes in [`api-guide.md`](../api-guide.md).
The changelog for v0.9.0-beta.9 records that the built-in layers are gone.

## §5 Security

Fewer ways of reaching data, and no new one. Phase 2 removed the built-ins' own routes for features, code lists,
photos and tiles. The rebuilt layers add no route: they use the existing routes for layers, features, tiles and
attachments, with the access checks and the tests those routes already had. Nothing new stores a credential or
connects to another system.

Dropping tables can't be undone, which is why fork B has two checks. The standing rule to take a backup before any
upgrade applies as well; see [`upgrade-runbook.md`](../upgrade-runbook.md).

### §5.1 Checks must not disappear with the code

Many tests used the built-ins as their test data. Deleting those tests along with the code would have quietly removed
checks on behaviour that still exists. So each such check was moved to run against a hosted layer before the old test
was deleted, and the change that deleted a test said where its checks had gone. One example: the checks that a save
made from an out-of-date copy of a row is refused now run against a hosted layer. Tests that were only about the
built-ins themselves were deleted.
