# Web maps

This guide covers building and using web maps in the Talus portal: creating a map, adding and arranging
layers, styling, labels, pop-ups and filters, finding, selecting and editing features, and exporting,
saving, sharing and embedding a map. Creating layers and importing data are in `guide-layers.md`.

## Who can do what

| Task | Who |
|---|---|
| Open a new map, add layers, try labels, filters and pop-ups | Any signed-in user (kept only if the map is saved) |
| Save a new map | Publishers and administrators |
| Import an ArcGIS web map | Publishers and administrators |
| Change and re-save a saved map, its bookmarks and layer names | The map's owner or an administrator |
| Change a layer's style | People who can manage that layer |
| Add, move, reshape or delete features | Editors, publishers and administrators with edit permission on the layer |
| Open a shared map, read pop-ups, use bookmarks, export | Anyone the map is shared with |

## Create a map

1. In the top bar, choose **New map**. If your portal shows a **New** menu instead, open it and choose
   **Map**.
2. The map opens as "Untitled map" with an **Unsaved** chip, on your organization's default basemap and
   starting view.

A visitor who is not signed in sees the **New map** link, but it leads to sign-in: only signed-in users
can build a map.

## Import a map from ArcGIS

A publisher can bring a public ArcGIS web map into Talus. Talus reads the map in your browser, makes a
Talus map with the same layers in the same order, and gives you a report of what came across and what
did not.

1. In **Catalog**, choose **Import**, then **An ArcGIS web map** and **Next**.
2. Paste the map's address (its item page or its Map Viewer link) and choose **Read the map**. Or choose
   the map's JSON file, if you have saved one.
3. Talus lists the servers the map's layers are on. Check the list, then choose **Continue: ask these
   servers**. No server is asked anything before this.
4. Read the report. For each layer it says what the layer becomes, what came across, what changed and
   what was left out, with the reason.
5. To copy a layer into Talus, tick **Copy into Talus instead** under it. Talus shows how many features
   the copy would hold.
6. Change the **Name** if you want, then choose **Create the map**, or **Copy … and create the map** when
   layers are ticked. Then choose **Open the map**.

**What a layer becomes.** Each layer starts as a reference: it stays on its own server and is drawn live
from there, in one color, like a layer added from a **Web address** in **Add layers**. Feature layers, map and image
services, tiled services and GeoJSON layers come across this way. A layer you copy becomes a new Talus
layer that you own. The copy keeps a single-symbol, unique-value or number-range style, and the pop-up
and labels the map gave it. Its fields go by their own names, not by the display names ArcGIS gives them, and
it does not keep heights, measures, attachments or features with no shape.

**What comes across:** layer order and names, which layers are switched on, scale ranges (as zooms), a
layer's filter, the pop-up's title field and field list, labels that show one field, the starting view,
bookmarks, the map's summary, and the credits of the map and its layers. The basemap becomes the nearest Talus basemap.

**What does not:** Arcade expressions, charts and custom text in pop-ups; layer groups (their layers
come across ungrouped); tables; vector tile, WMS and KML layers; map notes; smooth color ramps, symbols
sized by a number, heat maps, clustering and picture symbols; the words for a field's codes (Talus shows
each code as it is stored); a layer's transparency; transparent markers and lines (they are drawn solid). A layer that needs an
ArcGIS sign-in is left out. The report names each one.

Good to know:

- The map must be shared with everyone in ArcGIS. For one that is not, save its JSON and import the
  file; its layers that need a sign-in are still left out.
- Talus does not keep the report. Save it with **Save the report (text)**.
- If Talus does not answer when the map is created, look for the map in the **Catalog** before you try again: it may
  have been made.
- A copy is put together in your browser. The map uses a copy only if it is whole. If Talus refuses some
  of its features, the map keeps the ArcGIS layer, and the report says how many were refused and why. The
  features that were accepted stay in the **Catalog** as a layer of your own, which you can keep or delete.
- Import a very large layer from a file instead: in the Catalog, **Import**, then **A file** (see `guide-layers.md`).
- A copied date keeps its day, read in UTC, so an evening time can show the next day. The time of day is
  not kept. Attachments are not copied.
- Your browser does the reading. The Talus server fetches nothing, and Talus never stores an ArcGIS
  sign-in token.

## Add layers

1. Choose **Add layers** in the header bar.
2. Under **Catalog**, search with **Search layers…** or use **All**, **Owned by me**, **Shared with
   me** or **Favorites**. You see only layers you may view.
3. Choose **Add** on an item; it changes to **Added**. Rasters, references and standalone tables
   are listed in their own groups (**Rasters**, **References**, **Tables**).
