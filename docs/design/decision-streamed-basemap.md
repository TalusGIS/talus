# Design note: streamed basemaps

**In Talus since:** v1.0.0 (November 2026) · **Decided:** 10 November 2026, by the project lead

This is the public version of the decision behind streamed basemaps: map backgrounds that draw from the first
sign-in, before anything has been downloaded. Section numbers match the working document, so a comment that says
`decision-streamed-basemap.md §16` points at §16 below. Sections that hold only working detail are left out, which
is why the numbers skip. For how to use the feature, see "The organization basemap" in
[`guide-imagery.md`](../guide-imagery.md).

## §2 The problem

A Talus portal draws its street basemap (the Light, Dark and Gray looks) from one file covering the organization's
own area, which an administrator downloads once. Until that was done, a new portal had no street map: new maps opened
on aerial imagery under a notice saying no basemap was installed. The request was for the first map to look like a
map with no download step, as hosted GIS services do, with the download kept for those who want it. One thing was
fixed from the start: an organization must still be able to run with no map request leaving its network.

## §3 Where a streamed map could come from

- **A map service that needs an account.** Turned down. Its access code would ship inside every browser of every
  installation, and such services are metered.
- **Free vector tile services.** They lay their data out differently from Talus's downloaded basemap, so they would
  need a second set of map styles, and a map would change its look on the day an area was downloaded. Turned down.
- **A worldwide copy of the basemap file, hosted by the Talus project.** Same styles, same look. See §14.1.
- **OpenStreetMap's standard tiles.** A street map of the whole world, in one look, as pictures (raster tiles).
- **The U.S. Geological Survey's public maps.** A topographic street map and aerial imagery, United States only.

## §14 The decision: stream from the publisher

### §14.1 What was proposed first, and what was decided

The first proposal was the worldwide copy hosted by the Talus project, with each Talus server passing pieces of it on
to its own viewers. The project lead turned it down. It would have made every installation depend on the project
keeping a service running, and an organization could fairly ask what happens to its maps if the project stops. The
rule that came out of it: **Talus hosts no basemap tiles and passes none along.** Streaming and downloading both go
from the organization straight to the publisher.

Downloads already worked this way: **Admin → Basemap** takes the chosen area from the public Protomaps builds, which
are OpenStreetMap data packaged for download, or accepts an uploaded file in the same format. OpenStreetMap's own
tile servers cannot be the download source: their terms do not allow an area to be copied for offline use.

### §14.3 OpenStreetMap's conditions, and how Talus meets them

- **The viewer's browser fetches the tiles itself.** The server never passes them along, so each installation
  appears to OpenStreetMap as its own website, which is the ordinary way these tiles are used.
- **The credit stays in view.** The map's general attribution sits behind a small button, so Talus draws
  OpenStreetMap's credit on the map itself whenever one of its looks is the basemap, embedded maps included.
  Printed and exported maps carry the credit and the copyright address.
- **Talus stores no streamed tile and fetches none ahead.** Offline packages are cut from the downloaded area only.
- **Switching needs no upgrade.** OpenStreetMap offers its tile servers without a guarantee, so an administrator
  can stop offering them on one page.

### §14.4 The shape

Streamed basemaps are a short, fixed list of public maps, each named for its publisher and fetched by the viewer's
browser from that publisher: **OpenStreetMap**, **USGS Topo** and **Imagery** (Imagery was already offered).
**Admin → Basemap** sets which of them the portal offers and what new maps open on, above the download controls.

What it costs: a viewer's browser contacts the publisher, which sees the viewer's internet address, the area being
viewed and the portal's address. That includes signed-out visitors to public and embedded maps. So offering a
streamed map is an administrator's decision, and the page says in plain words what it sends where. The list is not a
gallery: there is no fourth publisher and no box for typing a tile address.

### §14.5 What a new map opens on

The candidates were OpenStreetMap, USGS Topo and Imagery. The project lead chose OpenStreetMap for a new
installation: it is the only one of the three that names the streets at the zooms people work at, and it covers the
world. USGS Topo shows street names only at its deepest zoom. An upgrade changes nothing (§15.1).

With no area downloaded, a new map that would start on a downloaded look starts on a streamed map the organization
offers instead: Imagery when offered, as before this work, otherwise the first one offered, otherwise nothing. A new
map that already starts on a streamed map is left alone.

### §14.6 Security

- A basemap is stored and exchanged as a **name from a closed list, never an address**. The three tile addresses
  are constants in the web client. Nothing a caller sends, a saved map holds or the server returns can point a
  browser anywhere else.
- Only an administrator can change what the portal offers or what new maps open on. A change to what is offered is
  recorded with who made it. The server refuses a name it does not know, and refuses an address.
