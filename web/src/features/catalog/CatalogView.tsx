import { type ReactNode, useCallback, useEffect, useMemo, useState } from 'react'
import { Plus } from 'lucide-react'
import { useNavigate, useParams, useSearchParams } from 'react-router'
import { useAuth } from 'react-oidc-context'

import {
  ApiError,
  addFavorite,
  deleteExternalRef,
  deleteFieldProject,
  deleteLayer,
  deleteLayerView,
  deleteRaster,
  deleteWebMap,
  fetchLayerUsage,
  fetchMyExternalRefs,
  fetchMyFieldProjects,
  fetchMyLayers,
  fetchWebSources,
  fetchMyRasters,
  fetchMyWebMaps,
  fetchRasterUsage,
  removeFavorite,
  USAGE_DISCLAIMER,
} from '@/lib/api'
import type { ExternalRef, ExternalRefSummary, FieldProjectSummary, GeometryType, MyFieldProjects, MyLayer, MyRasters, MyWebMaps, RasterSummary, ShareLevel, UsageRef, WebMapSummary, WebSource } from '@/lib/api'
import { cardBadge } from '@/features/admin/webSourceText'
import { withRefUpdate } from './refRow'
import { useIsAdmin, useIsPublisher } from '@/lib/auth/roles'
import { LatestRead } from '@/lib/latestRead'
import { readFault } from '@/lib/readFault'
import { EXT_KIND_LABEL } from '@/features/map/addFromUrl'
import CreateLayerWizard, { type LayerKind } from '@/features/map/CreateLayerWizard'
import CreateExternalRefDialog from '@/features/catalog/CreateExternalRefDialog'
import ManageMapDialog from '@/features/catalog/ManageMapDialog'
import ManageExternalRefDialog from '@/features/catalog/ManageExternalRefDialog'
import ManageLayerDialog from '@/features/catalog/ManageLayerDialog'
import type { ManageSectionId } from '@/features/catalog/manageSections'
import ManageFieldProjectDialog from '@/features/catalog/ManageFieldProjectDialog'
import ManageRasterDialog from '@/features/catalog/ManageRasterDialog'
import FieldProjectImportDialog from '@/features/catalog/FieldProjectImportDialog'
import UploadFieldProjectDialog from '@/features/catalog/UploadFieldProjectDialog'
import ImportWizard, { type ImportSource } from '@/features/catalog/ImportWizard'
import DatabaseSourcesView from '@/features/admin/DatabaseSourcesView'
import { usePaidCatalogFacets } from '@paid'
import UploadRasterDialog from '@/features/catalog/UploadRasterDialog'
import UseInWizard from '@/features/catalog/UseInWizard'
import RasterUseInWizard from '@/features/catalog/RasterUseInWizard'

import { FieldProjectIcon, GeometryIcon, MapIcon, ReferenceIcon } from './ItemTypeIcons'
import RasterThumb from './RasterThumb'
import LayerDataView from './LayerDataView'
import CloseButton from '@/components/CloseButton'
import ReadFailed from '@/components/ReadFailed'
import useConfirm from '@/components/useConfirm'
import EmptyState from '@/components/EmptyState'
import PageHeader from '@/components/PageHeader'
import CatalogRow from './CatalogRow'
import CatalogToolbar from './CatalogToolbar'
import { SHARE_LABEL, emptyParts, filterAndSort, type Scope, type ShareFilter } from './catalogFilters'

/**
 * The catalog — Talus's item-browsing surface (the concept ArcGIS calls "Content"). Lists the
 * layers the caller can view (GET /me/layers), each opening its Data interface, with a
 * lightweight scope filter — All · Owned by me · Shared with me (Talus 18). This is AGO's
 * "My Content / My Organization" concept as ONE legible filter, not five tabs.
 *
 * Selection is URL-driven: `/catalog` is the list, `/catalog/:layerId` is that layer's Data
 * view — so a layer is deep-linkable, survives refresh, and rides browser back/forward. The
 * scope filter accepts an optional `?scope=owned|shared` to seed its initial value (read once
 * on mount), so a link can land the catalog pre-scoped — e.g. Home's "owned by you" → /catalog?scope=owned.
 */

function inScope(layer: MyLayer, scope: Scope): boolean {
  if (scope === 'owned') return layer.owner
  // "Shared with me" = a genuine share. For a regular caller this == !owner; for an admin, layers visible
  // only via admin override are sharedWithMe:false → they appear in "All" only (admin-sees-all). Fall back
  // to !owner when the flag is absent (older payloads).
  if (scope === 'shared') return layer.sharedWithMe ?? !layer.owner
  return true
}

/** The layer type icon — a by-geometry glyph (point / line / polygon) so the row reads its shape at a
 * glance, tinted orange when the layer is empty (Talus 36 health tell — count === 0). A null/undefined
 * count (no backing table, or maps which have none) gets the default color. The empty state also
 * carries a tooltip/aria-label so "why orange" reads on hover and to AT. */
function LayerTypeIcon({
  featureCount,
  geomType,
}: {
  featureCount?: number | null
  // 'none' genuinely flows here: non-spatial tables list in the catalog and GeometryIcon renders
  // their table glyph (the nonspatial-tables widening this prop missed — tsc -b fix, 2026-07-03).
  geomType?: GeometryType | 'none' | null
}) {
  if (featureCount === 0) {
    return (
      <span
        className="catalog__health"
        role="img"
        aria-label="Empty layer — no features"
        title="Empty layer — no features"
      >
        <GeometryIcon geomType={geomType} className="catalog__type-icon catalog__type-icon--empty" />
      </span>
    )
  }
  return <GeometryIcon geomType={geomType} className="catalog__type-icon" />
}

/**
 * An empty list, in a card of its own where the list would be. The first sentence of the message says
 * that the list is empty, and why under these filters; where there is a second, it says how the first
 * thing gets there, and the button that does it stands under it for a person who may.
 */
function emptyList(message: string, action: ReactNode): ReactNode {
  const { title, detail } = emptyParts(message)
  return <EmptyState className="empty-state--card catalog__empty" title={title} detail={detail} action={detail !== undefined ? action : undefined} />
}

/** Per-scope empty-state copy — so the message names WHY the list is empty under this filter. */
const EMPTY_COPY: Record<Scope, string> = {
  all: 'No layers available to you.',
  owned: 'No layers owned by you yet.',
  shared: 'No layers shared with you.',
}

/** The 'all' scope with nothing narrowing it is the first screen of every fresh install — the
 * catalog ships empty by design (no seed data; the user brings their own), so it names the next
 * step instead of dead-ending, the way the Maps facet already does. Gated on `canImport` because
 * Import is publisher-only: naming a control a viewer cannot see would be a worse dead end
 * than the plain sentence. */
const EMPTY_ALL_IMPORT = 'No layers yet. Add one with Import.'

/** Per-scope empty-state copy for the Maps facet (Talus 21). */
const MAP_EMPTY_COPY: Record<Scope, string> = {
  all: 'No saved maps yet. Compose one in New map and Save it.',
  owned: 'No maps owned by you yet.',
  shared: 'No maps shared with you.',
}

/** Empty-state copy when a name search is active — takes precedence over every other filter,
 * since the query is the most specific (and most recently typed) narrowing. `plural` is the
 * item-type plural: 'layers' | 'tables' | 'maps' | 'rasters' | 'references'. */
function searchEmptyMessage(plural: string, query: string): string {
  return `No ${plural} match “${query}”.`
}

/** Empty-state copy, folding in the share-status + ★ Favorites filters so the reason is exact for
 * any scope+share+favorites combination. The more specific share filter takes precedence. */
function emptyMessage(scope: Scope, favoritesOnly: boolean, shareFilter: ShareFilter, canImport: boolean): string {
  if (shareFilter !== 'all') {
    return `No layers with “${SHARE_LABEL[shareFilter]}” sharing${favoritesOnly ? ' in your favorites' : ''}.`
  }
  if (favoritesOnly) {
    if (scope === 'owned') return 'No owned layers favorited yet.'
    if (scope === 'shared') return 'No shared layers favorited yet.'
    return 'No favorites yet — tap a layer’s star to add one.'
  }
  if (scope === 'all' && canImport) return EMPTY_ALL_IMPORT
  return EMPTY_COPY[scope]
}

