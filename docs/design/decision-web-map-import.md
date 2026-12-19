# Design note: importing an ArcGIS web map

**In Talus since:** v1.5.0 (December 2026) · **Decided:** 17 and 18 December 2026, by the project lead

This is the public version of the decision behind **Import an ArcGIS web map** in the Catalog. Section numbers match
the working document. Sections that hold only working detail are left out, which is why the numbers skip. For how to
use the feature, see "Import a map from ArcGIS" in [`guide-maps.md`](../guide-maps.md).

## §1 The problem, and whether this fits what Talus is for

An organization moving to Talus has web maps it built elsewhere. The data behind a map can be moved with ordinary
tools. The map itself, its layers in order with their filters, pop-ups, labels and bookmarks, had to be built again by
hand.

The decision: Talus reads one public ArcGIS web map and makes a Talus map from it, with a report of what came across,
what came across changed, and what was left out and why.

It fits because it makes moving cheaper, and it adds nothing to run: no new service, no new address on the server and
no new kind of layer. The rule that keeps it small is that the import translates a map into what Talus already has.
It is not a reason to add a feature because a map would then convert more fully. Where Talus has no place for
something, the report says so.

## §5 The design

### §5.1 What the person does

A publisher gives the map's address or its JSON file. Talus shows the servers the map's layers are on. When the
person continues, Talus asks each layer's server what it is, then shows the report. Nothing is made until the person
chooses **Create the map**, and the map is then saved like any other.

### §5.2 Where it runs

In the person's browser. The Talus server fetches nothing. It receives an ordinary map through the door that saves
every map, and checks it as it checks every map.

The other choice was to send the document to the server and translate it there. The server would then have had to
ask the layers' servers about themselves, which means fetching addresses out of a document a stranger may have
written. The browser already does that kind of reading for **Add from URL**.

### §5.3 What each layer becomes

Each layer becomes a reference: it stays on its own server and is drawn live from there, in one color. These are the
four kinds of reference Talus already had (see [`decision-add-from-url.md`](decision-add-from-url.md) §2).

| In the ArcGIS map | In Talus |
|---|---|
| A feature layer | A reference to that layer, or a copy (§12) |
| A map or image service | A reference drawn as pictures |
| A tiled service, or a web tiled layer, in Web Mercator | A reference drawn as tiles |
| A GeoJSON layer | A reference |
| The basemap | The nearest Talus basemap, by name |
| A group of layers | Its layers, in order, ungrouped |
| Vector tiles, WMS, KML, a CSV by address, features held inside the map, tables, 3D layers | Left out, and named in the report |
| A layer that needs a sign-in | Left out, and named in the report |

### §5.4 What comes across

Layer order and names; which layers are switched on; scale ranges, as zooms; a layer's filter; the pop-up's title
field and its visible fields in order; labels that show one field; the starting view; bookmarks; the map's summary;
and the credit text of the map and its layers, as plain text in the description.

Left out, each with a line in the report: Arcade expressions, custom text, charts and images in pop-ups; labels built
from an expression; colors or sizes that vary smoothly with a number; heat maps and clustering; picture symbols; the
words for coded values; transparent markers and lines, which are drawn solid.
Talus runs no expressions, in maps it builds or in maps it imports.

### §5.5 The report

Three kinds of line, for the map and then for each layer: came across, changed, left out. It is shown before anything
is made and can be saved as a text file. Talus does not keep it, because it describes one moment and the map changes
afterwards.

### §5.6 Addresses in the document

The document and every address in it are treated as written by a stranger.

- Only `http` and `https` addresses are kept. An address that carries a user name or password is refused.
- An address on the person's own computer, or on this Talus server, is refused.
- An address on a private network is allowed and marked. Only a browser on that network can reach it.
- A sign-in token in an address is removed, and the import never keeps one.
- The servers are listed before any is contacted, and a layer's server may not pass the request on to another one.
- The browser's requests to those servers carry no Talus sign-in.

## §12 Copying a layer into Talus

A reference keeps the map dependent on the other server. So each feature layer can be copied instead: the browser
reads every feature from the layer's own server and hands them to the import door every publisher already has, as a
new layer.

- **The map uses a copy only if it is whole.** The server is asked first how many features there are. A read that comes
  up short stops the copy, and the layer stays a reference. The layer also stays a reference if Talus refuses any of the
  features. The ones it accepted are then kept in the Catalog as a layer of their own, and the report says how many were
  refused and why.
- **The copy keeps a style Talus has.** One symbol becomes one color. Unique values on one field become color by
  category. Class breaks on one field become color by number range.
- **Never half a style.** A drawing Talus cannot hold whole, such as one made from two fields, an expression or a
  smooth ramp, gives the copy no style of its own, and the report says which.
- **A number on an edge stays where ArcGIS put it.** ArcGIS puts a number that is exactly on an edge in the range
  below; Talus puts it in the range above. So each Talus range starts just above the ArcGIS edge.
- **The report says what a copy loses:** the time of day on dates, the fields' display names, heights and measures,
  attachments, and any field Talus could not hold.

Reference layers were not given styles of their own. That would have made a map that still depends on another server
look finished.

## What it doesn't do

- Maps that need a sign-in. The file of such a map can be imported, but its layers that need a sign-in are left out.
- A whole organization at once. One map at a time.
- Keeping the two maps in step. The ArcGIS map is read once and is not stored.
- Dashboards, story maps, apps and desktop project files.