4. Choose **Done**.

**Web address** takes an ArcGIS feature or image service, a GeoJSON URL, or an XYZ tile template:
paste it, choose **Check**, then **Add to map**. The data stays on the remote server. **File**
(publishers) creates a new layer; see `guide-layers.md`. **Sketch**, then **Start sketching**, opens the sketch toolbar.

A map holds up to 200 layers and 20 tables. Tables draw nothing: they are listed under **Tables** in the
Layers panel, and choosing one opens its rows.

## Arrange layers in the Layers panel

The **Layers** panel is on the left; the top of the list draws on top.

- The checkbox shows or hides a layer. **Move up**, **Move down** and **Remove from map** (×) change
  order and remove it.
- Right-click a row, or choose its **Layer options** (⋯) button, for **Attribute Table**, **Zoom to**,
  **Zoom to selected**, **Clear selection**, **Visible range** and **Rename**. **Visible range** and **Rename**
  appear on maps you can change. **Rename** changes the name on this map only; **Reset to original name** undoes it.
- A raster row has an opacity slider and a colormap list for single-band rasters. Its **Layer options** hold
  **Zoom to** and **Visible range**.
- A greyed name with a line such as **Shown from zoom 14** means the map is outside the layer's visible range: the
  layer is still on, and draws again at the zooms the line names. Click the line to zoom there.
- The pin keeps the panel open; unpinned, it folds to a **Layers** tab.

A funnel on a row means the layer is filtered; a link mark means it is referenced from elsewhere.

## Use the layer inspector

Click a layer's name in the Layers panel. The inspector opens on the right with **Style**, **Labels**,
**Filter**, **Popup**, **Visibility** and **Form** tabs; a dot marks a tab whose setting is in use. Click the name again,
or the inspector's ×, to clear the selection. With nothing selected the inspector folds to an
**Inspector** tab; its pin holds it open for the session.

The inspector appears only on maps you can change (a new map, or a saved map you own or administer).
Viewers still see the map's labels, filters and pop-ups. **Style** and **Form** need manage rights on
the layer; **Form** applies to hosted layers only.

## Style a layer

1. Select the layer and open **Style** (or click its color swatch in the Layers panel).
2. Choose how the layer gets its color:
   - **Single symbol**: one **Color** for everything.
   - **Types (unique values)**: pick an **Attribute** and set a color per value. Use this for things that
     come in kinds, such as zoning or material.
   - **Number ranges**: pick a number field, and the layer is colored by range. Use this for amounts, such
     as year built or pavement condition. See the next section.

   **Color ramp** and **Flip** recolor the whole list. The last color in the list is for records with no
   value. It reads **«Other or no value»** when records with a value can also land there.
3. Set the geometry options:
   - Points: **Symbol** (a plain circle or a bundled icon, searchable by name or category), **Size** in
     pixels or **Scale with zoom**, and for icons **Icons from zoom** (further out, the layer draws as
     circles; default 14).
   - Lines: **Line width** and **Line style** (**Solid**, **Dashed**, **Dotted**).
   - Polygons: **Fill opacity**, **Outline color**, **Outline width**.
4. Choose **Save to layer**. **Reset to default** returns the layer to a single symbol.

Style is saved on the layer immediately, not on the map, so every map showing the layer changes. Unique
values are capped at 200, with a warning above 50.

### Color a layer by number range

1. In **Style**, choose **Number ranges** and an **Attribute**. Only number fields are listed.
2. Under **Divide by**, choose how the ranges are made:
   - **Equal-sized groups** puts about the same number of records in each range. Start here: it works when
     a few records are far larger than the rest, as with property values.
   - **Equal steps** makes every range the same width.
   - **Typed edges** uses the numbers you type. Changing any range's starting number switches to this.
3. Set **Ranges**, from 2 to 10. You get fewer when many records share the same number.
4. If a low number stands for "unknown", such as a year of 0, type the first real number in
   **Lowest range starts at**. Records below it use the last color instead of the lowest range's.
5. Type a label beside a range to replace its numbers in the legend, for example **Poor**.

A number exactly on an edge belongs to the range above it. The ranges are set when you save. They do not
move when the data changes; choose **Divide by** again to work them out afresh.

A layer added to ArcGIS Pro or QGIS through its FeatureServer link opens with its Talus colors and legend labels. See
`connect-desktop.md` for what carries over.

## Label a layer

1. Select the layer and open **Labels**.
2. Pick a field in **Label by**, then **Size** (8 to 32), **Text color**, **Halo color**, **Bold**, and
   optionally **From zoom** to hide labels when zoomed further out.
