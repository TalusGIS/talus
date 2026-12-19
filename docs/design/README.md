# Design notes

Comments in the code often name a document, such as `decision-layer-zoom-range.md §5`. Those are the written
decisions Talus is built from: each significant feature gets one before any code is written.

The working documents stay in the private repository. They also hold things that don't belong in public, such as
customer names, server addresses, and how past security problems were found. The notes in this folder are public
versions written for readers outside the project. Each one keeps the name and the section numbers of the document
it comes from, so a reference in a comment leads to the same place here.

A note says what was decided, why, and what was turned down. It doesn't repeat the user guide: for how to use a
feature, see the guides in [`docs/`](../).

| Note | What it covers |
|---|---|
| [decision-add-from-url.md](decision-add-from-url.md) | Adding a layer to a map from a web address, fetched by the viewer's browser |
| [decision-export-everything.md](decision-export-everything.md) | One export of everything: every layer, table and attachment in one archive of files that open without Talus |
| [decision-external-catalog-items.md](decision-external-catalog-items.md) | References: outside services listed once in the catalog and shared like a layer |
| [decision-forms-ft2-calculations.md](decision-forms-ft2-calculations.md) | Calculated fields: one named operation over a record's own fields, worked out by the server on every save |
| [decision-forms-ft4-cross-layer-calculations.md](decision-forms-ft4-cross-layer-calculations.md) | Calculations the server alone can make: a value from another layer by key, from the polygon a record sits in or the nearest feature, a running number, a completion stamp |
| [decision-layer-zoom-range.md](decision-layer-zoom-range.md) | The zooms a layer is drawn at: a layer default and a map's own range |
| [decision-retire-builtins.md](decision-retire-builtins.md) | Removing the pilot's three built-in layers, so every layer is a hosted layer or a view |
| [decision-scheduled-url-pull.md](decision-scheduled-url-pull.md) | Layers kept up to date from a web address: the server fetches a public source on a schedule |
| [decision-sql-source-pull.md](decision-sql-source-pull.md) | Read-only copies of tables from a SQL database, refreshed on a schedule |
| [decision-streamed-basemap.md](decision-streamed-basemap.md) | Streamed basemaps: map backgrounds fetched from their publisher, and the choice to download instead |
| [decision-web-map-import.md](decision-web-map-import.md) | Importing an ArcGIS web map: read in the browser into a Talus map, with a report of what did not come across |

More are added with each release, starting with the ones the code cites most. If a comment cites a document that
isn't here and the comment alone doesn't explain the code, please open an issue.

## Words you'll see in the comments

The comments use a few working terms. This is what they mean.

| Term | Meaning |
|---|---|
| `decision-….md §5` | A written decision, and a section of it. The ones published so far are listed above. |
| fork A, fork B | One of the lettered choices a decision document weighed. The comment names the one that was taken. |
| F3, E4, A-3, g1 | A numbered item in the document the comment cites, such as one finding or one requirement. |
| `handoff-….md`, `design-handoff-….md` | The design specification a screen was built to: its layout, controls and wording. |
| slice | One piece of work, from its written decision to its tests. An *arc* is a series of slices on one feature. |
| Talus 17, Talus 44 | Numbered pieces of work from the first months of the build, before the decision documents had names. |
| V094 | A database migration, in `db/migrations/`. |
| invariant, inv04 | A security property the tests in `scripts/verify-invariants/` check, such as "a signed-out visitor can't read a private layer". |
| fence, HARD FENCE | A limit the code must never cross: what a job may never touch, or what a feature must never grow into. |
| pilot | The early version of Talus, before the first beta. |
