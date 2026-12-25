import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Check, Star } from 'lucide-react'
import { Link } from 'react-router'

import { GeometryIcon, ReferenceIcon, TableIcon } from '@/features/catalog/ItemTypeIcons'
import { ADD_FILE_ACCEPT, MAX_FILE_MB } from '@/features/map/addFromFile'
import { EXT_KIND_LABEL, EXT_PALETTE, newExternalId, probeExternalUrl } from '@/features/map/addFromUrl'
import type { ExternalLayerSpec, ExternalProbe } from '@/features/map/addFromUrl'
import type { ExternalRef } from '@/lib/api'
import type { GeometryType } from '@/lib/api/types'
import Callout from '@/components/Callout'
import Dialog, { DialogActions } from '@/components/Dialog'
import FilePicker from '@/components/FilePicker'

/**
 * The map's "Add layers" dialog. One row under the title says where the layer comes from: the
 * Catalog, a File, a Web address, or a Sketch. The body is that source and nothing else, so each has
 * room to say what it takes and why it cannot be used, where before all four were stacked as bars
 * above the catalog's list and said those things only in a tooltip.
 *
 * Catalog: a search, the Catalog page's own scope filter (All / Owned by me / Shared with me /
 * Favorites), then the picker. A row is added by pressing it; once added it reads "Added" and cannot
 * be pressed again. **Done** closes the dialog (there is no "add all": nobody wants every layer on
 * one map).
 *
 * Add-only: removal lives in the TOC (LayerPane), so this panel never needs to deregister a layer.
 * Route layer is deliberately absent (routing is out of scope for Talus), and so is media.
 *
 * A MODAL since handoff-map-2a §2 (commit 4): it is a catalog browse — the one panel that wants
 * width — so it rides the .modal shell instead of the map__panel float.
 */

export interface AddableLayer {
  id: string
  label: string
  color: string
  favorite: boolean
  added: boolean
  // Catalog-parity scope tabs. owner = caller owns it; sharedWithMe = genuine share, not owned
  // (admin-override-only layers are false → they appear under "All" only).
  owner: boolean
  sharedWithMe: boolean
  // Geometry family, so the picker shows the same by-geometry glyph (tinted to `color`) as the TOC.
  // Absent on raster items (they render the striped raster swatch instead).
  geomType?: GeometryType
}

// Scope tabs mirroring the Catalog page filter (All / Owned by me / Shared with me / Favorites).
type AddTab = 'all' | 'owned' | 'shared' | 'favorites'
const ADD_TABS: { key: AddTab; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'owned', label: 'Owned by me' },
  { key: 'shared', label: 'Shared with me' },
  { key: 'favorites', label: 'Favorites' },
]

function inTab(l: AddableLayer, tab: AddTab): boolean {
  if (tab === 'owned') return l.owner
  if (tab === 'shared') return l.sharedWithMe
  if (tab === 'favorites') return l.favorite
  return true // all
}

// Where a layer can come from, in the order of the row. A source the caller has not wired is left out
// of the row. Routes and media are not sources and are not planned (see the note above).
type Source = 'catalog' | 'file' | 'url' | 'sketch'
const SOURCE_LABEL: Record<Source, string> = { catalog: 'Catalog', file: 'File', url: 'Web address', sketch: 'Sketch' }

/** The end of a picker row: a small outlined "Add" that reads "Added" once the row has been pressed.
 *  The whole row is the button; this is what tells a person so. */
const addState = (added: boolean): ReactNode =>
  added ? (
    <span className="add-layers__state is-added">
      <Check size={13} aria-hidden="true" /> Added
    </span>
  ) : (
    <span className="add-layers__state btn btn--xs">Add</span>
  )

/** A shared reference item in the picker's "References" group (decision-external-catalog-items.md):
 * the FULL item spec (the add seeds the op's snapshot straight from it) + picker state. */
export interface AddableReference {
  ref: ExternalRef
  added: boolean
  favorite: boolean
}