3. Choose **Apply**. **Remove labels** turns them off.

Labels, filters and pop-up settings belong to the map: save the map to keep them.

## Configure pop-ups

1. Select the layer and open **Popup**.
2. Keep **Show pop-ups for this layer** checked, or uncheck it so the layer ignores clicks.
3. Pick a **Title** field, or keep the layer name.
4. Under **Fields shown, top to bottom**, check fields (**All** / **None** set every box) and reorder
   them with the arrows. Up to 30 can be shown.
5. Choose **Apply**. **Reset to defaults** clears your settings.

Click the map to open a pop-up. Where features overlap, the pop-up pages through them (**1 of N**) and
highlights each one. A raster shows its band values. If a feature has attachments, the first four show as
thumbnails or file chips; "+N more — view in details" and the **Details** icon open the full record. A date or time in a pop-up or in the attribute table is shown in your browser's date format, a time with a time zone in your own time zone; hover over it to see the stored value (`guide-layers.md`).

## Filter a layer

1. Select the layer and open **Filter**.
2. Choose **Add condition**, then a field, an operator (for example **is**, **is not**, **contains**,
   **is any of**, **is between**, **is at least**) and a value. Features show only where every condition
   is true.
3. Choose **Apply**. **Clear all** removes the filter.

Up to 10 conditions; **is between** counts as two. The attribute table's filter is the same filter.

The filter also applies in Talus Field (Talus+): on the map, in Search and in the Inbox. A filter decides what shows,
not who may see it: anyone who can see the layer can clear it in the portal, and a Talus Field pack holds every feature
in its area.

## Set up an inbox for Talus Field

An inbox is a list in Talus Field (Talus+) of the records a crew should work through, such as the tasks assigned to the
person holding the phone. It belongs to the layer, so it shows on every Field-ready map that holds the layer.

1. Select the layer and open **Form**. You need manage rights on the layer.
2. Under **Inboxes**, choose **Add inbox**, name it, and choose **Edit**.
3. Add conditions: a field, an operator (**is**, **is any of**, **is filled in**, **is empty**, or **is the signed-in
   person** for a text or picklist field that holds usernames) and a value. A record is listed when every condition
   holds.
4. Optionally choose **Order by**, for example a due date, earliest first, and a **Second line** to show under each
   record's name.
5. Choose **Save to layer**.

Up to 5 inboxes per layer and 5 conditions per inbox. Conditions use text, picklist and yes/no fields. An inbox is not a
permission: anyone who can see the layer can see every record on it.

## Show related records in Talus Field

When a layer on a Field-ready map has a relate to a table (`guide-layers.md`, **Relate a layer to a table**), Talus Field
(Talus+) shows the related records on each feature's sheet: a hydrant's inspections under the hydrant, for example.
Nothing is set up on the map itself:

- Share the table with the crew, as you share the layer. Someone who cannot see the table gets no section for it, and
  is not told the relate exists. Someone who can see the table but not the layer gets nothing of the table from a pack.
- For the crew to add records, turn on editing for the table and leave **Add features** on (**Manage** →
  **Settings**). Editing and deleting a record follow the table's own settings, not the layer's.
- A pack carries only the table's records that belong to a feature in the pack, not the whole table. A relate added
  after a pack was built reaches the phone when the pack is rebuilt.

## Set the zooms a layer is drawn at

A layer can be drawn only between two zooms: parcels from street level in, for example, or city limits only when
zoomed out. Leaving a busy layer off the zoomed-out view also keeps the map quick.

1. Select the layer and open **Visibility**, or choose **Visible range** in its **Layer options** (⋯).
2. Under **On this map**, keep **Use the layer's range**, or choose **Set a range for this map**.
3. Drag the two ends of the slider, or pick each end from its list: named steps from **Region** to **Buildings**,
   **Current map view**, or a zoom you type. Each step shows its approximate scale at the map's centre. **No limit**
   leaves that end open.
4. Choose **Apply**, and save the map to keep the range.

The layer's owner or an administrator also sees **The layer's default**: the range every map uses unless it sets its
own. **Save to layer** saves it on the layer straight away. A map's own range replaces the default as a whole, and may
start further out than the default does; the panel warns that drawing the layer further out can be slow. A layer
referenced from another service, and a raster, take only a map's own range.

Outside its range a layer draws nothing and its labels are hidden. **Zoom to** lands where it is drawn, **Select
features on the map** says when you need to zoom in or out to select from it, and an exported or printed map leaves
it off the legend.

The range changes what is drawn, not who can see the data: the attribute table, exports and the data itself are the
same at any zoom. Don't rely on it to keep a layer from anyone.