/** Maps counterpart of emptyMessage — same precedence (share filter, then favorites, then scope). */
function mapEmptyMessage(scope: Scope, favoritesOnly: boolean, shareFilter: ShareFilter): string {
  if (shareFilter !== 'all') {
    return `No maps with “${SHARE_LABEL[shareFilter]}” sharing${favoritesOnly ? ' in your favorites' : ''}.`
  }
  if (favoritesOnly) {
    if (scope === 'owned') return 'No owned maps favorited yet.'
    if (scope === 'shared') return 'No shared maps favorited yet.'
    return 'No favorite maps yet — tap a map’s star to add one.'
  }
  return MAP_EMPTY_COPY[scope]
}

/** Per-scope empty-state copy for the Rasters facet (V045+). */
const RASTER_EMPTY_COPY: Record<Scope, string> = {
  all: 'No rasters yet. Upload a Cloud-Optimized GeoTIFF (COG).',
  owned: 'No rasters owned by you yet.',
  shared: 'No rasters shared with you.',
}

/** Rasters counterpart of emptyMessage — same precedence (share filter, then favorites, then scope). */
function rasterEmptyMessage(scope: Scope, favoritesOnly: boolean, shareFilter: ShareFilter): string {
  if (shareFilter !== 'all') {
    return `No rasters with “${SHARE_LABEL[shareFilter]}” sharing${favoritesOnly ? ' in your favorites' : ''}.`
  }
  if (favoritesOnly) {
    if (scope === 'owned') return 'No owned rasters favorited yet.'
    if (scope === 'shared') return 'No shared rasters favorited yet.'
    return 'No favorite rasters yet — tap a raster’s star to add one.'
  }
  return RASTER_EMPTY_COPY[scope]
}

/** Per-scope empty-state copy for the References facet (decision-external-catalog-items.md). */
const REF_EMPTY_COPY: Record<Scope, string> = {
  all: 'No references yet. Use New reference to point at a service another organization hosts.',
  owned: 'No references owned by you yet.',
  shared: 'No references shared with you.',
}

/** References counterpart of emptyMessage — same precedence (share filter, then favorites, then scope). */
function refEmptyMessage(scope: Scope, favoritesOnly: boolean, shareFilter: ShareFilter): string {
  if (shareFilter !== 'all') {
    return `No references with “${SHARE_LABEL[shareFilter]}” sharing${favoritesOnly ? ' in your favorites' : ''}.`
  }
  if (favoritesOnly) {
    if (scope === 'owned') return 'No owned references favorited yet.'
    if (scope === 'shared') return 'No shared references favorited yet.'
    return 'No favorite references yet — tap a reference’s star to add one.'
  }
  return REF_EMPTY_COPY[scope]
}

/** Per-scope empty-state copy for the Field projects facet (V085, decision-field-projects.md). */
const PROJECT_EMPTY_COPY: Record<Scope, string> = {
  all: 'No field projects yet. Upload a QField project (.qgz) to give crews one import URL.',
  owned: 'No field projects owned by you yet.',
  shared: 'No field projects shared with you.',
}

/** Field-projects counterpart of emptyMessage — same precedence (share filter, favorites, scope). */
function projectEmptyMessage(scope: Scope, favoritesOnly: boolean, shareFilter: ShareFilter): string {
  if (shareFilter !== 'all') {
    return `No field projects with “${SHARE_LABEL[shareFilter]}” sharing${favoritesOnly ? ' in your favorites' : ''}.`
  }
  if (favoritesOnly) {
    if (scope === 'owned') return 'No owned field projects favorited yet.'
    if (scope === 'shared') return 'No shared field projects favorited yet.'
    return 'No favorite field projects yet — tap a project’s star to add one.'
  }
  return PROJECT_EMPTY_COPY[scope]
}

/** The lists this screen reads, each with its own failure. The Layers and Tables tabs share one. */
type CatalogList = 'layers' | 'maps' | 'rasters' | 'refs' | 'projects'