export interface AddLayersPanelProps {
  layers: AddableLayer[]
  /** The caller's rasters as addable items (V045+) — shown in a "Rasters" group below the layers. */
  rasters?: AddableLayer[]
  /** Standalone non-spatial tables (decision-map-tables.md) — a "Tables" group; adding one lists it in
   *  the map's Tables section (nothing drawn). */
  tables?: AddableLayer[]
  onAdd: (id: string) => void
  onAddRaster?: (id: string) => void
  onAddTable?: (id: string) => void
  onClose: () => void
  /** Add from file. Absent: File is not offered. canAddFromFile=false: the File source says that
   *  making a layer needs the publisher role, and its picker is off. */
  onPickFile?: (file: File) => void
  canAddFromFile?: boolean
  fileBusy?: boolean
  fileError?: string | null
  /** The refusal's way forward is Import in the Catalog (an over-size file): offer it as a button. */
  fileErrorOffersImport?: boolean
  /** The refusal has been read on File, now or at an earlier opening: it is not brought up elsewhere again.
   *  Kept by the owner, with the refusal: this dialog leaves the page when it is closed. */
  fileErrorSeen?: boolean
  onFileErrorSeen?: () => void
  /** Add from a web address: open to every signed-in user (nothing is created; the map stores a
   *  reference, and saving it to the catalog stays publisher-gated). Absent: not offered. */
  onAddExternal?: (spec: ExternalLayerSpec, extent: [number, number, number, number] | null) => void
  /** Shared reference items (decision-external-catalog-items.md) — a "References" group; adding one
   *  seeds an external op from the item (id + snapshot). */
  references?: AddableReference[]
  onAddReference?: (ref: ExternalRef) => void
  /** Save-to-catalog at add time (fork §3.6): publishers get an "also save to catalog" option on the
   *  URL confirm card — one probe, two outcomes. Returns the new item id. Absent/false = today's flow. */
  canSaveToCatalog?: boolean
  onSaveReference?: (payload: {
    title: string
    externalKind: ExternalLayerSpec['externalKind']
    url: string
    geometryType?: 'point' | 'line' | 'polygon'
    color?: string
    where?: string
  }) => Promise<string>
  /** Sketch: opens the map-notes toolbar (and closes this dialog). Absent: not offered. */
  onSketch?: () => void
}