## Save bookmarks

1. Choose **Bookmarks** in the right-hand rail.
2. Type a name in **Name this view…** and choose **Add bookmark**.
3. Click a bookmark to fly to it. The pencil renames it or updates it to the current view; arrows
   reorder; the trash can deletes.

A bookmark keeps the view only, not which layers are on. Save the map to keep bookmarks (up to 50).

## Switch the basemap

Choose **Basemap** in the right-hand rail and pick from what your portal lists: **Light**, **Dark** and
**Gray** under **Downloaded**, and **OpenStreetMap**, **OpenStreetMap Gray**, **OpenStreetMap Dark**, **USGS
Topo** and **Imagery** under **Streamed**. A portal may list only one kind; an air-gapped installation lists
Downloaded. The choice saves with the map. The
organization's basemap and default extent are set up by an administrator; see `guide-imagery.md`.

## Find places and features

- **Address search**: choose the pin button at the lower left, type in **Find address or place**, and
  pick a suggestion or press Enter. **Search in** appears when several locators exist
  (`guide-geocoding.md`).
- **Feature search**: choose **Find features in your layers** (magnifier) and type two or more
  characters. It searches the attributes of visible layers; `*` and `?` are wildcards, and typos return
  **similar** matches. A result zooms to the feature and opens its pop-up.
- **What's here?**: right-click the map and choose **What's here?** for longitude and latitude (WGS 84),
  the nearest address if found, and the point in another system via **Show in another CRS**.
- **My location** zooms to your device's position if the browser allows it.

## Select features and use the attribute table

1. Click a layer's name in the Layers panel.
2. Choose **Select features on the map**. Drag a box or click a feature. Shift adds, Ctrl (⌘ on a Mac)
   removes, and a plain click on empty map clears. Esc stops.
3. Use **Zoom to selected** in the layer's options, or **Clear selection · N** on the map.

**Attribute Table** docks the layer's rows under the map. **Map extent** limits rows to the current view,
and selecting rows selects the same features on the map. Tables of layers from another server are
read-only.

## Edit features in the map

Choose **Edit mode** (pencil) in the right-hand rail; it appears only if you can edit a layer on the
map. The header shows **Editing on** and an editing toolbar opens at the top.

- **Pick the layer** in the toolbar's layer list (**Edit** column). The same list has **Enable
  snapping** and a **Snap** box per layer; snapping starts on. "zoom in to snap" means the layer is too
  dense to snap to at this zoom.
- **Add**: choose **+** and follow the hint (click to place a point; click vertices and double-click to
  finish a line or polygon). Polygons also offer **Rectangle**, **Circle** and **Freehand** under **More
  shapes**. Fill in the form, attach files with **Add** under **Attachments** if offered, and choose
  **Save**. Esc cancels.
- **Attributes**: click a feature and choose **Attributes** in its pop-up.
- **Move** (points): choose **Move**, drag, then **Save location**.
- **Reshape** (lines, polygons): choose **Edit shape**, then drag a vertex, drag a midpoint to add one,
  or right-click a vertex to remove it. Changes save automatically; choose **Done**.
- **Delete**: **Delete** in the pop-up, or select features and use the toolbar's trash button. Deleting
  removes attachments too and cannot be undone.

A layer's owner can turn off adding, shape editing, attribute editing or deleting; those buttons then
do not appear.

If someone else saved the feature first, Talus does not overwrite it. You see "This … changed while you
had it open" and choose **Discard mine & reload** or **Overwrite with mine** (for a delete, **Cancel** or
**Delete anyway**). A bulk delete skips features changed elsewhere and reports the count.

## Draw sketch notes

Choose **Sketch** in the header bar, pick **Point**, **Line** or **Polygon**, a color and an optional
label, then draw. Notes show as one **Sketch** row in the Layers panel and save with the map (up to
200). Click a note to recolor, relabel, **Move**, **Reshape** or **Delete** it.

## Export the map

Choose **Export** in the header bar.

- **Screenshot**: name the file and choose **Download PNG**: the current view, a legend of visible
  layers, and the map attribution. Tool panels are left out.
- **Print**: set **Title**, **Landscape** or **Portrait**, and **Resolution** (**Screen**, **150 dpi**,
  **300 dpi**, **600 dpi**), then **Download PDF**: one US Letter page with title, date, map, legend, a
  scale bar in feet or miles, a north arrow, and attribution. The PDF is **georeferenced**: open it in
  Avenza Maps, QGIS or Acrobat and it is a map, not a picture — your location shows on it in the
  field. A **tilted** view exports as seen but is not georeferenced; the Print tab says so. Reset the
  tilt first if you need the georeferencing.