- The server fetches nothing new and holds no credential for any publisher.
- If a publisher cannot be reached, its map draws empty. Layers and the other basemaps are not affected.

## §15 How it was built

### §15.1 The model

- **One new setting:** which publishers the portal offers. Every map reads it with the basemap status when it loads.
- **"New maps open on" must be a map the portal lists.** The server refuses one that is not. When a save withdraws
  the map new maps open on, the default moves in the same save, and the page says so before and after.
- **New installation or upgrade, with nobody asked.** The database step that adds the setting treats an
  installation that has never had a user as new: it offers all three publishers and opens new maps on OpenStreetMap.
  Every other installation is an upgrade. It keeps opening new maps on what it did before and offers only what it
  offered before, until an administrator changes the setting.

### §15.9 Nothing streamed is drawn on a guess

A map learns what the organization offers from the server when the page loads. Until that answer arrives, and if it
cannot be read at all, the offered list is treated as empty: no streamed map is listed or drawn, and the map uses a
downloaded look, which fetches nothing from outside. The Admin → Basemap page follows the same rule.

### §15.10 The Admin → Basemap page and the area picker

- The page has three parts: **What this portal lists**, **Map defaults** and **Downloaded map**.
- What the portal lists is saved with one **Save** button, not one tick at a time. Choosing where viewers' browsers
  go is one act and one record. Each tick box says what the map is and who publishes it.
- **Set on map**, the small map for drawing an area, draws on the downloaded area when there is one. Otherwise it
  draws on the first streamed map the organization offers, in the list's order. If there is neither, the page
  offers no picker and says why. The picker is handed a name from the offered list and cannot be handed an address.

## §16 Streamed or Downloaded as a stated choice, and two more OpenStreetMap looks

After seeing the first build, the project lead judged that listing the downloaded looks beside the streamed ones by
default would confuse: a downloaded look stops at the edge of the downloaded area. The download stays, as the
offline mode. What else was decided:

- **A portal says what it lists:** Streamed, Downloaded, or Streamed and downloaded. The first proposal had two
  choices. The third was added because every upgraded installation is already in it, and a setting that can be left
  but not returned to is a trap. A save that would list nothing is refused.

| Choice | Light, Dark, Gray listed | Streamed maps offered | Who starts here |
|---|---|---|---|
| Streamed | no | at least one | a new installation |
| Downloaded | yes | none | nobody; it is the choice for no outside map requests |
| Streamed and downloaded | yes | at least one | an installation that upgrades |

- **The basemap list says which kind is which,** with a caption over each group: Downloaded, Streamed.
- **OpenStreetMap Gray and OpenStreetMap Dark.** OpenStreetMap publishes one look, and other-coloured maps come from
  other publishers with terms of their own. So the browser recolours the standard tiles as it draws them, on the
  basemap's own layer, and the data layers keep their colours. No tile is changed, stored or served on, the request
  is the one the standard look makes, and the credit stays in view. One tick box covers all three looks: a look is
  offered when its publisher is. This adds two names and no address.
- **A saved map on a streamed map the portal stops offering** opens on what new maps open on. The portal's map says
  so in a line, and the saved map itself is not changed.
- **A saved map on Light, Dark or Gray keeps its look** while an area is downloaded, even on a portal that lists
  Streamed only (fork G3 in the working document). It is local and fetches nothing, and the basemap list shows it
  as one extra entry while it is drawn. The setting governs what is listed and what new maps open on, not what an
  existing map may draw. One rule for both directions was turned down: it would change the look of every saved map
  the moment the setting was changed.

## §19 Talus Field follows the same settings

Talus Field, the mobile app in Talus+, draws maps on phones, so "Downloaded sends no browser to the internet for a
map background" has to hold there too.

- Online, Field lists the streamed maps the organization offers, with OpenStreetMap's credit in view. Nothing
  streamed is kept on the phone or put in an offline pack. From a pack, Light, Dark and Gray are always available.
- A phone cannot always ask the server: a crew on mobile data may reach the publishers but not a server on the
  office network. The choice (fork H1 in the working document) was between never drawing a streamed map without a
  fresh answer, remembering the last answer for a limited time, and remembering it without limit. The limited time
  was chosen: a phone picks up a change the next time it reaches the server, and one that cannot reach it keeps the
  last settings it read for up to 7 days, then shows downloaded maps only.
- Talus Community has no Field, so its Admin → Basemap page says nothing about phones. In Talus+ it states the rule.

### §19.3 One set of rules

The rules about basemap names (which names are known, which publisher a look belongs to, what a portal may draw)
live in one small file of plain functions with no screen code in it. The map, the basemap list, the admin page and
Talus Field all call it. The unit tests load that same file, so they test the real rules and not a copy.