export default function AddLayersPanel({
  layers,
  rasters = [],
  tables = [],
  onAdd,
  onAddRaster,
  onAddTable,
  onClose,
  onPickFile,
  canAddFromFile = false,
  fileBusy = false,
  fileError = null,
  fileErrorOffersImport = false,
  fileErrorSeen = false,
  onFileErrorSeen,
  onAddExternal,
  references = [],
  onAddReference,
  canSaveToCatalog = false,
  onSaveReference,
  onSketch,
}: AddLayersPanelProps) {
  const [query, setQuery] = useState('')
  const [tab, setTab] = useState<AddTab>('all')
  // Always opens on the Catalog. A file's refusal is said on File, where the person is when it arrives.
  const [source, setSource] = useState<Source>('catalog')
  // A file is read for a while, and its refusal can arrive while another source is showing. It is said
  // above that source until the person has been to File with it showing, and not again after.
  const seesIt = source === 'file' && fileError !== null && !fileErrorSeen
  useEffect(() => {
    if (seesIt) onFileErrorSeen?.()
  }, [seesIt, onFileErrorSeen])
  const fileElsewhere =
    source !== 'file' && !!onPickFile ? (fileBusy ? 'reading' : fileError !== null && !fileErrorSeen ? 'refused' : null) : null
  const sources: Source[] = ['catalog', ...(onPickFile ? (['file'] as const) : []), ...(onAddExternal ? (['url'] as const) : []), ...(onSketch ? (['sketch'] as const) : [])]
  // Add from a web address: paste → Check (probe the service, honest CORS/404 errors) → confirm card → add.
  // The dialog covers the map, so what was just added is said here.
  const [addedTitle, setAddedTitle] = useState<string | null>(null)
  const [urlText, setUrlText] = useState('')
  const [urlBusy, setUrlBusy] = useState(false)
  const [urlError, setUrlError] = useState<string | null>(null)
  const [probe, setProbe] = useState<ExternalProbe | null>(null)
  const [extTitle, setExtTitle] = useState('')
  const [extColor, setExtColor] = useState(EXT_PALETTE[0])
  // Fork §3.6 — "also save to catalog" (publishers only). Off by default: saving is a deliberate
  // act of curation, not a side effect of composing a map.
  const [saveToCatalog, setSaveToCatalog] = useState(false)
  const [saveBusy, setSaveBusy] = useState(false)

  const runProbe = (): void => {
    setUrlBusy(true)
    setUrlError(null)
    setProbe(null)
    setAddedTitle(null)
    void probeExternalUrl(urlText)
      .then((p) => {
        setProbe(p)
        setExtTitle(p.title.slice(0, 80))
      })
      .catch((e) => setUrlError(e instanceof Error ? e.message : 'Could not read that URL'))
      .finally(() => setUrlBusy(false))
  }

  const addExternal = async (): Promise<void> => {
    if (!probe || !onAddExternal) return
    const isVector = probe.externalKind === 'arcgis-feature' || probe.externalKind === 'geojson'
    const spec: ExternalLayerSpec = {
      externalId: newExternalId(),
      externalKind: probe.externalKind,
      url: probe.url,
      title: extTitle.trim() || probe.title.slice(0, 80) || 'External layer',
      ...(isVector ? { geometryType: probe.geometryType, color: extColor } : {}),
      ...(probe.where ? { where: probe.where } : {}),
    }
    // Fork §3.6 — one probe, two outcomes: create the catalog item first, then land the op linked
    // to it (id + snapshot). A failed save keeps the card open with an honest error — nothing is
    // half-done (no orphan op that claims to be saved).
    if (saveToCatalog && onSaveReference) {
      setSaveBusy(true)
      setUrlError(null)
      try {
        spec.externalItemId = await onSaveReference({
          title: spec.title,
          externalKind: spec.externalKind,
          url: spec.url,
          geometryType: spec.geometryType,
          color: spec.color,
          where: spec.where,
        })
      } catch (e) {
        setUrlError(e instanceof Error ? e.message : 'Could not save the reference to the catalog')
        setSaveBusy(false)
        return
      }
      setSaveBusy(false)
    }
    onAddExternal(spec, probe.extent4326)
    setProbe(null)
    setUrlText('')
    setSaveToCatalog(false)
    setAddedTitle(spec.title)
  }
  const q = query.trim().toLowerCase()
  const filtered = useMemo(
    () => layers.filter((l) => inTab(l, tab) && (!q || l.label.toLowerCase().includes(q))),
    [layers, tab, q],
  )
  const rasterMatches = q ? rasters.filter((r) => r.label.toLowerCase().includes(q)) : rasters
  const tableMatches = q ? tables.filter((t) => t.label.toLowerCase().includes(q)) : tables
  const referenceMatches = q
    ? references.filter((r) => r.ref.title.toLowerCase().includes(q))
    : references

  return (
    <Dialog
      title="Add layers"
      size="md"
      className="add-layers"
      onClose={onClose}
      cancelLabel={null}
      subhead={
        sources.length > 1 ? (
          <div className="catalog__segmented add-layers__switch" role="group" aria-label="Where the layer comes from">
            {sources.map((k) => (
              <button
                key={k}
                type="button"
                className={`catalog__seg${source === k ? ' catalog__seg--active' : ''}`}
                aria-pressed={source === k}
                onClick={() => setSource(k)}
              >
                {SOURCE_LABEL[k]}
              </button>
            ))}
          </div>
        ) : undefined
      }
    >
      {fileElsewhere === 'reading' && (
        <p className="modal__muted" role="status">
          Reading the file…
        </p>
      )}
      {fileElsewhere === 'refused' && (
        <p className="sign-form__error" role="alert">
          The file was not added.{' '}
          <button type="button" className="btn btn--sm" onClick={() => setSource('file')}>
            See why
          </button>
        </p>
      )}
      {source === 'file' && onPickFile && (
        <div className="add-layers__pane">
          <p className="add-layers__lead">A file becomes a new layer in the catalog, and that layer is added to this map.</p>
          {!canAddFromFile && (
            <Callout tone="neutral">Making a layer needs the publisher role. A layer that is already in the catalog can be added by anyone who can see it.</Callout>
          )}
          <FilePicker
            accept={ADD_FILE_ACCEPT}
            disabled={!canAddFromFile || fileBusy}
            ariaLabel="File to add"
            hint={`A zipped Shapefile or a GeoPackage up to ${MAX_FILE_MB} MiB, a GeoJSON file, or a CSV`}
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) onPickFile(f)
              e.target.value = '' // choosing the same file again must be noticed
            }}
          />
          {fileBusy && (
            <p className="modal__muted" role="status">
              Reading file…
            </p>
          )}
          {fileError !== null && <p className="sign-form__error">{fileError}</p>}
          {fileError !== null && fileErrorOffersImport && (
            <p className="add-layers__file-next">
              {/* A plain in-app link: leaving a map with unsaved changes still meets the leave prompt. */}
              <Link className="btn btn--sm" to="/catalog?import=1">
                Open Import in the Catalog
              </Link>
            </p>
          )}
        </div>
      )}

      {source === 'url' && onAddExternal && (
        <div className="add-layers__pane">
          <p className="add-layers__lead">The layer stays on its own server. This map only points to it.</p>
          <div className="add-layers__url-row">
            <input
              type="url"
              placeholder="Paste a service or file address…"
              value={urlText}
              onChange={(e) => setUrlText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && urlText.trim() && !urlBusy) runProbe()
              }}
              aria-label="Web address"
            />
            <button type="button" className="btn btn--sm" disabled={urlBusy || !urlText.trim()} onClick={runProbe}>
              {urlBusy ? 'Checking…' : 'Check'}
            </button>
          </div>
          <p className="modal__muted add-layers__url-hint">
            An ArcGIS feature or image service, a GeoJSON address, or an XYZ tile template.
          </p>
          {urlError !== null && <p className="sign-form__error">{urlError}</p>}
          {addedTitle !== null && probe === null && (
            <Callout tone="success" role="status">
              “{addedTitle}” is on the map.
            </Callout>
          )}
          {probe !== null && (
            <div className="add-layers__url-card">
              <div className="modal__muted">{EXT_KIND_LABEL[probe.externalKind]}</div>
              <input
                type="text"
                value={extTitle}
                maxLength={80}
                onChange={(e) => setExtTitle(e.target.value)}
                aria-label="Layer title"
              />
              {(probe.externalKind === 'arcgis-feature' || probe.externalKind === 'geojson') && (
                <div className="modal__swatches">
                  {EXT_PALETTE.map((c) => (
                    <button
                      key={c}
                      type="button"
                      className={`modal__swatch${extColor === c ? ' is-selected' : ''}`}
                      style={{ background: c }}
                      aria-label={`Color ${c}`}
                      aria-pressed={extColor === c}
                      onClick={() => setExtColor(c)}
                    />
                  ))}
                </div>
              )}
              <div className="modal__muted">
                {probe.featureCount !== null && <>{probe.featureCount.toLocaleString()} features</>}
                {probe.where && <> · filtered: <code>{probe.where}</code></>}
              </div>
              {canSaveToCatalog && onSaveReference && (
                <label className="add-layers__savecat">
                  <input
                    type="checkbox"
                    checked={saveToCatalog}
                    onChange={(e) => setSaveToCatalog(e.target.checked)}
                  />
                  <span>
                    Also save it to the catalog as a reference. It is yours alone until you share it; then
                    others can find it under Catalog here and add it.
                  </span>
                </label>
              )}
              <button type="button" className="btn btn--sm btn--primary" disabled={saveBusy} onClick={() => void addExternal()}>
                {saveBusy ? 'Saving…' : 'Add to map'}
              </button>
            </div>
          )}
        </div>
      )}

      {source === 'sketch' && onSketch && (
        <div className="add-layers__pane">
          <p className="add-layers__lead">
            Notes drawn on this map: points, lines and areas, each with a label. They are saved with the map and
            are not a layer in the catalog.
          </p>
          <p>
            <button type="button" className="btn btn--sm btn--primary" onClick={onSketch}>
              Start sketching
            </button>
          </p>
        </div>
      )}

      {source === 'catalog' && (
        <>
          {layers.length === 0 ? (
            <p className="add-layers__empty">No layers available to add.</p>
          ) : (
            <>
              <input
                className="add-layers__search"
                type="search"
                placeholder="Search layers…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Search layers"
              />

              {/* Scope filter, as on the Catalog page (All / Owned by me / Shared with me / Favorites). */}
              <div className="catalog__segmented add-layers__tabs" role="group" aria-label="Layer scope">
                {ADD_TABS.map((t) => (
                  <button
                    key={t.key}
                    type="button"
                    className={`catalog__seg${tab === t.key ? ' catalog__seg--active' : ''}`}
                    aria-pressed={tab === t.key}
                    onClick={() => setTab(t.key)}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              {filtered.length === 0 ? (
                <p className="add-layers__empty">
                  {q ? `No layers match “${query.trim()}”.` : 'No layers in this filter.'}
                </p>
              ) : (
                <ul className="add-layers__list">
                  {filtered.map((l) => (
                    <li key={l.id}>
                      <button
                        type="button"
                        className={`add-layers__item${l.added ? ' is-added' : ''}`}
                        onClick={() => !l.added && onAdd(l.id)}
                        disabled={l.added}
                        aria-pressed={l.added}
                      >
                        <span className="add-layers__swatch add-layers__swatch--geom" style={{ color: l.color }}>
                          <GeometryIcon geomType={l.geomType} className="add-layers__geom" />
                        </span>
                        <span className="add-layers__name">{l.label}</span>
                        {l.favorite && (
                          <span className="add-layers__fav" title="Favorite">
                            <Star size={13} fill="currentColor" aria-hidden="true" />
                          </span>
                        )}
                        {addState(l.added)}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}

          {rasterMatches.length > 0 && onAddRaster && (
            <div className="add-layers__group">
              <div className="add-layers__grouphdr">Rasters</div>
              <ul className="add-layers__list">
                {rasterMatches.map((r) => (
                  <li key={r.id}>
                    <button
                      type="button"
                      className={`add-layers__item${r.added ? ' is-added' : ''}`}
                      onClick={() => !r.added && onAddRaster(r.id)}
                      disabled={r.added}
                      aria-pressed={r.added}
                    >
                      <span className="add-layers__swatch add-layers__swatch--raster" />
                      <span className="add-layers__name">{r.label}</span>
                      {r.favorite && (
                        <span className="add-layers__fav" title="Favorite">
                          <Star size={13} fill="currentColor" aria-hidden="true" />
                        </span>
                      )}
                      {addState(r.added)}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {referenceMatches.length > 0 && onAddReference && (
            <div className="add-layers__group">
              <div className="add-layers__grouphdr">References</div>
              <ul className="add-layers__list">
                {referenceMatches.map((r) => (
                  <li key={r.ref.id}>
                    <button
                      type="button"
                      className={`add-layers__item${r.added ? ' is-added' : ''}`}
                      onClick={() => !r.added && onAddReference(r.ref)}
                      disabled={r.added}
                      aria-pressed={r.added}
                      title={`${EXT_KIND_LABEL[r.ref.externalKind]} — referenced external service`}
                    >
                      <span
                        className="add-layers__swatch add-layers__swatch--geom"
                        style={{ color: r.ref.color ?? 'var(--color-muted)' }}
                      >
                        <ReferenceIcon
                          externalKind={r.ref.externalKind}
                          geomType={r.ref.geometryType ?? undefined}
                          className="add-layers__geom"
                        />
                      </span>
                      <span className="add-layers__name">{r.ref.title}</span>
                      {r.favorite && (
                        <span className="add-layers__fav" title="Favorite">
                          <Star size={13} fill="currentColor" aria-hidden="true" />
                        </span>
                      )}
                      {addState(r.added)}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {tableMatches.length > 0 && onAddTable && (
            <div className="add-layers__group">
              <div className="add-layers__grouphdr">Tables</div>
              <ul className="add-layers__list">
                {tableMatches.map((t) => (
                  <li key={t.id}>
                    <button
                      type="button"
                      className={`add-layers__item${t.added ? ' is-added' : ''}`}
                      onClick={() => !t.added && onAddTable(t.id)}
                      disabled={t.added}
                      aria-pressed={t.added}
                    >
                      <span className="add-layers__swatch add-layers__swatch--geom" style={{ color: t.color }}>
                        <TableIcon className="add-layers__geom" />
                      </span>
                      <span className="add-layers__name">{t.label}</span>
                      {t.favorite && (
                        <span className="add-layers__fav" title="Favorite">
                          <Star size={13} fill="currentColor" aria-hidden="true" />
                        </span>
                      )}
                      {addState(t.added)}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {/* Done closes the dialog. */}
      <DialogActions>
        <button type="button" className="btn" onClick={onClose}>
          Done
        </button>
      </DialogActions>
    </Dialog>
  )
}