## Save and share a map

1. Choose **Save map**. The first time, enter a **Title** and optional **Description**, then **Save**.
   Later saves update the map in place.
   Beside **Save map**, publishers also see **Field-ready**. It marks the map for Talus Field, the field app in Talus+ (`talus-field-runbook.md`), and is saved with the map. Without Talus Field it does nothing.
2. A save keeps the layers, their order and visibility, labels, filters, pop-ups, layer renames, tables,
   bookmarks, sketch notes, the basemap, and the view on screen.
3. To share, open the Catalog and choose **Manage map** on the map's row. On **Sharing**, pick **Owner
   Only**, **Organization Only** or **Public Access** (when offered) and any **Groups**, then **Save**.
   **Copy** copies the map's link.

Leaving with unsaved changes asks "Leave this map?". Changes kept on your device from an earlier visit
are offered back to you, and to nobody else, with **Restore** or **Discard**.

Sharing a map does not share its layers. A viewer who cannot see a layer gets the rest of the map and a
notice such as "1 layer in this map is unavailable to you and was skipped." Making a map public opens
**Review sharing**, which lists layers and rasters that are not public; choose **Update sharing** to
make them public too, or ask an administrator for those under **Needs an administrator**.

## Embed a map in another website

1. Share the map with **Public Access** and save.
2. Under **Embed on another website**, choose **Copy embed code** and paste it into your web page.

The embed shows the title, a **Legend** button, zoom buttons, a scale bar, basemap choices and **Open
full map ↗**. It always shows the public view, even to signed-in visitors, and only public layers appear.
Making the map private stops every embed.

A visitor who is not signed in can click a point, line or polygon to see its pop-up. The pop-up lists the layer's
active fields under the labels you gave them. A field that uses a picklist shows its stored code, and the pop-up has
no link to the full record, which needs a sign-in.

## Limits, and what the map deliberately does not do

- No 3D, no routing, and no analysis or geoprocessing tools.
- Styles are single symbol, unique values or number ranges. There are no styles sized by a number, no heat
  maps and no clustering, and no opacity setting for vector layers other than polygon fill.
- Labels use one field; labels and filters take no expressions.
- Print is one US Letter page with a fixed layout.
- Layers from another server load at most 2,000 features in view; zoom in for more.
- Address search, feature search and the **What's here?** address require signing in.
- Editing needs a connection; offline, the map shows only areas already loaded.

## If something goes wrong

| What you see | What to do |
|---|---|
| "No basemap installed yet — an administrator can set one up in Admin ▸ Basemap." | Layers still display. Ask an administrator; the page is **Admin** → **Basemap** (`guide-imagery.md`). |
| "This area is outside the downloaded basemap — an administrator can download it, or offer a streamed map, in Admin ▸ Basemap. Data layers still display." | Nothing is wrong with your layers. Pan back, switch to a streamed basemap if your portal lists one, or ask an administrator to download a larger area. |
| "Your map is empty — choose “Add layers” at the top to put something on it." | Add a layer; **Save map** is disabled on an empty map. |
| A layer is ticked but nothing draws, and its name is greyed with **Shown from zoom …** or **Shown up to zoom …** | The map is outside the layer's visible range. Click the line to zoom there, or change the range (**Set the zooms a layer is drawn at**). |
| "… unavailable to you and was skipped." | A layer is not shared with you; ask its owner. |
| "Could not open this map (HTTP 403)" or "(HTTP 404)" | The map is not shared with you or does not exist. |
| "Save failed: …" | Read the reason, check you are still signed in, and save again. |
| "The map has a layer from another site that blocks image export. Remove that layer, or use a same-origin source." | Remove that layer, then export. |
| "Could not build the PDF (…). Try a lower DPI, or remove the layer if it persists." | Choose a lower **Resolution**. |
| "Address search is unavailable — every locator failed; tell your administrator" | Tell your administrator. |
| "You’re offline — reconnect to edit. Your change wasn’t saved." | Reconnect and repeat the change. |
| "This is a multi-part shape — vertex editing isn’t supported yet." | Reshape it in a desktop GIS (`connect-desktop.md`). |

## Related guides

- `guide-portal.md` — signing in, the Catalog, groups and roles
- `guide-layers.md` — creating layers and tables, importing data
- `guide-geocoding.md` — locators and batch geocoding
- `guide-imagery.md` — rasters, the organization basemap and default extent
- `guide-dashboards.md` — dashboards
- `guide-story-maps.md` — story maps
- `connect-desktop.md` — using Talus layers in ArcGIS Pro and QGIS