export default function CatalogView() {
  const auth = useAuth()
  const navigate = useNavigate()
  const { layerId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const [layers, setLayers] = useState<MyLayer[] | null>(null)
  // Why the last read of a list failed; cleared by its next good read. The layer list is read again
  // each time the sign-in renews, so a read can fail behind a dialog that holds typed input or a
  // running copy. A failure must therefore never replace the screen: a list already read stays, with a
  // line saying it may be out of date, and only a list never read gives its place to the error.
  const [listErrors, setListErrors] = useState<Partial<Record<CatalogList, string>>>({})
  const listRead = useCallback((list: CatalogList) => {
    setListErrors((prev) => (prev[list] === undefined ? prev : { ...prev, [list]: undefined }))
  }, [])
  const listFailed = useCallback((list: CatalogList, e: unknown) => {
    setListErrors((prev) => ({ ...prev, [list]: readFault(e) }))
  }, [])
  // Two reads of one list can be out at once, and a change made here can overtake one (changedHere).
  const [reads] = useState<Record<CatalogList, LatestRead>>(() => ({
    layers: new LatestRead(), maps: new LatestRead(), rasters: new LatestRead(), refs: new LatestRead(), projects: new LatestRead(),
  }))
  const [layersAsked, setLayersAsked] = useState(false) // a read of the layers is out
  // A transient, dismissible message for action-level outcomes (a permission denial, a blocked or
  // failed delete) — distinct from `listErrors`, which is about reading the lists themselves.
  // This keeps the list on screen so the user can react (e.g. open Manage and clear protection).
  const [notice, setNotice] = useState<string | null>(null)
  // Seed the scope from `?scope=` once on mount (validated; anything else → 'all'). This is a
  // one-time initial value, not a synced source of truth — toggling the control doesn't rewrite
  // the URL — so a link like /catalog?scope=owned lands pre-scoped without further coupling.
  const [scope, setScope] = useState<Scope>(() => {
    const s = searchParams.get('scope')
    return s === 'owned' || s === 'shared' ? s : 'all'
  })
  const [favoritesOnly, setFavoritesOnly] = useState(false)
  // Name search, shared across all facets like favorites/share (uniform concept). Matching mirrors
  // the map's Add Layers panel: trimmed, case-insensitive substring on the item's display name.
  const [search, setSearch] = useState('')
  const q = search.trim().toLowerCase()
  // Talus 24 c3 — share-status filter + Modified sort. Shared across both lists (layers + maps):
  // they're uniform concepts, unlike the per-type owned/shared scope. Sort defaults newest-first.
  const [shareFilter, setShareFilter] = useState<ShareFilter>('all')
  const [sortDesc, setSortDesc] = useState(true)
  // Talus 20 — the catalog browses item types: Layers, Maps (saved web maps), Rasters (V045+), and
  // References (external catalog items, V060).
  // Databases (decision-sql-source-pull.md, placement ruled 2026-10-01): a publisher's own database
  // connections and pulls — its own facet beside References, never combined with it (a reference is a
  // live pointer the browser fetches; a database source is a server-side login whose pulls land in
  // Tables). Deep link: /catalog?tab=databases (the New ▾ menu).
  // The Talus+ facets: Dashboards · Stories · Reports beside Maps — a saved dashboard is found
  // where a saved map is, the way ArcGIS Online's Content page lists every item type. Entitled
  // modules only (the stub returns none); deep link `/catalog?tab=<key>` like Databases.
  const paidFacets = usePaidCatalogFacets()
  const [mode, setMode] = useState<string>(() => {
    const tab = new URLSearchParams(window.location.search).get('tab')
    return tab === 'databases' || tab === 'dashboards' || tab === 'stories' || tab === 'reports' ? tab : 'layers'
  })
  const paidFacet = paidFacets.find((f) => f.key === mode) ?? null
  // Talus 21 — maps come in two buckets (owned + shared-with-me); a Maps scope filters between
  // them, mirroring the layer scope. `mapScope` is independent of the layer `scope`.
  const [myMaps, setMyMaps] = useState<MyWebMaps | null>(null)
  const [mapScope, setMapScope] = useState<Scope>('all')
  // Rasters facet (V045+) — own buckets (owned + shared-with-me) + scope, mirroring Maps.
  const [myRasters, setMyRasters] = useState<MyRasters | null>(null)
  const [rasterScope, setRasterScope] = useState<Scope>('all')
  const [uploadOpen, setUploadOpen] = useState(false)
  // null = closed. Open, it says which source is chosen, and whether the caller already named it (a
  // button for that source; the map's Add from file, sending on a file too large for it), in which
  // case the wizard opens past the question of source.
  const [importAt, setImportAt] = useState<{ source: ImportSource; pastSource: boolean } | null>(null)
  // References facet (decision-external-catalog-items.md) — a flat list with owner/shared flags
  // (like layers, unlike the maps/rasters buckets) + its own scope.
  const [myRefs, setMyRefs] = useState<ExternalRefSummary[] | null>(null)
  const [refScope, setRefScope] = useState<Scope>('all')
  const [createRefOpen, setCreateRefOpen] = useState(false)
  const [managingRef, setManagingRef] = useState<ExternalRefSummary | null>(null)
  // Field projects facet (V085, decision-field-projects.md) — buckets + scope, mirroring Rasters.
  const [myProjects, setMyProjects] = useState<MyFieldProjects | null>(null)
  const [projectScope, setProjectScope] = useState<Scope>('all')
  const [uploadProjectOpen, setUploadProjectOpen] = useState(false)
  // The project whose Import-URL dialog is open (the F7 OPEN affordance — never a viewer).
  const [importProject, setImportProject] = useState<FieldProjectSummary | null>(null)
  const [managingProject, setManagingProject] = useState<FieldProjectSummary | null>(null)
  // Talus 21/24 — the map whose Manage dialog is open (null = closed).
  const [managingMap, setManagingMap] = useState<WebMapSummary | null>(null)
  // Talus 24 — the layer whose Manage dialog is open (null = closed).
  const [managingLayer, setManagingLayer] = useState<MyLayer | null>(null)
  // Interop I-1 — the layer whose "Use in…" wizard is open (null = closed). Any viewer may open it
  // (consuming a shared layer in QGIS is exactly the viewer use case; the server scopes everything).
  const [useInLayer, setUseInLayer] = useState<MyLayer | null>(null)
  // Interop I-2 — the raster whose "Use in…" (WMTS) wizard is open (null = closed).
  const [useInRaster, setUseInRaster] = useState<RasterSummary | null>(null)
  // How to open the layer Manage dialog: the normal "Manage" button uses the default ({}, → Sharing tab);
  // the create flow opens it on the Fields tab and optionally auto-expands the schema import panel.
  const [manageIntent, setManageIntent] = useState<{ defaultTab?: ManageSectionId; openImport?: boolean }>({})
  // V045+ — the raster whose Manage dialog is open (null = closed).
  const [managingRaster, setManagingRaster] = useState<RasterSummary | null>(null)
  // Talus 20 — Create layer moved here from the map (content management lives in the Catalog).
  const isPublisher = useIsPublisher()
  const isAdmin = useIsAdmin()
  // null = closed. Open, it says which kind is chosen and whether the button that opened it already
  // named the kind (New table), in which case the wizard starts past that question.
  const [newLayer, setNewLayer] = useState<{ kind: LayerKind; pastKind: boolean } | null>(null)
  // Addresses that open one of the two wizards from elsewhere in the portal:
  //   /catalog?import=1       Import on a file — where the map's Add from file sends a file too large for it
  //   /catalog?import=choose  Import on its first step — the New menu's "Import"
  //   /catalog?new=layer      New layer on its first step — the New menu's "Layer"
  // The flag is consumed (dropped from the address) so a reload or Back does not reopen the wizard.
  // Publishers only, like the buttons; the doors themselves check again on the server.
  useEffect(() => {
    const bring = searchParams.get('import')
    const make = searchParams.get('new')
    if ((bring !== '1' && bring !== 'choose' && make !== 'layer') || !isPublisher) return
    setMode('layers')
    if (bring === '1' || bring === 'choose') setImportAt({ source: 'file', pastSource: bring === '1' })
    else setNewLayer({ kind: 'blank', pastKind: false })
    const next = new URLSearchParams(searchParams)
    next.delete('import')
    next.delete('new')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams, isPublisher])

  // The caller's own web sources, by the layer each keeps up to date. A publisher's only; they
  // mark that person's own rows ("Refreshed today, 2:00 AM") and tell the Manage dialog why the
  // layer cannot be edited. If this cannot be read the rows are simply unmarked. Read with the
  // layers (every load, and after an import or a transfer) and again when a source is changed on
  // the Data sources tab.
  const [webSources, setWebSources] = useState<Map<string, WebSource>>(new Map())
  const reloadWebSources = useCallback(() => {
    const token = auth.user?.access_token
    if (!token || !isPublisher) return
    fetchWebSources(token)
      .then((r) => setWebSources(new Map(r.sources.map((s) => [s.targetLayerId, s]))))
      .catch(() => setWebSources(new Map()))
  }, [auth.user?.access_token, isPublisher])

  const reloadLayers = useCallback(() => {
    const token = auth.user?.access_token
    if (!token) return
    const counts = reads.layers.begin()
    setLayersAsked(true)
    fetchMyLayers(token)
      .then((r) => { if (counts()) { setLayers(r.layers); listRead('layers'); setLayersAsked(false) } })
      .catch((e) => { if (counts()) { listFailed('layers', e); setLayersAsked(false) } })
    reloadWebSources()
  }, [auth.user?.access_token, reads, reloadWebSources, listRead, listFailed])

  // Explicit maps refresh (after an ownership transfer, where a row may leave the Owned bucket — a
  // local patch can't express the bucket change, so we refetch). The lazy first-load effect below
  // still handles the initial population.
  const reloadMaps = useCallback(() => {
    const token = auth.user?.access_token
    if (!token) return
    const counts = reads.maps.begin()
    fetchMyWebMaps(token)
      .then((m) => { if (counts()) { setMyMaps(m); listRead('maps') } })
      .catch((e) => { if (counts()) listFailed('maps', e) })
  }, [auth.user?.access_token, reads, listRead, listFailed])

  const reloadRasters = useCallback(() => {
    const token = auth.user?.access_token
    if (!token) return
    const counts = reads.rasters.begin()
    fetchMyRasters(token)
      .then((r) => { if (counts()) { setMyRasters(r); listRead('rasters') } })
      .catch((e) => { if (counts()) listFailed('rasters', e) })
  }, [auth.user?.access_token, reads, listRead, listFailed])

  const reloadRefs = useCallback(() => {
    const token = auth.user?.access_token
    if (!token) return
    const counts = reads.refs.begin()
    fetchMyExternalRefs(token)
      .then((r) => { if (counts()) { setMyRefs(r); listRead('refs') } })
      .catch((e) => { if (counts()) listFailed('refs', e) })
  }, [auth.user?.access_token, reads, listRead, listFailed])

  const reloadProjects = useCallback(() => {
    const token = auth.user?.access_token
    if (!token) return
    const counts = reads.projects.begin()
    fetchMyFieldProjects(token)
      .then((p) => { if (counts()) { setMyProjects(p); listRead('projects') } })
      .catch((e) => { if (counts()) listFailed('projects', e) })
  }, [auth.user?.access_token, reads, listRead, listFailed])

  useEffect(() => {
    reloadLayers()
  }, [reloadLayers])

  // Load rasters lazily the first time the Rasters facet is opened.
  useEffect(() => {
    if (mode === 'rasters' && myRasters === null) reloadRasters()
  }, [mode, myRasters, reloadRasters])

  // Load references lazily the first time the References facet is opened.
  useEffect(() => {
    if (mode === 'refs' && myRefs === null) reloadRefs()
  }, [mode, myRefs, reloadRefs])

  // Load field projects lazily the first time the Field projects facet is opened.
  useEffect(() => {
    if (mode === 'projects' && myProjects === null) reloadProjects()
  }, [mode, myProjects, reloadProjects])

  // Load saved maps lazily the first time the Maps facet is opened.
  useEffect(() => {
    if (mode === 'maps' && myMaps === null) reloadMaps()
  }, [mode, myMaps, reloadMaps])

  // Manage/Delete are shown on EVERY row (parity). Permission is checked on interaction: a caller
  // who can't manage gets a notice instead of the dialog/delete; the server re-enforces regardless.
  // Name the owner when we know them (Talus 26), so the user knows whom to ask; fall back to
  // admin-only wording when no owner resolves (nobody to name).
  const { confirm, confirmDialog } = useConfirm()

  const NO_MANAGE = (noun: string, ownerName?: string | null) =>
    ownerName
      ? `You don’t have permission to manage this ${noun} — only its owner ${ownerName} or an administrator can.`
      : `You don’t have permission to manage this ${noun} — only an administrator can.`
  const NO_DELETE = (noun: string, ownerName?: string | null) =>
    ownerName
      ? `You don’t have permission to delete this ${noun} — only its owner ${ownerName} or an administrator can.`
      : `You don’t have permission to delete this ${noun} — only an administrator can.`

  function openManageMap(m: WebMapSummary, canManage: boolean): void {
    if (canManage) {
      setNotice(null)
      setManagingMap(m)
    } else setNotice(NO_MANAGE('map', m.ownerName))
  }

  function openManageLayer(l: MyLayer): void {
    if (l.canManage) {
      setNotice(null)
      setManageIntent({})
      setManagingLayer(l)
    } else setNotice(NO_MANAGE('layer', l.ownerName))
  }

  async function deleteMap(m: WebMapSummary, canManage: boolean): Promise<void> {
    if (!canManage) return setNotice(NO_DELETE('map', m.ownerName))
    const token = auth.user?.access_token
    if (!token) return
    confirm({
      title: `Delete “${m.title}”?`,
      consequence:
        'The map and the way it’s shared are removed. The layers it showed are untouched — but the map itself can’t be brought back.',
      confirmLabel: 'Delete map',
      onConfirm: async () => {
        setNotice(null)
        try {
          await deleteWebMap(m.id, token)
          setMyMaps((prev) =>
            prev ? { owned: prev.owned.filter((x) => x.id !== m.id), shared: prev.shared.filter((x) => x.id !== m.id) } : prev,
          )
          changedHere('maps')
        } catch (e) {
          // A delete rejection (e.g. 409 delete-protected) leaves the list intact and explains via the
          // notice, so the user can open Manage and turn protection off.
          setNotice(e instanceof ApiError ? e.message : String(e))
        }
      },
    })
  }

  // When delete protection is toggled inside a Manage dialog, patch the matching row's local state
  // so its padlock updates live (no reload). The dialog's PUT is the source of truth; this mirrors it.
  function onLayerProtectionChange(id: string, val: boolean): void {
    setLayers((prev) => prev?.map((l) => (l.id === id ? { ...l, deleteProtected: val } : l)) ?? prev)
    changedHere('layers')
  }
  function onMapProtectionChange(id: string, val: boolean): void {
    setMyMaps((prev) =>
      prev
        ? {
            owned: prev.owned.map((m) => (m.id === id ? { ...m, deleteProtected: val } : m)),
            shared: prev.shared.map((m) => (m.id === id ? { ...m, deleteProtected: val } : m)),
          }
        : prev,
    )
    changedHere('maps')
  }

  // When sharing is changed inside a Manage dialog, patch the matching row's shareLevel so its
  // badge updates live (no reload) — the same live-mirror seam as the delete-protection padlock.
  function onLayerSharesChange(id: string, level: ShareLevel | null): void {
    setLayers((prev) => prev?.map((l) => (l.id === id ? { ...l, shareLevel: level } : l)) ?? prev)
    changedHere('layers')
  }
  function onMapSharesChange(id: string, level: ShareLevel): void {
    // Both buckets: an administrator manages maps that are somebody else's too.
    setMyMaps((prev) =>
      prev
        ? {
            owned: prev.owned.map((m) => (m.id === id ? { ...m, shareLevel: level } : m)),
            shared: prev.shared.map((m) => (m.id === id ? { ...m, shareLevel: level } : m)),
          }
        : prev,
    )
    changedHere('maps')
  }

  // Patch a raster row's share badge live after its sharing changed (both buckets, as above).
  function onRasterSharesChange(id: string, level: ShareLevel | null): void {
    setMyRasters((prev) =>
      prev
        ? {
            owned: prev.owned.map((r) => (r.id === id ? { ...r, shareLevel: level } : r)),
            shared: prev.shared.map((r) => (r.id === id ? { ...r, shareLevel: level } : r)),
          }
        : prev,
    )
    changedHere('rasters')
  }

  // Mirror a raster's delete-protection flip to its row's padlock (both buckets — an admin manages
  // shared rasters too).
  function onRasterProtectionChange(id: string, val: boolean): void {
    setMyRasters((prev) =>
      prev
        ? {
            owned: prev.owned.map((r) => (r.id === id ? { ...r, deleteProtected: val } : r)),
            shared: prev.shared.map((r) => (r.id === id ? { ...r, deleteProtected: val } : r)),
          }
        : prev,
    )
    changedHere('rasters')
  }

  // Where-used delete warning (decision-where-used.md §4.3): a soft warn-and-confirm when web maps
  // reference the item — never a block, and best-effort (a failed usage fetch degrades to the plain
  // confirm; the server-side hard blocks for view/geocoder deps still land after confirm as today).
  // The §3.1 disclaimer rides along because the map list is viewer-filtered.
  async function mapUsageWarning(
    label: string,
    load: () => Promise<{ webMaps: UsageRef[] }>,
  ): Promise<string[]> {
    try {
      const { webMaps } = await load()
      if (webMaps.length === 0) return []
      const titles = webMaps.slice(0, 5).map((m) => `“${m.title}”`).join(', ')
      const more = webMaps.length > 5 ? ` and ${webMaps.length - 5} more` : ''
      return [
        `“${label}” is used by ${webMaps.length} map${webMaps.length === 1 ? '' : 's'} you can view: ` +
          `${titles}${more}. Deleting it will break those maps.`,
        USAGE_DISCLAIMER,
      ]
    } catch {
      return [] // warning is informational — its absence must never stop a legitimate delete
    }
  }

  /** The where-used warning as the confirm dialog's body — above the consequence callout. */
  function usageBody(warn: string[]): ReactNode {
    if (warn.length === 0) return undefined
    return warn.map((line, i) => (
      <p className="modal__muted" key={i}>
        {line}
      </p>
    ))
  }

  async function deleteLayerRow(l: MyLayer): Promise<void> {
    if (!l.canManage) return setNotice(NO_DELETE('layer', l.ownerName))
    const token = auth.user?.access_token
    if (!token) return
    const label = l.displayName ?? l.id
    // Talus 38 — a view layer is removed via its own endpoint (DROP VIEW + deregister); it carries no
    // feature data of its own, so the confirm copy differs and DELETE /layers/{id} would 409 ("built-in").
    const isView = l.renderMode === 'features'
    const warn = await mapUsageWarning(label, () => fetchLayerUsage(l.id, token))
    confirm({
      title: isView ? `Delete the view “${label}”?` : `Delete “${label}”?`,
      body: usageBody(warn),
      consequence: isView
        ? 'The view and its sharing are removed. The source layer and every row in it are untouched.'
        : 'The layer is released and its data is wiped. This can’t be undone.',
      confirmLabel: isView ? 'Delete view' : 'Delete layer',
      onConfirm: async () => {
        setNotice(null)
        try {
          // For a built-in (non-slot) layer the server returns a clear 409; surfaced via the notice.
          if (isView) await deleteLayerView(l.id, token)
          else await deleteLayer(l.id, token)
          setLayers((prev) => prev?.filter((x) => x.id !== l.id) ?? prev)
          changedHere('layers')
        } catch (e) {
          setNotice(e instanceof ApiError ? e.message : String(e))
        }
      },
    })
  }

  // Layers vs Tables share one /me/layers fetch, partitioned by geomType: a standalone non-spatial table
  // (decision-nonspatial-tables.md) is a geometry-less layer (geomType==='none'). The Layers tab excludes
  // tables; the Tables tab shows only them. Same scope/favorites/share/sort filters for both.
  const visible = useMemo(
    () =>
      filterAndSort(
        (layers ?? []).filter((l) => inScope(l, scope) && l.geomType !== 'none'),
        favoritesOnly, shareFilter, sortDesc, q, (l) => l.displayName ?? l.id,
      ),
    [layers, scope, favoritesOnly, shareFilter, sortDesc, q],
  )
  const visibleTables = useMemo(
    () =>
      filterAndSort(
        (layers ?? []).filter((l) => inScope(l, scope) && l.geomType === 'none'),
        favoritesOnly, shareFilter, sortDesc, q, (l) => l.displayName ?? l.id,
      ),
    [layers, scope, favoritesOnly, shareFilter, sortDesc, q],
  )

  /** Star/unstar a layer. Optimistic: flip local state first, then PUT/DELETE; on failure
   * revert so the star always reflects the server. The star is a sibling button (not nested
   * in the navigate button), so a click here never opens the layer. */
  async function toggleFavorite(layer: MyLayer): Promise<void> {
    const token = auth.user?.access_token
    if (!token) return
    const next = !layer.favorite
    const setFav = (val: boolean): void =>
      setLayers((prev) => prev?.map((l) => (l.id === layer.id ? { ...l, favorite: val } : l)) ?? prev)
    setFav(next)
    try {
      await (next ? addFavorite('layer', layer.id, token) : removeFavorite('layer', layer.id, token))
      setFav(next) // again: a read begun before it may have answered meanwhile
      changedHere('layers')
    } catch (e) {
      setFav(!next)
      console.error('favorite toggle failed', e)
    }
  }

  /* Map favorite toggle — same optimistic pattern, flipping the flag in both web-map buckets. */
  async function toggleMapFavorite(map: WebMapSummary): Promise<void> {
    const token = auth.user?.access_token
    if (!token) return
    const next = !map.favorite
    const setFav = (val: boolean) => (mm: MyWebMaps | null) =>
      mm
        ? {
            owned: mm.owned.map((m) => (m.id === map.id ? { ...m, favorite: val } : m)),
            shared: mm.shared.map((m) => (m.id === map.id ? { ...m, favorite: val } : m)),
          }
        : mm
    setMyMaps((prev) => setFav(next)(prev))
    try {
      await (next ? addFavorite('web_map', map.id, token) : removeFavorite('web_map', map.id, token))
      setMyMaps((prev) => setFav(next)(prev))
      changedHere('maps')
    } catch (e) {
      setMyMaps((prev) => setFav(!next)(prev))
      console.error('map favorite toggle failed', e)
    }
  }

  /* Raster favorite toggle — same optimistic pattern across both raster buckets. */
  async function toggleRasterFavorite(raster: RasterSummary): Promise<void> {
    const token = auth.user?.access_token
    if (!token) return
    const next = !raster.favorite
    const setFav = (val: boolean) => (rr: MyRasters | null) =>
      rr
        ? {
            owned: rr.owned.map((r) => (r.id === raster.id ? { ...r, favorite: val } : r)),
            shared: rr.shared.map((r) => (r.id === raster.id ? { ...r, favorite: val } : r)),
          }
        : rr
    setMyRasters((prev) => setFav(next)(prev))
    try {
      await (next ? addFavorite('raster', raster.id, token) : removeFavorite('raster', raster.id, token))
      setMyRasters((prev) => setFav(next)(prev))
      changedHere('rasters')
    } catch (e) {
      setMyRasters((prev) => setFav(!next)(prev))
      console.error('raster favorite toggle failed', e)
    }
  }

  /* Reference favorite toggle — same optimistic pattern over the flat refs list. */
  async function toggleRefFavorite(ref: ExternalRefSummary): Promise<void> {
    const token = auth.user?.access_token
    if (!token) return
    const next = !ref.favorite
    const setFav = (val: boolean): void =>
      setMyRefs((prev) => prev?.map((r) => (r.id === ref.id ? { ...r, favorite: val } : r)) ?? prev)
    setFav(next)
    try {
      await (next ? addFavorite('external', ref.id, token) : removeFavorite('external', ref.id, token))
      setFav(next)
      changedHere('refs')
    } catch (e) {
      setFav(!next)
      console.error('reference favorite toggle failed', e)
    }
  }

  // Live-mirror seams for the References Manage dialog (badge + row fields), mirroring layers.
  function onRefSharesChange(id: string, level: ShareLevel): void {
    setMyRefs((prev) => prev?.map((r) => (r.id === id ? { ...r, shareLevel: level } : r)) ?? prev)
    changedHere('refs')
  }
  function onRefUpdated(updated: ExternalRef): void {
    setMyRefs((prev) => withRefUpdate(prev, updated))
    changedHere('refs')
  }

  async function deleteRefRow(ref: ExternalRefSummary): Promise<void> {
    if (!ref.canManage) return setNotice(NO_DELETE('reference', ref.ownerName))
    const token = auth.user?.access_token
    if (!token) return
    // Plain delete (fork §3.3): maps that reference this item keep rendering from their snapshot,
    // so the confirm copy says exactly that (better than AGO's break-on-delete).
    confirm({
      title: `Delete the reference “${ref.title}”?`,
      consequence:
        'Maps that already added it keep working — they remember the service URL. It just disappears from the catalog, and adding it again means re-entering the URL.',
      confirmLabel: 'Delete reference',
      onConfirm: async () => {
        setNotice(null)
        try {
          await deleteExternalRef(ref.id, token)
          setMyRefs((prev) => prev?.filter((x) => x.id !== ref.id) ?? prev)
          changedHere('refs')
        } catch (e) {
          setNotice(e instanceof ApiError ? e.message : String(e))
        }
      },
    })
  }

  async function deleteRasterRow(r: RasterSummary, canManage: boolean): Promise<void> {
    if (!canManage) return setNotice(NO_DELETE('raster', r.ownerName))
    const token = auth.user?.access_token
    if (!token) return
    const warn = await mapUsageWarning(r.title, () => fetchRasterUsage(r.id, token))
    confirm({
      title: `Delete “${r.title}”?`,
      body: usageBody(warn),
      consequence: 'The raster and its files are removed from the server. This can’t be undone.',
      confirmLabel: 'Delete raster',
      onConfirm: async () => {
        setNotice(null)
        try {
          await deleteRaster(r.id, token)
          setMyRasters((prev) =>
            prev
              ? { owned: prev.owned.filter((x) => x.id !== r.id), shared: prev.shared.filter((x) => x.id !== r.id) }
              : prev,
          )
          changedHere('rasters')
        } catch (e) {
          setNotice(e instanceof ApiError ? e.message : String(e))
        }
      },
    })
  }

  /* Field-project favorite toggle — same optimistic pattern across both buckets. */
  async function toggleProjectFavorite(project: FieldProjectSummary): Promise<void> {
    const token = auth.user?.access_token
    if (!token) return
    const next = !project.favorite
    const setFav = (val: boolean) => (pp: MyFieldProjects | null) =>
      pp
        ? {
            owned: pp.owned.map((p) => (p.id === project.id ? { ...p, favorite: val } : p)),
            shared: pp.shared.map((p) => (p.id === project.id ? { ...p, favorite: val } : p)),
          }
        : pp
    setMyProjects((prev) => setFav(next)(prev))
    try {
      await (next
        ? addFavorite('field_project', project.id, token)
        : removeFavorite('field_project', project.id, token))
      setMyProjects((prev) => setFav(next)(prev))
      changedHere('projects')
    } catch (e) {
      setMyProjects((prev) => setFav(!next)(prev))
      console.error('field project favorite toggle failed', e)
    }
  }

  // Live-mirror seams for the Field-project Manage dialog (badge + padlock), mirroring rasters.
  function onProjectSharesChange(id: string, level: ShareLevel): void {
    setMyProjects((prev) =>
      prev
        ? {
            owned: prev.owned.map((p) => (p.id === id ? { ...p, shareLevel: level } : p)),
            shared: prev.shared.map((p) => (p.id === id ? { ...p, shareLevel: level } : p)),
          }
        : prev,
    )
    changedHere('projects')
  }
  function onProjectProtectionChange(id: string, value: boolean): void {
    setMyProjects((prev) =>
      prev
        ? {
            owned: prev.owned.map((p) => (p.id === id ? { ...p, deleteProtected: value } : p)),
            shared: prev.shared.map((p) => (p.id === id ? { ...p, deleteProtected: value } : p)),
          }
        : prev,
    )
    changedHere('projects')
  }

  async function deleteProjectRow(p: FieldProjectSummary, canManage: boolean): Promise<void> {
    if (!canManage) return setNotice(NO_DELETE('field project', p.ownerName))
    const token = auth.user?.access_token
    if (!token) return
    confirm({
      title: `Delete “${p.title}”?`,
      consequence:
        'Crews can no longer import it — copies already on phones keep working, and their edits still sync. This can’t be undone.',
      confirmLabel: 'Delete field project',
      onConfirm: async () => {
        setNotice(null)
        try {
          await deleteFieldProject(p.id, token)
          setMyProjects((prev) =>
            prev
              ? { owned: prev.owned.filter((x) => x.id !== p.id), shared: prev.shared.filter((x) => x.id !== p.id) }
              : prev,
          )
          changedHere('projects')
        } catch (e) {
          setNotice(e instanceof ApiError ? e.message : String(e))
        }
      },
    })
  }

  // The Layers/Tables branch is shared; only the list + labels differ (tables = geometry-less layers).
  const tablesMode = mode === 'tables'
  const layerList = tablesMode ? visibleTables : visible

  // The list behind the open tab (none for Data sources and the Talus+ tabs, which read their own).
  const tabList: CatalogList | null =
    mode === 'layers' || mode === 'tables' ? 'layers'
      : mode === 'maps' || mode === 'rasters' || mode === 'refs' || mode === 'projects' ? mode : null
  const held: Record<CatalogList, unknown> = {
    layers, maps: myMaps, rasters: myRasters, refs: myRefs, projects: myProjects,
  }
  const staleWhy = tabList !== null && held[tabList] !== null ? listErrors[tabList] : undefined

  /** Read a list again. The old failure goes at once, so pressing the button is seen to do something. */
  function retryList(list: CatalogList): void {
    if (!auth.user?.access_token) return
    listRead(list)
    readList(list)
  }

  /** After a change made on this screen: a read that began before it would undo it here, so read once more. */
  function changedHere(list: CatalogList): void {
    if (reads[list].waiting) readList(list)
  }

  function readList(list: CatalogList): void {
    if (list === 'layers') reloadLayers()
    else if (list === 'maps') reloadMaps()
    else if (list === 'rasters') reloadRasters()
    else if (list === 'refs') reloadRefs()
    else reloadProjects()
  }

  /** The bar above a tab's list. The search, the star filter, the sharing filter and the sort are one
   *  set for every tab (uniform ideas); whose items is each tab's own, like its actions. */
  const toolbar = (tabScope: Scope, onScope: (s: Scope) => void, scopeLabel: string, actions: ReactNode): ReactNode => (
    <CatalogToolbar
      search={search}
      onSearch={setSearch}
      scope={tabScope}
      onScope={onScope}
      scopeLabel={scopeLabel}
      favoritesOnly={favoritesOnly}
      onFavoritesOnly={setFavoritesOnly}
      shareFilter={shareFilter}
      onShareFilter={setShareFilter}
      sortDesc={sortDesc}
      onSortDesc={setSortDesc}
      actions={actions}
    />
  )

  /** In place of a list never read: that it is loading, or that it could not be loaded. */
  const unread = (list: CatalogList, loading: string): ReactNode =>
    listErrors[list] === undefined ? (
      <p className="signs__empty">{loading}</p>
    ) : (
      <ReadFailed what="This list" why={listErrors[list]} onRetry={() => retryList(list)} />
    )

  // No dialog is lost here: none is drawn until the layers have been read once.
  if (!layers) return unread('layers', 'Loading catalog…')

  if (layerId) {
    const selected = layers.find((l) => l.id === layerId)
    // A layer just made is missing from a list that could not be refreshed; that is not "unavailable".
    if (!selected && listErrors.layers !== undefined) {
      return <ReadFailed what="The list of layers" why={listErrors.layers} onRetry={() => retryList('layers')} />
    }
    // Nor is a layer whose list is still on its way: one just made shows here before it is in the list.
    if (!selected && layersAsked) return <p className="signs__empty">Loading the layer…</p>
    if (!selected) return <p className="signs__empty">That layer isn’t available to you.</p>
    return <LayerDataView layer={selected} onBack={() => navigate('/catalog')} />
  }

  return (
    <div className="catalog">
      <PageHeader eyebrow="Content" title="Catalog" />

      {notice && (
        <div className="catalog__notice" role="alert">
          <span>{notice}</span>
          <CloseButton onClick={() => setNotice(null)} label="Dismiss" className="catalog__notice-close" />
        </div>
      )}

      {staleWhy !== undefined && tabList !== null && (
        <ReadFailed what="This list" why={staleWhy} stale onRetry={() => retryList(tabList)} />
      )}

      {/* Item-type facet: Layers | Tables (non-spatial) | Maps | [Dashboards | Stories | Reports — Talus+]
          | Rasters | References | Databases | Field projects. */}
      <div className="catalog__segmented catalog__types" role="group" aria-label="Item type">
        {(
          [
            { key: 'layers', label: 'Layers' },
            { key: 'tables', label: 'Tables' },
            { key: 'maps', label: 'Maps' },
            ...paidFacets.map((f) => ({ key: f.key, label: f.label })),
            { key: 'rasters', label: 'Rasters' },
            { key: 'refs', label: 'References' },
            ...(isPublisher ? [{ key: 'databases', label: 'Data sources' }] : []),
            { key: 'projects', label: 'Field projects' },
          ] as { key: string; label: string }[]
        ).map((m) => (
          <button
            key={m.key}
            type="button"
            className={`catalog__seg${mode === m.key ? ' catalog__seg--active' : ''}`}
            aria-pressed={mode === m.key}
            onClick={() => setMode(m.key)}
          >
            {m.label}
          </button>
        ))}
      </div>

      {paidFacet !== null ? (
        paidFacet.element
      ) : mode === 'dashboards' || mode === 'stories' || mode === 'reports' ? (
        /* A deep link to a Talus+ facet while its entitlement probe is still in flight (or unlicensed). */
        <div className="catalog__paid-facet" />
      ) : mode === 'databases' ? (
        <DatabaseSourcesView scope="mine" embedded onWebSourcesChanged={reloadWebSources} />
      ) : mode === 'layers' || mode === 'tables' ? (
        <>
          {toolbar(scope, setScope, 'Scope', isPublisher && (
            tablesMode ? (
              <button type="button" className="btn btn--sm btn--primary" onClick={() => setNewLayer({ kind: 'table', pastKind: true })}>
                <Plus size={14} aria-hidden="true" />
                New table
              </button>
            ) : (
              <>
                {/* Everything brought in from outside is behind the one Import; everything made here behind New layer. */}
                <button type="button" className="btn btn--sm" onClick={() => setImportAt({ source: 'file', pastSource: false })}>
                  Import
                </button>
                <button type="button" className="btn btn--sm btn--primary" onClick={() => setNewLayer({ kind: 'blank', pastKind: false })}>
                  <Plus size={14} aria-hidden="true" />
                  New layer
                </button>
              </>
            )
          ))}

          {layerList.length === 0 ? (
            emptyList(
                q ? searchEmptyMessage(tablesMode ? 'tables' : 'layers', search.trim()) : tablesMode ? 'No tables yet. Use New table to create a standalone non-spatial table.' : emptyMessage(scope, favoritesOnly, shareFilter, isPublisher),
                isPublisher && (tablesMode ? <button type="button" className="btn" onClick={() => setNewLayer({ kind: 'table', pastKind: true })}>New table</button> : <button type="button" className="btn" onClick={() => setImportAt({ source: 'file', pastSource: false })}>Import</button>),
              )
          ) : (
            <ul className="catalog__list">
              {layerList.map((l) => {
                const isView = l.renderMode === 'features'
                // Lineage: "View of <source>" when the source is known (the caller can also view it).
                const lineage = isView && l.sourceName ? `View of ${l.sourceName} · ` : isView ? 'View · ' : ''
                const kept = webSources.get(l.id)
                const keptBadge = kept ? cardBadge(kept) : null
                return (
                  <CatalogRow
                    key={l.id}
                    icon={<LayerTypeIcon featureCount={l.featureCount} geomType={l.geomType} />}
                    name={l.displayName ?? l.id}
                    tag={
                      isView ? <span className="catalog__viewtag">View</span>
                        : kept && keptBadge ? (
                          <span
                            className={`catalog__viewtag${keptBadge.tone === 'warn' ? ' catalog__viewtag--warn' : ''}`}
                            title={`Kept up to date from ${kept.host}${kept.lastError ? `: ${kept.lastError}` : ''}`}
                          >
                            {keptBadge.text}
                          </span>
                        ) : undefined
                    }
                    shareLevel={l.shareLevel}
                    owner={l.ownerName}
                    meta={`${lineage}Updated ${new Date(l.updated_at).toLocaleDateString()}`}
                    noun="layer"
                    favorite={l.favorite}
                    deleteProtected={l.deleteProtected}
                    onOpen={() => navigate(`/catalog/${l.id}`)}
                    onToggleFavorite={() => toggleFavorite(l)}
                    onUseIn={() => setUseInLayer(l)}
                    onManage={() => openManageLayer(l)}
                    onDelete={() => void deleteLayerRow(l)}
                  />
                )
              })}
            </ul>
          )}
        </>
      ) : mode === 'maps' ? (
        myMaps === null ? (
          unread('maps', 'Loading maps…')
        ) : (
        (() => {
          const ownedIds = new Set(myMaps.owned.map((m) => m.id))
          // shared excludes owned server-side, so owned ∪ shared is disjoint.
          const basePool =
            mapScope === 'owned'
              ? myMaps.owned
              : mapScope === 'shared'
                ? // genuine shares only; an admin's shared bucket also holds admin-override-only maps
                  // (sharedWithMe:false) which belong in "All", not "Shared with me".
                  myMaps.shared.filter((m) => m.sharedWithMe ?? true)
                : [...myMaps.owned, ...myMaps.shared]
          const pool = filterAndSort(basePool, favoritesOnly, shareFilter, sortDesc, q, (m) => m.title)
          return (
            <>
              {toolbar(mapScope, setMapScope, 'Map scope', isPublisher && (
                <>
                  {/* A web map from ArcGIS becomes a map here, so its way in is on this tab too. */}
                  <button type="button" className="btn btn--sm" onClick={() => setImportAt({ source: 'webmap', pastSource: false })}>
                    Import
                  </button>
                  <button type="button" className="btn btn--sm btn--primary" onClick={() => navigate('/map')}>
                    <Plus size={14} aria-hidden="true" />
                    New map
                  </button>
                </>
              ))}

              {pool.length === 0 ? (
                emptyList(
                q ? searchEmptyMessage('maps', search.trim()) : mapEmptyMessage(mapScope, favoritesOnly, shareFilter),
                isPublisher && <button type="button" className="btn" onClick={() => navigate('/map')}>New map</button>,
              )
              ) : (
                <ul className="catalog__list">
                  {pool.map((m) => {
                    // Owned maps are always manageable by their owner; a shared map only by an admin
                    // (owner-or-admin). Used only to decide act-vs-notice on Manage/Delete — the
                    // buttons themselves are always shown (parity); the server re-enforces regardless.
                    const canManage = ownedIds.has(m.id) || isAdmin
                    return (
                      <CatalogRow
                        key={m.id}
                        icon={<MapIcon className="catalog__type-icon" />}
                        name={m.title}
                        shareLevel={m.shareLevel}
                        owner={m.ownerName}
                        meta={`Updated ${new Date(m.updated_at).toLocaleDateString()}`}
                        noun="map"
                        favorite={!!m.favorite}
                        deleteProtected={!!m.deleteProtected}
                        onOpen={() => navigate(`/map/${m.id}`)}
                        onToggleFavorite={() => toggleMapFavorite(m)}
                        onManage={() => openManageMap(m, canManage)}
                        onDelete={() => void deleteMap(m, canManage)}
                      />
                    )
                  })}
                </ul>
              )}
            </>
          )
        })()
        )
      ) : mode === 'refs' ? (
        myRefs === null ? (
          unread('refs', 'Loading references…')
        ) : (
          (() => {
            const basePool = myRefs.filter((r) =>
              refScope === 'owned' ? r.owner : refScope === 'shared' ? r.sharedWithMe : true,
            )
            const pool = filterAndSort(basePool, favoritesOnly, shareFilter, sortDesc, q, (r) => r.title)
            return (
              <>
                {toolbar(refScope, setRefScope, 'Reference scope', isPublisher && (
                  <button type="button" className="btn btn--sm btn--primary" onClick={() => setCreateRefOpen(true)}>
                    <Plus size={14} aria-hidden="true" />
                    New reference
                  </button>
                ))}

                {pool.length === 0 ? (
                  emptyList(
                q ? searchEmptyMessage('references', search.trim()) : refEmptyMessage(refScope, favoritesOnly, shareFilter),
                isPublisher && <button type="button" className="btn" onClick={() => setCreateRefOpen(true)}>New reference</button>,
              )
                ) : (
                  <ul className="catalog__list">
                    {pool.map((r) => (
                      <CatalogRow
                        key={r.id}
                        icon={
                          <span style={{ color: r.color ?? undefined }}>
                            <ReferenceIcon
                              externalKind={r.externalKind}
                              geomType={r.geometryType}
                              className="catalog__type-icon"
                            />
                          </span>
                        }
                        name={r.title}
                        shareLevel={r.shareLevel}
                        owner={r.ownerName}
                        meta={`${EXT_KIND_LABEL[r.externalKind]} · Updated ${new Date(r.updated_at).toLocaleDateString()}`}
                        noun="reference"
                        favorite={r.favorite}
                        deleteProtected={false}
                        onOpen={() => {
                          if (r.canManage) {
                            setNotice(null)
                            setManagingRef(r)
                          } else {
                            setNotice(
                              'A reference has no data view of its own — add it to a map with Add layers.',
                            )
                          }
                        }}
                        onToggleFavorite={() => void toggleRefFavorite(r)}
                        onManage={() => {
                          if (r.canManage) {
                            setNotice(null)
                            setManagingRef(r)
                          } else setNotice(NO_MANAGE('reference', r.ownerName))
                        }}
                        onDelete={() => void deleteRefRow(r)}
                      />
                    ))}
                  </ul>
                )}
              </>
            )
          })()
        )
      ) : mode === 'projects' ? (
        myProjects === null ? (
          unread('projects', 'Loading field projects…')
        ) : (
          (() => {
            const ownedIds = new Set(myProjects.owned.map((p) => p.id))
            const basePool =
              projectScope === 'owned'
                ? myProjects.owned
                : projectScope === 'shared'
                  ? myProjects.shared
                  : [...myProjects.owned, ...myProjects.shared]
            const pool = filterAndSort(basePool, favoritesOnly, shareFilter, sortDesc, q, (p) => p.title)
            return (
              <>
                {toolbar(projectScope, setProjectScope, 'Field project scope', isPublisher && (
                  <button type="button" className="btn btn--sm btn--primary" onClick={() => setUploadProjectOpen(true)}>
                    Upload field project
                  </button>
                ))}

                {pool.length === 0 ? (
                  emptyList(
                q ? searchEmptyMessage('field projects', search.trim()) : projectEmptyMessage(projectScope, favoritesOnly, shareFilter),
                isPublisher && <button type="button" className="btn" onClick={() => setUploadProjectOpen(true)}>Upload field project</button>,
              )
                ) : (
                  <ul className="catalog__list">
                    {pool.map((p) => {
                      // Owned projects are manageable by their owner; a shared one only by an admin.
                      const canManage = ownedIds.has(p.id) || isAdmin
                      return (
                        <CatalogRow
                          key={p.id}
                          icon={<FieldProjectIcon className="catalog__type-icon" />}
                          name={p.title}
                          shareLevel={p.shareLevel}
                          owner={p.ownerName}
                          meta={`Updated ${new Date(p.updated_at).toLocaleDateString()} · ${(p.sizeBytes / (1024 * 1024)).toFixed(1)} MB${typeof p.layerCount === 'number' ? ` · ${p.layerCount} layer${p.layerCount === 1 ? '' : 's'}` : ''}${(p.warnings?.length ?? 0) > 0 ? ' · ⚠ check Manage' : ''}`}
                          noun="field project"
                          favorite={!!p.favorite}
                          deleteProtected={!!p.deleteProtected}
                          // The F7 affordance: opening a field project offers the Import URL +
                          // crew workflow — never a viewer (it's a phone artifact).
                          onOpen={() => setImportProject(p)}
                          onToggleFavorite={() => toggleProjectFavorite(p)}
                          onManage={() => {
                            if (canManage) {
                              setNotice(null)
                              setManagingProject(p)
                            } else setNotice(NO_MANAGE('field project', p.ownerName))
                          }}
                          onDelete={() => void deleteProjectRow(p, canManage)}
                        />
                      )
                    })}
                  </ul>
                )}
              </>
            )
          })()
        )
      ) : myRasters === null ? (
        unread('rasters', 'Loading rasters…')
      ) : (
        (() => {
          const ownedIds = new Set(myRasters.owned.map((r) => r.id))
          const basePool =
            rasterScope === 'owned'
              ? myRasters.owned
              : rasterScope === 'shared'
                ? // rasters shared with the caller only; an administrator's shared bucket also holds
                  // the rasters they see as an administrator, which belong in "All"
                  myRasters.shared.filter((r) => r.sharedWithMe ?? true)
                : [...myRasters.owned, ...myRasters.shared]
          const pool = filterAndSort(basePool, favoritesOnly, shareFilter, sortDesc, q, (r) => r.title)
          return (
            <>
              {toolbar(rasterScope, setRasterScope, 'Raster scope', isPublisher && (
                <button type="button" className="btn btn--sm btn--primary" onClick={() => setUploadOpen(true)}>
                  Upload raster
                </button>
              ))}

              {pool.length === 0 ? (
                emptyList(
                q ? searchEmptyMessage('rasters', search.trim()) : rasterEmptyMessage(rasterScope, favoritesOnly, shareFilter),
                isPublisher && <button type="button" className="btn" onClick={() => setUploadOpen(true)}>Upload raster</button>,
              )
              ) : (
                <ul className="catalog__list">
                  {pool.map((r) => {
                    // Owned rasters are manageable by their owner; a shared one only by an admin.
                    const canManage = ownedIds.has(r.id) || isAdmin
                    return (
                      <CatalogRow
                        key={r.id}
                        icon={
                          <RasterThumb
                            id={r.id}
                            hasThumbnail={r.hasThumbnail}
                            token={auth.user?.access_token}
                            className="catalog__type-icon"
                          />
                        }
                        name={r.title}
                        shareLevel={r.shareLevel}
                        owner={r.ownerName}
                        meta={`Updated ${new Date(r.updated_at).toLocaleDateString()}`}
                        noun="raster"
                        favorite={!!r.favorite}
                        deleteProtected={!!r.deleteProtected}
                        onOpen={() => navigate(`/map?raster=${r.id}`)}
                        onToggleFavorite={() => toggleRasterFavorite(r)}
                        onUseIn={() => setUseInRaster(r)}
                        onManage={() => {
                          if (canManage) {
                            setNotice(null)
                            setManagingRaster(r)
                          } else setNotice(NO_MANAGE('raster', r.ownerName))
                        }}
                        onDelete={() => void deleteRasterRow(r, canManage)}
                      />
                    )
                  })}
                </ul>
              )}
            </>
          )
        })()
      )}

      <CreateLayerWizard
        open={newLayer !== null}
        initialKind={newLayer?.kind}
        pastKind={newLayer?.pastKind}
        // Read again on every close: a task layer can have been made without the wizard finishing.
        onClose={() => { setNewLayer(null); reloadLayers() }}
        // The list is read again by the close that follows. A task layer opens on its own page, where
        // its tasks are added; the others stay in the list.
        onCreated={(id, _ingest, kind) => {
          if (kind === 'tasks') navigate(`/catalog/${id}`)
        }}
        accessToken={auth.user?.access_token ?? ''}
      />

      <UploadRasterDialog
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onUploaded={() => reloadRasters()}
        accessToken={auth.user?.access_token ?? ''}
      />

      <ImportWizard
        open={importAt !== null}
        initialSource={importAt?.source}
        pastSource={importAt?.pastSource}
        // Whatever was brought in, the lists it can have changed are read again: a web map makes a map,
        // and copies of its layers; the rest make layers.
        onClose={() => { setImportAt(null); reloadLayers(); reloadMaps() }}
        onOpenLayer={(id) => { setImportAt(null); reloadLayers(); navigate(`/catalog/${id}`) }}
        onOpenMap={(id) => { setImportAt(null); navigate(`/map/${id}`) }}
        // Stay on the catalog, on the tab that lists layers, where the fresh layer sorts to the top:
        // Import may have been opened from the Maps tab.
        onImported={() => { setMode('layers'); reloadLayers() }}
        // Every layer read, by name: the Catalog's search and filters are behind the wizard, and a list
        // narrowed by them would say nothing of why a layer is missing from it.
        appendTargets={(layers ?? [])
          .filter((l) => l.renderMode !== 'features' && l.geomType !== 'none')
          .map((l) => ({ id: l.id, name: l.displayName ?? l.id }))
          .sort((a, b) => a.name.localeCompare(b.name))}
        accessToken={auth.user?.access_token ?? ''}
      />

      <UploadFieldProjectDialog
        open={uploadProjectOpen}
        onClose={() => setUploadProjectOpen(false)}
        onUploaded={() => reloadProjects()}
        accessToken={auth.user?.access_token ?? ''}
      />

      {importProject && (
        <FieldProjectImportDialog
          project={importProject}
          accessToken={auth.user?.access_token ?? ''}
          onClose={() => setImportProject(null)}
        />
      )}

      {managingProject && (
        <ManageFieldProjectDialog
          project={managingProject}
          accessToken={auth.user?.access_token ?? ''}
          onSharesChange={(level) => onProjectSharesChange(managingProject.id, level)}
          onProtectionChange={(val) => onProjectProtectionChange(managingProject.id, val)}
          onChanged={() => reloadProjects()}
          onTransferred={() => reloadProjects()}
          onClose={() => setManagingProject(null)}
        />
      )}

      {managingMap && (
        <ManageMapDialog
          map={managingMap}
          accessToken={auth.user?.access_token ?? ''}
          onProtectionChange={(val) => onMapProtectionChange(managingMap.id, val)}
          onSharesChange={(level) => onMapSharesChange(managingMap.id, level)}
          onItemPublic={(kind, id) => (kind === 'layer' ? onLayerSharesChange : onRasterSharesChange)(id, 'public')}
          onTransferred={() => reloadMaps()}
          onFieldProjectGenerated={() => reloadProjects()}
          onClose={() => setManagingMap(null)}
        />
      )}

      {useInLayer && (
        <UseInWizard
          layer={useInLayer}
          accessToken={auth.user?.access_token ?? ''}
          onClose={() => setUseInLayer(null)}
        />
      )}

      {useInRaster && (
        <RasterUseInWizard
          raster={useInRaster}
          accessToken={auth.user?.access_token ?? ''}
          onClose={() => setUseInRaster(null)}
        />
      )}

      {managingLayer && (
        <ManageLayerDialog
          layer={managingLayer}
          accessToken={auth.user?.access_token ?? ''}
          defaultTab={manageIntent.defaultTab}
          openImport={manageIntent.openImport}
          onProtectionChange={(val) => onLayerProtectionChange(managingLayer.id, val)}
          onSharesChange={(level) => onLayerSharesChange(managingLayer.id, level)}
          onTransferred={() => reloadLayers()}
          onViewCreated={() => reloadLayers()}
          webSource={webSources.get(managingLayer.id) ?? null}
          onOpenDataSources={() => { setManagingLayer(null); setMode('databases') }}
          onClose={() => setManagingLayer(null)}
        />
      )}

      {createRefOpen && (
        <CreateExternalRefDialog
          accessToken={auth.user?.access_token ?? ''}
          onCreated={() => reloadRefs()}
          onClose={() => setCreateRefOpen(false)}
        />
      )}

      {managingRef && (
        <ManageExternalRefDialog
          refItem={managingRef}
          accessToken={auth.user?.access_token ?? ''}
          onUpdated={onRefUpdated}
          onSharesChange={(level) => onRefSharesChange(managingRef.id, level)}
          onTransferred={() => reloadRefs()}
          onClose={() => setManagingRef(null)}
        />
      )}

      {managingRaster && (
        <ManageRasterDialog
          raster={managingRaster}
          accessToken={auth.user?.access_token ?? ''}
          onSharesChange={(level) => onRasterSharesChange(managingRaster.id, level)}
          onProtectionChange={(val) => onRasterProtectionChange(managingRaster.id, val)}
          onTransferred={() => reloadRasters()}
          onClose={() => setManagingRaster(null)}
        />
      )}
      {confirmDialog}
    </div>
  )
}
