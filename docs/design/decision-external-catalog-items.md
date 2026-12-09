# Design note: references to outside services as catalog items

**In Talus since:** v1.0.0 (November 2026), the first public release · **Decided:** 4 July 2026, by the project lead

This is the public version of the decision behind **References**: catalog items that point at a map service another
organization hosts. Section numbers match the working document, so a comment that says
`decision-external-catalog-items.md §2.2` points at §2.2 below, and one that says "fork §3.4" points at §3.4.
Sections that hold only working detail are left out, which is why the numbers skip. Comments also use two labels:
"V060" is the database change that adds the table in §2.1, and "the no-proxy fence" is the first rule in §0. For how
to use the feature, see "Add a reference" in [`guide-layers.md`](../guide-layers.md) and "Add layers" in
[`guide-maps.md`](../guide-maps.md).

## The problem

A map author could already add a layer from a web address, such as a county's parcels or a state agency's flood
zones. But that layer lived inside the one map it was added to. The next author had to find the same address and
paste it again, and when the outside service moved, every map had to be fixed by hand. Nothing let a GIS lead set
the service up once and share it with the people who should use it.

## §0 Does this fit what Talus is for, and the limits

Yes. Small organizations depend on services that their county, state and federal partners publish. A portal should
let them list those once, under the same sharing rules as their own data. It adds no new kind of service and no new
way of sharing. The limits below were set before the design, and they still hold.

- **The no-proxy fence.** The Talus server never contacts the outside service. It stores the address and relays
  nothing. Each viewer's browser fetches the data straight from the service, which sees that viewer's internet
  address, as any website would. The check made when a reference is created or its address is changed also runs in
  the browser. The server checks only the shape of what it is given: a known kind, an `http` or `https` address, and
  length limits. One later feature is the exception: a layer kept up to date from a web address is fetched by the
  server, under the rules in [`decision-scheduled-url-pull.md`](decision-scheduled-url-pull.md).
- **Read-only.** A reference can be drawn on a map, and a vector one can be filtered, labeled and given pop-ups.
  It can't be edited through Talus.
- **Four kinds,** the same four a map can add by address: an ArcGIS feature service layer, an ArcGIS image or map
  service, a GeoJSON address, and an XYZ tile template.
- **Public services only.** Talus holds no user name, password or token for an outside service.
- **Nothing is copied.** A reference takes no storage for data. To keep a copy in Talus, use **Import data**.

## §2 Design

### §2.1 What is stored

One row per reference, in a table of its own (added by database change V060): an id that starts with `xref_`, the
owner, a title, an optional description, the kind, the address, and for vector kinds the geometry type and a color.
An ArcGIS feature reference may also hold a filter (§3.8). A reference is not stored as a layer, because a layer's
row implies a table of features, a feature count, tiles and editing, and a reference has none of them.

The address and the filter go only to the viewer's browser, which sends them to the outside service. Talus never
runs them against its own database.

### §2.2 How a map finds the service

A layer added to a map from a reference stores two things: the reference's id (`externalItemId`), and the map's own
copy of the connection details as they were when the layer was added.

- **When a signed-in user opens the map,** Talus looks up each reference. If the user may view it, the reference's
  current address, filter and geometry type are used. Fixing the address in one place fixes every map that uses it.
- **If the reference can't be read,** the map draws from its own copy. The server gives the same "not found" answer
  for a reference that was deleted and for one that isn't shared with this user, so the answer doesn't tell
  someone without access that the item exists. A visitor who is not signed in always gets the map's copy.
- **When the map is saved,** its copy is brought up to date with what was looked up when it was opened. Nobody has
  to do anything to keep the copy current.
- **The title and the color belong to the map.** A reference's title and color are the starting values when it is
  added. After that the name, color, filters, labels, pop-ups, order and visible range are the map's own, and are
  never written back to the reference.

A layer added by address without a reference has no id to look up, and works as it did before.

### §2.4 In the portal

- **Catalog:** a **References** list. Publishers get **+ New reference** (paste, check, create). The owner or an
  administrator gets a **Manage** dialog with the details, the sharing and transfer of ownership, and can delete the
  reference from its row. The kind can't be changed afterwards: a different kind of service is a different reference.
- **The badge:** a reference shows the icon for its geometry, or the raster icon for tiles and images, with a small
  chain link in the corner. The same badge is used in the map's **Add layers** panel, and a chain link sits after
  the layer's name in the layer list, so a referenced layer can be told at a glance.
- **Add layers:** a **References** group under **Browse catalog**. Adding from it needs no address.
- **Add from URL:** a publisher can save the address to the catalog while adding it to a map (§3.6).

## §3 The eight choices

The project lead decided all eight on 4 July 2026. Comments in the code call them forks.

### §3.1 A link and a copy

A map could hold only a link to the reference: central fixes reach it, but deleting the reference breaks the map.
Or it could hold only a copy: it never breaks, but a fix has to be made map by map. Talus holds both (§2.2).

### §3.2 Publishers create references

Creating a reference takes the publisher role, the same as every other catalog item. Any signed-in user can still
add a layer by address to a map they are building; that creates nothing in the catalog.

### §3.3 Delete is a plain delete

Refusing to delete a reference while a map still uses it was turned down. It would mean searching every saved map
on each delete, and it protects little, because those maps keep drawing from their own copy.

### §3.4 Shared the same way as a layer

In the authorization service (OpenFGA), a reference is recorded as the same type of object as a layer. A type of its
own was turned down: it would be tidier, but the sharing, favorites and ownership code would have to be repeated
with no difference in what users can do. The two can't be confused, because every reference id starts with `xref_`
and no layer id does.

So a reference has a layer's sharing choices (only its owner, chosen groups, the organization, the public) and the
same rules about who may share to which group and whether public sharing is allowed. The owner is also kept on the
reference's own row (§2.1), and a transfer of ownership changes both.

### §3.5 Metadata comes later

A reference has no metadata record. The design leaves room to attach one by the reference's id. Until then a
reference can't be listed in Open Data, which requires complete metadata.

### §3.6 One check, two results

On a map's **Add from URL** card, a publisher can tick "Also save to the catalog as a shared reference". The address
is checked once, and the result is both a layer on the map and a reference in the catalog. The box is off by
default, because listing a service for other people is a deliberate act and not a side effect of building a map.

### §3.7 A list of its own

The browser asks the server for references in a request of their own, and shows them in the Catalog and in the
**Add layers** panel. Adding them to the list of layers was turned down: a layer's entry carries a feature count, a
drawing mode and whether it can be edited, and none of those mean anything for a reference.

### §3.8 A reference may carry a filter

An ArcGIS feature reference can hold a filter in the service's own `where` syntax, so that one reference can be, for
example, a county's parcels limited to one city. A filter set on a map is added to the reference's filter and never
replaces it: features must match both.
