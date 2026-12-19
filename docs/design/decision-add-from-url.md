# Design note: adding a layer to a map from a web address

**In Talus since:** v1.0.0 (November 2026), the first public release · **Decided:** 4 July 2026, by the project lead

This is the public version of the decision behind **Add from URL** in a map's **Add layers** panel. Section numbers
match the working document. Sections that hold only working detail are left out, which is why the numbers skip.
Comments in the code name this document without a section number; two of them add the labels "revisited" and "rail
parity", and both are marked in bold in §3.5. For how to use the feature, see "Add layers" in
[`guide-maps.md`](../guide-maps.md).

## §0 The problem, and whether this fits what Talus is for

An organization's maps depend on data it doesn't hold: a county's parcels, a state agency's flood zones, an aerial
photo service. Those are published as web services. Showing one on a Talus map meant importing a copy, and a copy
goes out of date.

The decision: a map can carry a layer that stays on the other server. The map stores the web address, and nothing is
copied into Talus. The code calls such a layer an external layer; the portal marks it as referenced from another
service.

It fits. Showing the services a small organization already relies on, without importing them, is part of being open.
No new drawing engine was added: each kind of address below is drawn by a kind of map source the map already had.

## §2 The four kinds of address

| Kind | What you paste | How it is drawn |
|---|---|---|
| ArcGIS feature layer | An address ending `FeatureServer/<number>` or `MapServer/<number>` | As features, fetched for the area in view (§3.3) |
| GeoJSON | Any address that returns a GeoJSON document | As features, fetched whole once each time the map opens |
| XYZ tiles | A tile address containing `{z}`, `{x}` and `{y}` | As picture tiles |
| ArcGIS image or map service | An address ending `ImageServer` or `MapServer` | As picture tiles, one export request per tile, so a service with no tile cache works |

- **A pasted ArcGIS query address is understood.** If the address is a layer's `/query?where=…` form, Talus keeps the
  layer's address and carries the `where` clause along as a filter that belongs to the layer.
- **The kind is worked out from the shape of the address, then checked.** **Check** asks the service for its name,
  geometry type, extent and feature count before anything is added. A tile address can't be asked anything, so it is
  accepted as pasted.
- **A bad address is refused when it is pasted, with the reason.** The other choice was to add it and show an empty
  layer, which looks like a broken map. An ArcGIS feature service too old to answer in GeoJSON is refused the same way.

## §3 What was decided

Five questions were put to the project lead. He settled the first four as described below, and widened the fifth
twice the same day (§3.5).

### §3.1 Which kinds

All four. The other choice was feature layers and GeoJSON first, pictures later. Each kind uses a map source that
already existed, so the two picture kinds added little work.

### §3.2 Who can add one

Every signed-in user. Adding a layer from an address creates nothing on the server: the layer is on the map in that
person's browser until the map is saved, and saving a map needs the publisher role as it always did. Limiting it to
publishers, as **Add from file** is, was turned down, because adding from a file does create a layer.

### §3.3 Large services

A feature layer is fetched for the area in view only, up to 2,000 features, and fetched again when the map moves.
When more are in view than are shown, the map says so and asks the reader to zoom in.
Fetching the whole service up front was turned down, because a parcel service can hold hundreds of thousands of
rows.

### §3.4 Who fetches the data

The browser of the person viewing the map, directly from the other server. The Talus server never connects to an
address typed here, so this feature adds no outbound connection from the server. Having the server fetch on the
viewer's behalf was turned down. It would have made more services reachable, but the server would then be connecting
to addresses that users choose, and that needs guarding of its own. One later feature is the exception: a layer kept
up to date from a web address is fetched by the server, under the rules in
[`decision-scheduled-url-pull.md`](decision-scheduled-url-pull.md). Three things follow from the choice:

- **The other server has to allow it.** Browsers only let a page read from another site if that site permits it (the
  rule is called CORS). When it doesn't, **Check** says so and names the host.
- **Public services only.** Talus holds no sign-in for anyone else's server and sends none. The viewer's Talus sign-in
  goes only to the Talus server.
- **The other server sees the viewer.** It receives the viewer's internet address, as any website they visit does.
  [`security-overview.md`](../security-overview.md) lists this with the other places a browser is sent.

### §3.5 What you can do with an external layer

The first decision was a short list: rename it, pick a color for features when adding it, set an opacity for
pictures, show and hide it, reorder it, zoom to it, remove it, and click a feature to read its attributes. It is a
read-only reference, so no editing, and at first no table, filter or labels.

**Revisited: the attribute table.** The project lead brought the table back in the same day, because a layer whose
rows can't be seen is a real gap. It is a separate read-only table, kept apart from the editing table that hosted
layers use so that one could not be disturbed. For an ArcGIS feature layer the other server does the paging and
sorting: 50 rows a page, without shapes, so a very large service costs one small request per page. If the service
refuses to sort, the rows are shown unsorted. A GeoJSON document is sorted and paged in the browser. Clicking a row
highlights the feature and zooms to it. Picture kinds have no rows, so their menu has no table item.

**Rail parity: filter, labels, pop-ups and feature search.** Also the same day, he decided that a map's filter, label
and pop-up settings and its feature search should work on external feature layers as they do on hosted ones. No
server change was needed.

- A filter on an ArcGIS feature layer becomes a `where` clause sent to the other server, joined to the one carried
  in from the pasted address. On a GeoJSON document the filter is applied in the browser.
- The filter applies to what is drawn, to the table's rows and count, and to feature search.
- Feature search covers visible external feature layers, with at most five results from each. For an ArcGIS layer
  it asks the other server, across up to eight text fields. A layer whose server fails is left out of the results.

**Zoom to** uses the service's whole extent, which the browser asks the service to report in longitude and latitude.
That works when the service's own coordinate system is a state plane. A layer added from a filtered query address
zooms to its filtered extent.

## §4 What is stored, and what was left out

### §4.1 What the server stores

A saved map's layer list gained a third kind of entry beside hosted layers and rasters. It holds the entry's id, the
kind, the address, the title, visibility and opacity, and for features the geometry type, the color and the carried
`where` clause. No database change was needed, and maps saved before this open as they did.

The server accepts an address only if it starts with `http://` or `https://` and is at most 2,000 characters; the
`where` clause has the same length limit. Both are stored with the map and handed to the viewer's browser, which
sends them to the other server. Talus never runs them against its own database.

Anyone who can open the map draws its external layers. There is no Talus permission to check, because the data isn't
in Talus.

### §4.3 What it doesn't do

- Services that need a sign-in.
- WMS, WFS, and reading a WMTS capabilities document. A tile address covers the common tile case.
- ArcGIS portal item pages. This feature adds one layer at a time; a whole web map is brought in by its own
  import, added later (see [`decision-web-map-import.md`](decision-web-map-import.md)).
- Relaying through the Talus server (§3.4), editing, and pop-ups on the picture kinds.

Three things were added later by their own decisions. A publisher can save a reference to the catalog so that others
can find it. **Import data** can copy a public feature layer into Talus when a copy is what's wanted. And a map can
set the zooms an external layer is drawn at; outside them, a feature layer asks nothing of the other server (see
[`decision-layer-zoom-range.md`](decision-layer-zoom-range.md) §3.1).
