import type { FilterCondition, WebMapBookmark, WebMapDefinition, WebMapLabelConfig, WebMapOperationalLayer, WebMapPopupConfig } from '@/lib/api/client'

/**
 * Reads an ArcGIS web map document and works out the Talus map it becomes.
 *
 * Two steps, both without any network or screen code, so every rule here can be tested with a
 * made-up document:
 *   1. `planWebMapImport` reads the document alone. It decides what each layer could become, cleans
 *      every address, and lists the servers the map calls, so the person can see that list before
 *      anything is contacted.
 *   2. `finishWebMapImport` takes what each layer's server said about itself (asked by the caller, in
 *      the person's own browser) and produces the map definition and the report.
 *
 * The document and every address and text in it are untrusted. Nothing here builds HTML; a text is
 * only ever cut to length and stripped of control characters. An address is kept only if it is plain
 * http or https with no user name or password, and never one that points at the person's own computer.
 *
 * A layer comes across as a reference layer: drawn live from the server it already lives on, in one
 * colour. Whatever Talus has no place for is named in the report instead of being dropped quietly.
 */

export type ExternalKind = 'arcgis-feature' | 'geojson' | 'xyz' | 'arcgis-image'

/** A document that cannot be imported at all. The message is a sentence for the person. */
export class WebMapImportError extends Error {}

export interface ReportLine {
  /** kept = came across as it was; changed = came across differently; dropped = left out. */
  kind: 'kept' | 'changed' | 'dropped'
  text: string
  /** True of the layer as a reference layer only; dropped from the report if the layer is copied in. */
  referenceOnly?: boolean
  /** The part of the pop-up, or the labels, this line says something of, where that rests on the layer's
   *  fields. Dropped from the report of a copy that has lost the part. */
  fromFields?: FieldPart
}

/** What the map's entry for a layer takes from the layer's fields. */
export type FieldPart = 'title' | 'list' | 'labels'

export interface HostEntry {
  host: string
  layers: number
  /** An address on a private network: only this person's browser can reach it. */
  inside: boolean
  /** Plain http on a page served over https: the browser will refuse to load it. */
  blocked: boolean
}

type Probe = 'feature' | 'service' | 'geojson' | null

/** A scale range in ArcGIS's own terms: from `min` (the farthest out) to `max` (the closest in). Zero
 *  means no limit, which is not the same as null, "not set". */
interface Scales {
  min: number | null
  max: number | null
}

export interface LayerPlan {
  /** Stable key for this layer within one import ("L0", "L1"...), used to hand back what its server said. */
  key: string
  title: string
  /** The words for the kind of ArcGIS layer this was, for the report. */
  sourceKind: string
  /** null = left out; `lines` says why. */
  externalKind: ExternalKind | null
  url?: string
  where?: string
  visible: boolean
  opacity: number
  /** The scale range the map sets for the layer, and the range of the groups it was in. */
  scales: Scales
  groupScales: Scales
  /** Credit text the document itself gives the layer. */
  credit: string
  /** What to ask the layer's server before finishing; null = nothing. */
  probe: Probe
  /** true when the service is a tiled one: it becomes XYZ tiles if its tiles are Web Mercator. */
  tiled: boolean
  lines: ReportLine[]
  /** The parts of the document that need the server's field list or drawing before they can be read. */
  raw: {
    renderer?: unknown
    popupInfo?: unknown
    disablePopup?: boolean
    labelingInfo?: unknown
    showLabels?: boolean
    fieldConfigurations?: unknown
    /** A GeoJSON layer's filter, for Talus to apply itself where it can. */
    filter?: string
    /** True when the map says nothing of the layer's transparency, which is then the one its server sets. */
    transparencyOfServer?: boolean
  }
}

export interface WebMapPlan {
  title: string
  description: string
  basemap: string
  initialView: { center: [number, number]; zoom: number } | null
  /** Whether the document names a starting view at all, readable or not. */
  viewNamed: boolean
  /** True when the starting view is the map item's own area, not one the document holds. */
  viewFromItem: boolean
  /** The map's own credit text. */
  credit: string
  bookmarks: WebMapBookmark[]
  layers: LayerPlan[]
  hosts: HostEntry[]
  mapLines: ReportLine[]
}

/** A field as the layer's server lists it: its name, and the display name the server gives it. */
export interface ServerField {
  name: string
  alias?: string
  /** The server's own name for the field's type ("esriFieldTypeInteger", "esriFieldTypeDate"…). */
  type?: string
  /** True when the field holds codes and the server keeps the words for them. */
  coded?: boolean
}

/** What a layer's own server said, as far as the import uses it. `ok: false` = it could not be read. */
export type LayerFacts =
  | {
      ok: true
      /** Esri's geometry type name (feature layers), or GeoJSON's (a GeoJSON address). */
      geometryType?: string
      supportsGeojson?: boolean
      fields?: ServerField[]
      /** Whether the layer holds attachments at all. */
      hasAttachments?: boolean
      /** The service's own drawing, used when the map carries none for the layer. */
      renderer?: unknown
      /** The service's own labels, used when the map switches labels on and holds none itself. */
      labelingInfo?: unknown
      /** The transparency set on the layer's server, from 0 (solid) to 100, used when the map sets none. */
      transparency?: number | null
      /** Whether its shapes hold heights, and measures along a line. */
      hasZ?: boolean
      hasM?: boolean
      /** The scale range set on the layer's server, used when the map sets none. */
      minScale?: number | null
      maxScale?: number | null
      copyright?: string
      /** Tiled services: the tiling scheme's spatial reference id, and the scheme as the server gives it. */
      tileWkid?: number | null
      tileInfo?: unknown
      canExport?: boolean
      /** True when that was tried, by asking for one small picture. */
      pictureAsked?: boolean
      extent4326?: [number, number, number, number] | null
    }
  | { ok: false; reason: string }

/** A feature layer that came across as a reference and could be copied into Talus instead: what a
 *  copy needs to read it, and the ArcGIS drawing its style would be made from. */
export interface CopyCandidate {
  /** The reference layer's key in the map, so the copy can take its place. */
  externalId: string
  title: string
  url: string
  /** The layer's filter: only the features it lets through are copied. */
  where?: string
  geometryType: 'point' | 'line' | 'polygon'
  /** The drawing as ArcGIS wrote it, the map's own or else the server's. Untrusted. */
  renderer: unknown
  /** The fields the server says hold dates, which it sends as numbers and a copy must turn into dates. */
  dateFields: string[]
  /** The fields the server says hold whole numbers only. */
  wholeNumberFields: string[]
  /** The fields the server says hold decimal numbers, and those it says hold text. */
  decimalFields: string[]
  textFields: string[]
  /** Every field the server lists, by its own name, so a copy can say which made no field. */
  fields: string[]
  /** Those of them the server gives a display name that differs from the field's own. */
  withDisplayName: string[]
  /** The server's record-number field, which keeps the pages of a copy in one order. */
  objectIdField?: string
  /** Whether the layer holds attachments, which a copy does not bring. */
  hasAttachments: boolean
  /** Whether its shapes hold heights, and measures along a line. A copy brings neither. */
  hasZ: boolean
  hasM: boolean
}

export interface ImportReportLayer {
  /** The map's key for the reference layer this became, when it came across. */
  externalId?: string
  title: string
  sourceKind: string
  /** What it became, in words ("ArcGIS feature layer, drawn live"), or null when left out. */
  became: string | null
  lines: ReportLine[]
}

export interface ImportReport {
  map: ReportLine[]
  layers: ImportReportLayer[]
  counts: { layers: number; cameAcross: number; leftOut: number; notes: number }
}

export interface WebMapImport {
  title: string
  description: string
  definition: WebMapDefinition
  report: ImportReport
  /** The layers that could be copied into Talus, by the reference layer each would replace. */
  copyable: CopyCandidate[]
}

// --- limits: the saved map's own (web_maps.py), so the result always passes the save door ----------

const MAX_LAYERS = 200
const MAX_BOOKMARKS = 50
const MAX_POPUP_FIELDS = 30
const MAX_TITLE = 200
const MAX_LAYER_TITLE = 80
const MAX_BOOKMARK_NAME = 80
const MAX_FIELD_NAME = 63
const MAX_FILTERS = 10
const MAX_URL = 2000
const MAX_WHERE = 2000
const MAX_DESCRIPTION = 2000
/** One credit within the description, so that a long one leaves room for the others. */
const MAX_CREDIT = 500
/** A document with more entries than this is not a map anyone drew; refuse instead of walking it. */
const MAX_SOURCE_LAYERS = 2000
const MAX_GROUP_DEPTH = 10

const PALETTE = ['#2a9d8f', '#7b5cd6', '#c0392b', '#16a085', '#d35400', '#8e44ad']

const KIND_WORDS: Record<ExternalKind, string> = {
  'arcgis-feature': 'ArcGIS feature layer, drawn live from its server',
  geojson: 'GeoJSON, drawn live from its address',
  xyz: 'XYZ tiles, drawn live from their server',
  'arcgis-image': 'ArcGIS image or map service, drawn live from its server',
}

// --- small readers over untrusted JSON ----------------------------------------------------------

type Obj = Record<string, unknown>

const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const obj = (v: unknown): Obj => (isObj(v) ? v : {})
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

/** A text from the document as Talus will show it: control characters out, trimmed, cut to length. */
export function cleanText(v: unknown, max: number): string {
  if (typeof v !== 'string') return ''
  let out = ''
  for (const ch of v) {
    const c = ch.codePointAt(0) ?? 0
    out += c < 0x20 || (c >= 0x7f && c <= 0x9f) ? ' ' : ch
  }
  // Half of a two-unit character with its other half missing is not text; the save may refuse it.
  out = out.replace(/\p{Cs}/gu, '').replace(/\s+/g, ' ').trim()
  // Cut by whole characters: a cut through the middle of one (an emoji is two units) leaves text
  // the save refuses.
  const chars = Array.from(out)
  return chars.length > max ? chars.slice(0, max).join('').trim() : out
}

/** Whether a text holds a control character (or, with `orSpace`, any white space). */
function hasControl(v: string, orSpace = false): boolean {
  for (const ch of v) {
    const c = ch.codePointAt(0) ?? 0
    if (c < 0x20 || (c >= 0x7f && c <= 0x9f)) return true
    if (orSpace && /\s/.test(ch)) return true
  }
  return false
}

/** A name from the document quoted inside a report sentence: short, so a hostile one cannot flood it. */
const quote = (v: unknown): string => `“${cleanText(v, 60) || '?'}”`

// --- addresses -----------------------------------------------------------------------------------

export interface CleanedAddress {
  /** The address to keep, or null when it is refused. */
  url: string | null
  host: string
  inside: boolean
  lines: ReportLine[]
}

const V4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/

function v4Class(a: number, b: number): 'never' | 'inside' | null {
  if (a === 127 || a === 0) return 'never' // this computer
  if (a === 169 && b === 254) return 'never' // link-local, where cloud metadata services answer
  if (a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168)) return 'inside'
  if (a === 100 && b >= 64 && b <= 127) return 'inside' // carrier-grade private range
  return null
}

const LOCAL_NAMES = new Set([
  'localhost.localdomain', 'localhost4', 'localhost4.localdomain4', 'localhost6', 'localhost6.localdomain6',
  'ip6-localhost', 'ip6-loopback',
])

/** 'never' = an address no map may name; 'inside' = a private-network address; null = ordinary.
 *  `hostname` is what the URL parser produced, so odd spellings of an IPv4 address (one number, hex,
 *  octal) have already been turned into four plain numbers. */
export function classifyHost(hostname: string): 'never' | 'inside' | null {
  const h = hostname.toLowerCase().replace(/\.$/, '')
  if (h === 'localhost' || h.endsWith('.localhost')) return 'never'
  // Other names a computer commonly has for itself. A public name that someone has pointed at this
  // computer cannot be told from its spelling; this list is the names, not a proof.
  if (LOCAL_NAMES.has(h)) return 'never'
  if (/^metadata\.[a-z0-9-]+\.internal$/.test(h)) return 'never' // a cloud's metadata service, by name
  const m = V4.exec(h)
  if (m) return v4Class(Number(m[1]), Number(m[2]))
  if (h.startsWith('[')) {
    const v6 = h.slice(1, -1)
    if (v6 === '::1' || v6 === '::') return 'never'
    if (/^fe[89ab]/.test(v6)) return 'never' // link-local
    const mapped = /^::ffff:([0-9a-f]{1,4}):([0-9a-f]{1,4})$/.exec(v6) // an IPv4 address written as IPv6
    if (mapped) {
      const hi = parseInt(mapped[1], 16)
      return v4Class(hi >> 8, hi & 0xff)
    }
    if (/^f[cd]/.test(v6)) return 'inside' // unique local
    return null
  }
  if (!h.includes('.')) return 'inside' // a bare machine name only a local network resolves
  if (/\.(local|internal|lan|corp|home|intranet)$/.test(h)) return 'inside'
  return null
}

// Query parameters that carry a sign-in. An ArcGIS token is short-lived and personal: never kept.
const TOKEN_PARAM = /^token$/i
// Parameters that look like a long-lived key. Kept, because a tile service may need one to answer,
// but named in the report: whoever can open the map can read it.
const KEY_PARAM = /^(key|api[-_]?key|access[-_]?token|subscription[-_]?key|sig|signature|auth)$/i

/** A text with its "%2F"-style escapes read, also one escaped twice over. Only for looking, never kept. */
function unescaped(text: string): string {
  let out = text
  for (let i = 0; i < 3; i++) out = out.replace(/%([0-7][0-9a-f])/gi, (_, hex: string) => String.fromCharCode(parseInt(hex, 16)))
  return out
}

/** Check one address from the document. Works on the text as written for anything it keeps, because
 *  a tile template holds `{z}`-style markers the URL parser would rewrite. */
export function cleanAddress(raw: unknown, what: string): CleanedAddress {
  const lines: ReportLine[] = []
  const refuse = (why: string): CleanedAddress => ({
    url: null, host: '', inside: false, lines: [{ kind: 'dropped', text: `${what}: ${why}` }],
  })
  if (typeof raw !== 'string' || raw.trim() === '') return refuse('it has no address.')
  let text = raw.trim()
  if (text.startsWith('//')) text = `https:${text}` // ArcGIS writes some addresses without a scheme
  if (text.length > MAX_URL) return refuse('its address is longer than Talus keeps.')
  if (hasControl(text, true) || text.includes('\\')) return refuse('its address holds characters an address cannot.')
  let parsed: URL
  try {
    parsed = new URL(text)
  } catch {
    return refuse('its address cannot be read.')
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return refuse('its address is not a web address (only http and https are kept).')
  }
  // The browser reads "https:host" and "https:\\host" as web addresses too. Keep only the ordinary
  // spelling, with the scheme in small letters, which is also the only one the save accepts.
  const scheme = /^(https?):\/\/(?=[^/\\])/i.exec(text)
  if (!scheme) return refuse('its address is not written as a web address.')
  text = scheme[1].toLowerCase() + text.slice(scheme[1].length)
  // A marker such as {z} is filled in when a tile is asked for. In the server's name it would let
  // the address name one server here and reach another then, so it is allowed in the path only.
  if (/[{}%]/.test(parsed.hostname)) return refuse("its address has a marker or an escape in the server's name.")
  // An "@" before the path marks a user name, even an empty one, and programs disagree about which
  // side of it is the server.
  const authority = /^[a-z]+:\/*([^/?#]*)/i.exec(text)?.[1] ?? ''
  if (parsed.username !== '' || parsed.password !== '' || authority.includes('@')) {
    return refuse('its address carries a user name or password, which the import never keeps.')
  }
  const cls = classifyHost(parsed.hostname)
  if (cls === 'never') return refuse('its address points at this computer or a link-local address.')

  // Take sign-in tokens out of the query, working on the text so the rest stays as written.
  const hashAt = text.indexOf('#')
  if (hashAt >= 0) text = text.slice(0, hashAt)
  const qAt = text.indexOf('?')
  if (qAt >= 0) {
    let kept = ''
    let removed = false
    const keys: string[] = []
    // A parameter can follow more than an "&": an address may hold another one after its own "?", with
    // parameters after a second "?", and some programs write "&amp;" or ";". Each piece is kept with
    // the mark before it; when a token goes, the piece after it takes the token's mark, so the address
    // around it still reads as it did.
    let mark = ''
    for (const [i, piece] of text.slice(qAt + 1).split(/(&amp;|[&;?])/i).entries()) {
      if (i % 2) {
        mark ||= piece
        continue
      }
      let name = piece.split('=', 1)[0]
      try {
        name = decodeURIComponent(name) // "%74oken" is "token" to the server that reads it
      } catch {
        /* not an escape: judged as written */
      }
      if (TOKEN_PARAM.test(name)) {
        removed = true
        continue
      }
      if (piece === '' && (mark === '&' || mark === '')) continue
      if (KEY_PARAM.test(name)) keys.push(cleanText(name, 30))
      kept += (kept === '' ? '' : mark) + piece
      mark = ''
    }
    text = kept ? `${text.slice(0, qAt)}?${kept}` : text.slice(0, qAt)
    // A whole address escaped into a parameter can hold a token of its own.
    if (/[?&;]token=/i.test(unescaped(text))) return refuse('its address carries a sign-in token Talus cannot take out, and the import never keeps one.')
    if (removed) lines.push({ kind: 'changed', text: `${what}: a sign-in token in its address was removed. The import never keeps one.` })
    for (const k of keys) {
      lines.push({ kind: 'changed', text: `${what}: its address carries a key (“${k}”). Anyone who can open the map can read it.` })
    }
  }
  return { url: text, host: parsed.host.toLowerCase(), inside: cls === 'inside', lines }
}

// --- scale, extent, colour -----------------------------------------------------------------------

// The scale of web-map level 0 (256-pixel tiles at 96 dots per inch). MapLibre's tiles are 512
// pixels, so its zoom is one less than the web-map level drawn at the same scale.
const LEVEL0_SCALE = 591657527.591555

/** MapLibre zoom at which the map is drawn at 1:`scale`. */
export function scaleToZoom(scale: number): number {
  return Math.log2(LEVEL0_SCALE / scale) - 1
}

const round2 = (n: number): number => Math.round(n * 100) / 100
const round6 = (n: number): number => Math.round(n * 1e6) / 1e6

/** An ArcGIS scale range as a Talus zoom range. ArcGIS draws a layer from `minScale` (the farthest
 *  out) to `maxScale` (the closest in), both included, and 0 means no limit. Talus draws from the low
 *  zoom, included, up to but not including the high one, so the high end is nudged just past the
 *  zoom that `maxScale` gives. */
export function scaleRangeToZoom(minScale: unknown, maxScale: unknown): { min: number | null; max: number | null; bad: boolean } {
  const lo = num(minScale)
  const hi = num(maxScale)
  let min = lo !== null && lo > 0 ? round2(scaleToZoom(lo)) : null
  let max = hi !== null && hi > 0 ? round2(scaleToZoom(hi) + 0.01) : null
  if (min !== null && min <= 0) min = null // already drawn from the whole world out
  if (max !== null && max >= 24) max = null // past the closest the map goes
  if (min !== null && min > 24) return { min: null, max: null, bad: true }
  if (max !== null && max <= 0) return { min: null, max: null, bad: true }
  if (min !== null && max !== null && min >= max) return { min: null, max: null, bad: true }
  return { min, max, bad: false }
}

/** The range two scale ranges have in common. The farthest out is the smaller of the two limits, the
 *  closest in is the larger, and 0 is no limit on either end. */
function commonScales(a: Scales, b: Scales): Scales {
  const aMin = a.min ?? 0, bMin = b.min ?? 0
  return { min: aMin > 0 && bMin > 0 ? Math.min(aMin, bMin) : Math.max(aMin, bMin), max: Math.max(a.max ?? 0, b.max ?? 0) }
}

const MERC = 20037508.342789244

function mercToLonLat(x: number, y: number): [number, number] {
  const lon = (x / MERC) * 180
  const lat = (Math.atan(Math.exp((y / MERC) * Math.PI)) * 360) / Math.PI - 90
  return [lon, lat]
}

const isMercator = (wkid: number | null | undefined): boolean => wkid === 3857 || wkid === 102100 || wkid === 102113

/** How far past the date line an extent may reach and still be read. ArcGIS draws the world side by side
 *  on a wide screen and writes a view of it as wider than the world, or as lying past 180 degrees. */
const MAX_LON = 3 * 360

/** An ArcGIS extent in longitude and latitude, as written: it may be wider than the world or lie across
 *  the date line. null = in a coordinate system the browser cannot convert, or not an extent. */
function degreesOf(ext: unknown): { box: [number, number, number, number]; center: [number, number] } | null {
  const e = obj(ext)
  const xmin = num(e.xmin), ymin = num(e.ymin), xmax = num(e.xmax), ymax = num(e.ymax)
  if (xmin === null || ymin === null || xmax === null || ymax === null) return null
  const sr = obj(e.spatialReference)
  const wkid = num(sr.latestWkid) ?? num(sr.wkid)
  let box: [number, number, number, number]
  let center: [number, number]
  if (wkid === 4326) {
    box = [xmin, ymin, xmax, ymax]
    center = [(xmin + xmax) / 2, (ymin + ymax) / 2]
  } else if (isMercator(wkid)) {
    const [w, s] = mercToLonLat(xmin, ymin)
    const [x, n] = mercToLonLat(xmax, ymax)
    box = [w, s, x, n]
    center = mercToLonLat((xmin + xmax) / 2, (ymin + ymax) / 2) // the middle of the screen, not of the degrees
  } else return null
  const [w, s, x, n] = box
  if (!(w >= -MAX_LON && x <= MAX_LON && s >= -90 && n <= 90 && w <= x && s <= n)) return null
  return { box, center }
}

/** An ArcGIS extent as [west, south, east, north] in longitude and latitude, cut to the world, or null
 *  when it is in a coordinate system the browser cannot convert or lies outside the world. */
export function extentTo4326(ext: unknown): [number, number, number, number] | null {
  const box = degreesOf(ext)?.box
  if (!box || box[0] < -360 || box[2] > 360 || box[0] > 180 || box[2] < -180) return null
  return [Math.max(-180, box[0]), box[1], Math.min(180, box[2]), box[3]]
}

/** An ArcGIS view (a starting view, a bookmark) as a centre and a zoom, or null when it cannot be read.
 *  One wider than the world, or across the date line, keeps its own middle. */
function viewOf(ext: unknown): { center: [number, number]; zoom: number } | null {
  const d = degreesOf(ext)
  if (!d) return null
  const lon = ((((d.center[0] + 180) % 360) + 360) % 360) - 180
  return { center: [round6(lon), round6(d.center[1])], zoom: viewForExtent(d.box).zoom }
}

const mercY = (lat: number): number => Math.log(Math.tan(Math.PI / 4 + (Math.max(-85, Math.min(85, lat)) * Math.PI) / 360))

/** Tiles that are pictures a browser can show. Others hold measurements, or shapes. */
const PICTURE_TILES = /^(png\d*|jpe?g|jpe?gpng|mixed|webp|gif)$/i

/**
 * Why Talus cannot draw a service's tiles as they are, as the start of a sentence, or null when it can.
 * Talus draws one scheme, the one web maps share: Web Mercator, tiles of 256 pixels, level 0 one tile
 * for the world and every level twice as fine. A service may begin above level 0 or stop early; what it
 * has must lie on that scheme. A part the server does not mention is taken to be the usual one.
 */
export function tileProblem(wkid: number | null | undefined, tileInfo: unknown): string | null {
  if (wkid == null) return 'Its server does not say how its tiles are laid out'
  if (!isMercator(wkid)) return 'Its tiles are not in Web Mercator'
  const t = obj(tileInfo)
  const side = [num(t.rows), num(t.cols)].find((n) => n !== null && n !== 256)
  if (side) return `Its tiles are ${side} pixels across, where Talus draws tiles of 256`
  if (typeof t.format === 'string' && t.format !== '' && !PICTURE_TILES.test(t.format)) return `Its tiles are not pictures (${cleanText(t.format, 20)})`
  const x = num(obj(t.origin).x), y = num(obj(t.origin).y)
  // The corner is often written without its decimals; a metre or two there is not another scheme.
  const elsewhere = (x !== null && Math.abs(x + MERC) > 2) || (y !== null && Math.abs(y - MERC) > 2)
  const odd = arr(t.lods).map(obj).some((lod) => {
    const level = num(lod.level), resolution = num(lod.resolution)
    // An address may be filled in with a name for the level in place of its number.
    if (lod.levelValue != null && String(lod.levelValue) !== String(level)) return true
    return level !== null && resolution !== null && Math.abs((resolution * 256 * 2 ** level) / (2 * MERC) - 1) > 0.001
  })
  return elsewhere || odd ? 'Its tiles have levels or a starting corner of their own, not the ones web maps share' : null
}

/** The centre and zoom that show `box` on a map about 1000 by 700 pixels. */
export function viewForExtent(box: [number, number, number, number]): { center: [number, number]; zoom: number } {
  const [w, s, e, n] = box
  const lonSpan = Math.max(e - w, 1e-6)
  const ySpan = Math.max(mercY(n) - mercY(s), 1e-9)
  const zLon = Math.log2((1000 * 360) / (512 * lonSpan))
  const zLat = Math.log2((700 * 2 * Math.PI) / (512 * ySpan))
  const zoom = round2(Math.max(0, Math.min(20, Math.min(zLon, zLat))))
  return { center: [round6((w + e) / 2), round6((s + n) / 2)], zoom }
}

/** An Esri colour ([r, g, b] or [r, g, b, a], each 0 to 255) as #rrggbb, with its opacity. */
export function esriColor(v: unknown): { hex: string; alpha: number } | null {
  const c = arr(v)
  if (c.length < 3) return null
  const parts = c.slice(0, 3).map((n) => num(n))
  if (parts.some((n) => n === null || n < 0 || n > 255)) return null
  const hex = '#' + parts.map((n) => Math.round(n as number).toString(16).padStart(2, '0')).join('')
  const a = c.length > 3 ? num(c[3]) : 255
  return { hex, alpha: a === null ? 1 : Math.max(0, Math.min(255, a)) / 255 }
}

/** The colour an Esri line is seen in, or null when nothing of it is drawn: no line at all, a style that
 *  says so, no width, no colour, or a colour that is fully clear. */
export function lineColor(line: unknown): { hex: string; alpha: number } | null {
  const l = obj(line)
  const c = esriColor(l.color)
  return c && c.alpha > 0 && l.style !== 'esriSLSNull' && num(l.width) !== 0 ? c : null
}

/** The colour an Esri marker or polygon is filled with, or null when it has no fill. ArcGIS says "no
 *  fill" by no colour, by a fully clear one, and by a style that says so whatever the colour. */
export function fillColor(symbol: unknown): { hex: string; alpha: number } | null {
  const s = obj(symbol)
  const c = esriColor(s.color)
  return c && c.alpha > 0 && s.style !== 'esriSFSNull' ? c : null
}

/** The one colour of an Esri simple symbol: its fill's, or its outline's when it has no fill. 'unseen'
 *  when ArcGIS draws nothing for it; null for a picture or other symbol Talus cannot read. */
function symbolColor(symbol: unknown): string | null {
  const s = obj(symbol)
  if (s.type === 'esriSLS') return lineColor(s)?.hex ?? 'unseen'
  if (s.type === 'esriSMS' || s.type === 'esriSFS') return (fillColor(s) ?? lineColor(s.outline))?.hex ?? 'unseen'
  return null
}

// --- step 1: the document alone -------------------------------------------------------------------

const FEATURE_LAYER_RE = /\/(?:FeatureServer|MapServer)\/\d+\/?$/i
const SERVICE_RE = /\/(?:MapServer|ImageServer)\/?$/i

const COMMERCIAL_BASEMAP = 'a commercial basemap that needs its own key. Talus does not draw it; choose a Talus basemap instead.'

/** Kinds of ArcGIS layer Talus has no reference layer for, with the words for the report. */
const LEFT_OUT_KINDS: Record<string, string> = {
  VectorTileLayer: 'a vector tile layer. Talus has no reference layer for vector tiles.',
  WMS: 'a WMS layer. Talus does not read WMS.',
  WFS: 'a WFS layer. Talus does not read WFS.',
  WCS: 'a WCS layer. Talus does not read WCS as a reference layer.',
  KML: 'a KML layer. Import the KML file instead (Catalog → Import → A file).',
  CSV: 'a CSV file by address. Import the file instead (Catalog → Import → A file).',
  GeoRSS: 'a GeoRSS feed. Talus does not read GeoRSS.',
  OGCFeatureLayer: 'an OGC API Features layer. Talus has no reference layer for it.',
  StreamLayer: 'a stream layer. Talus does not draw live streams.',
  MediaLayer: 'a media layer (a picture placed on the map). Talus has no place for one.',
  OpenStreetMap: 'an OpenStreetMap layer. Choose the OpenStreetMap basemap in Talus instead.',
  BingMapsAerial: COMMERCIAL_BASEMAP,
  BingMapsRoad: COMMERCIAL_BASEMAP,
  BingMapsHybrid: COMMERCIAL_BASEMAP,
  SubtypeGroupLayer: 'a subtype group layer. Talus has no place for one.',
  OrientedImageryLayer: 'an oriented imagery layer. Talus has no place for one.',
  ArcGISSceneServiceLayer: 'a 3D scene layer. Talus is 2D.',
  IntegratedMeshLayer: 'a 3D mesh layer. Talus is 2D.',
  PointCloudLayer: 'a point cloud layer. Talus is 2D.',
  BuildingSceneLayer: 'a 3D building layer. Talus is 2D.',
  ArcGISAnnotationLayer: 'an annotation layer. Talus has no place for one.',
  ArcGISDimensionLayer: 'a dimension layer. Talus has no place for one.',
  KnowledgeGraphLayer: 'a knowledge graph layer. Talus has no place for one.',
  CatalogLayer: 'a catalog layer. Talus has no place for one.',
}

function sourceKindWords(layerType: string): string {
  const known: Record<string, string> = {
    ArcGISFeatureLayer: 'feature layer',
    ArcGISMapServiceLayer: 'map service',
    ArcGISTiledMapServiceLayer: 'tiled map service',
    ArcGISImageServiceLayer: 'image service',
    ArcGISTiledImageServiceLayer: 'tiled image service',
    WebTiledLayer: 'web tiled layer',
    GeoJSON: 'GeoJSON layer',
    GroupLayer: 'group layer',
  }
  return Object.hasOwn(known, layerType) ? known[layerType] : cleanText(layerType, 40) || 'layer'
}

/** ArcGIS web maps older than `layerType` name no kind; the address says which it is. */
function inferLayerType(layer: Obj): string {
  const t = typeof layer.layerType === 'string' ? layer.layerType : ''
  if (t) return t
  if (isObj(layer.featureCollection)) return 'ArcGISFeatureLayer'
  if (Array.isArray(layer.layers) && typeof layer.url !== 'string') return 'GroupLayer'
  const url = typeof layer.url === 'string' ? layer.url.split('?')[0] : ''
  if (FEATURE_LAYER_RE.test(url)) return 'ArcGISFeatureLayer'
  if (/\/ImageServer\/?$/i.test(url)) return 'ArcGISImageServiceLayer'
  if (/\/MapServer\/?$/i.test(url)) return 'ArcGISMapServiceLayer'
  if (typeof layer.templateUrl === 'string') return 'WebTiledLayer'
  return ''
}

interface Flat {
  layer: Obj
  hidden: boolean
  group: string | null
  /** What the groups it was in set for everything inside them. */
  scales: Scales
  opacity: number
}

const NO_TRANSPARENCY: ReportLine = { kind: 'dropped', text: 'Its transparency. A layer of features has none of its own on a Talus map.' }

const opacityOf = (v: unknown): number => Math.max(0, Math.min(1, num(v) ?? 1))

const NO_GROUP = { hidden: false, group: null, scales: { min: 0, max: 0 }, opacity: 1 }

function flatten(list: unknown[], within: Omit<Flat, 'layer'>, depth: number, out: Flat[]): void {
  for (const item of list) {
    if (out.length > MAX_SOURCE_LAYERS) throw new WebMapImportError('This document lists more layers than a map holds. It was not imported.')
    if (!isObj(item)) continue
    if (inferLayerType(item) === 'GroupLayer') {
      if (depth >= MAX_GROUP_DEPTH) throw new WebMapImportError('This document nests its layer groups too deeply to read. It was not imported.')
      const name = cleanText(item.title, MAX_LAYER_TITLE) || 'a group'
      flatten(arr(item.layers), {
        hidden: within.hidden || item.visibility === false,
        group: within.group ? `${within.group} / ${name}` : name,
        scales: commonScales(within.scales, { min: num(item.minScale), max: num(item.maxScale) }),
        opacity: within.opacity * opacityOf(item.opacity),
      }, depth + 1, out)
    } else out.push({ layer: item, ...within })
  }
}

const BASEMAP_RULES: [RegExp, string, string][] = [
  [/imagery|satellite|aerial|hybrid/i, 'imagery', 'Imagery'],
  [/topo|terrain|outdoor|national map/i, 'usgstopo', 'USGS Topo'],
  [/dark/i, 'dark', 'Dark'],
  [/gr[ae]y|canvas/i, 'grayscale', 'Gray'],
  [/street|navigation|openstreetmap|osm|community/i, 'osm', 'OpenStreetMap'],
]

/** The hosts of the basemaps ArcGIS itself supplies. An organization's own tiles are on others. */
const ARCGIS_BASEMAP_HOST = /(^|\.)arcgisonline\.com$|^i?basemaps[a-z0-9-]*\.arcgis\.com$/i

/** The address of a basemap's own map or image service, when it is one an organization runs itself and
 *  Talus could draw as a layer. Read from the document only: the server is not asked anything. */
function ownBasemapService(baseMap: unknown): string | null {
  for (const b of arr(obj(baseMap).baseMapLayers).map(obj)) {
    const url = cleanAddress(b.url, 'The basemap').url?.split('?')[0]
    if (url && SERVICE_RE.test(url) && !ARCGIS_BASEMAP_HOST.test(new URL(url).hostname)) return url
  }
  return null
}

function pickBasemap(baseMap: unknown, lines: ReportLine[]): string {
  const title = cleanText(obj(baseMap).title, 80)
  if (!title) {
    lines.push({ kind: 'changed', text: 'The map names no basemap. It is saved on the Light basemap.' })
    return 'light'
  }
  const [, key, label] = BASEMAP_RULES.find(([re]) => re.test(title)) ?? [null, 'light', 'Light']
  const own = ownBasemapService(baseMap)
  const more = own === null ? '' : ` This one is a service of its own, which you could add to the map from a web address in Add layers: ${cleanText(own, 300)}`
  lines.push({ kind: 'changed', text: `Basemap ${quote(title)}: a basemap does not come across. The map is saved on Talus's ${label} basemap.${more}` })
  return key
}

function readBookmarks(list: unknown, lines: ReportLine[]): WebMapBookmark[] {
  const out: WebMapBookmark[] = []
  let unreadable = 0
  let over = 0
  for (const b of arr(list)) {
    const bm = obj(b)
    const view = viewOf(bm.extent) ?? viewOf(obj(bm.viewpoint).targetGeometry)
    const name = cleanText(bm.name, MAX_BOOKMARK_NAME)
    if (!view || !name) {
      unreadable++
      continue
    }
    if (out.length >= MAX_BOOKMARKS) {
      over++
      continue
    }
    out.push({ name, ...view })
  }
  if (out.length) lines.push({ kind: 'kept', text: out.length === 1 ? '1 bookmark, as a centre and a zoom.' : `${out.length} bookmarks, each as a centre and a zoom.` })
  if (unreadable) lines.push({ kind: 'dropped', text: `${unreadable} bookmark${unreadable === 1 ? '' : 's'}: no name, no area, or an area in a coordinate system the browser cannot convert.` })
  if (over) lines.push({ kind: 'dropped', text: `${over} bookmark${over === 1 ? '' : 's'}: a Talus map keeps ${MAX_BOOKMARKS}.` })
  return out
}

/** A host (a name, with a port if it has one) spelled one way for comparing: small letters, without
 *  the dots that may end a full name ("gis.example.org." is the same server), and with an IPv4
 *  address written as IPv6 ("[::ffff:c0a8:14b]") put back as the four numbers it is. */
function sameHostKey(host: string): string {
  const h = host.toLowerCase().replace(/\.+(?=:\d+$|$)/, '')
  const mapped = /^\[::ffff:([0-9a-f]{1,4}):([0-9a-f]{1,4})\](:\d+)?$/.exec(h)
  if (!mapped) return h
  const hi = parseInt(mapped[1], 16)
  const lo = parseInt(mapped[2], 16)
  return `${hi >> 8}.${hi & 0xff}.${lo >> 8}.${lo & 0xff}${mapped[3] ?? ''}`
}

/** The white space around a line break typed outside quotes becomes one space, so that a filter typed over
 *  several lines is one line. Text in quotes is a value features are matched by, and the rest is as its
 *  author wrote it, so neither is touched. */
function oneLineFilter(v: unknown): string {
  if (typeof v !== 'string') return ''
  return v.split(/('[^']*'|"[^"]*")/).map((part, i) => (i % 2 ? part : part.replace(/\s+/g, (run) => (hasControl(run) ? ' ' : run)))).join('').trim()
}

/** What ArcGIS says about the map item itself (its title, summary and credits), when the caller has it. */
export interface WebMapItemInfo {
  title?: unknown
  snippet?: unknown
  accessInformation?: unknown
  extent?: unknown
}

function planLayer(flat: Flat, key: string, pageIsHttps: boolean, ownHosts: string[]): LayerPlan {
  const layer = flat.layer
  const type = inferLayerType(layer)
  const sourceKind = sourceKindWords(type)
  const lines: ReportLine[] = []
  const title = cleanText(layer.title, MAX_LAYER_TITLE) || cleanText(layer.name, MAX_LAYER_TITLE) || `Untitled ${sourceKind}`
  if (typeof layer.title === 'string' && layer.title.trim().length > MAX_LAYER_TITLE) {
    lines.push({ kind: 'changed', text: `Its name was cut to ${MAX_LAYER_TITLE} characters.` })
  }
  if (flat.group) lines.push({ kind: 'changed', text: `It was in the group ${quote(flat.group)}. Talus has no layer groups, so it sits in the list by itself.` })
  const def = obj(layer.layerDefinition)
  const plan: LayerPlan = {
    key, title, sourceKind, externalKind: null, visible: layer.visibility !== false && !flat.hidden,
    opacity: opacityOf(layer.opacity) * flat.opacity,
    scales: { min: num(layer.minScale) ?? num(def.minScale), max: num(layer.maxScale) ?? num(def.maxScale) }, groupScales: flat.scales,
    credit: cleanText(layer.copyright, MAX_DESCRIPTION), probe: null, tiled: false, lines, raw: {},
  }
  const leaveOut = (why?: string): LayerPlan => {
    if (why) lines.push({ kind: 'dropped', text: why })
    plan.externalKind = null
    plan.probe = null
    return plan
  }

  if (Object.hasOwn(LEFT_OUT_KINDS, type)) return leaveOut(`It is ${LEFT_OUT_KINDS[type]}`)
  if (type === 'ArcGISFeatureLayer' && isObj(layer.featureCollection)) {
    return leaveOut('Its features are held inside the map itself (map notes or a pasted file), not on a server.')
  }
  if (type === '') return leaveOut('The document does not say what kind of layer it is.')

  let rawUrl: unknown = layer.url
  if (type === 'WebTiledLayer') {
    const sub = arr(layer.subDomains).find((s) => typeof s === 'string' && /^[A-Za-z0-9-]+$/.test(s))
    if (typeof layer.templateUrl === 'string' && /\{subDomain\}/i.test(layer.templateUrl) && typeof sub !== 'string') {
      return leaveOut('Its tile address needs a subdomain and the map names none Talus can use.')
    }
    rawUrl = typeof layer.templateUrl === 'string'
      ? layer.templateUrl.replace(/\{level\}/gi, '{z}').replace(/\{col\}/gi, '{x}').replace(/\{row\}/gi, '{y}')
        .replace(/\{subDomain\}/gi, typeof sub === 'string' ? sub : '')
      : undefined
  }
  const cleaned = cleanAddress(rawUrl, 'This layer')
  // The address of a feature, map or image service is kept without its query, so a key on it is not
  // kept either; only a tile or GeoJSON address keeps one.
  const dropsQuery = type !== 'WebTiledLayer' && type !== 'GeoJSON'
  for (const l of cleaned.lines) {
    if (dropsQuery && cleaned.url !== null && l.text.includes('carries a key')) continue
    lines.push({ kind: l.kind, text: l.text.replace(/^This layer: /, '').replace(/^./, (c) => c.toUpperCase()) })
  }
  if (cleaned.url === null) return leaveOut() // the address check has already said why
  // An address on this Talus server itself is not a reference to somebody else's service. Every
  // viewer's browser would ask this server for it, and the map sends a sign-in with some of its own
  // server's addresses; a document from elsewhere does not get to choose one.
  if (ownHosts.includes(sameHostKey(cleaned.host))) {
    return leaveOut('Its address is on this Talus server. Add the Talus layer itself from the catalog instead.')
  }
  let url = cleaned.url
  const path = url.split('?')[0]
  if (dropsQuery && url.includes('?')) {
    lines.push({ kind: 'changed', text: 'The parameters after its address were left out and are not stored. If its server needs one of them to answer, the layer will not be read.' })
  }

  if (type === 'ArcGISFeatureLayer') {
    if (!FEATURE_LAYER_RE.test(path)) return leaveOut('Its address is not one layer of a feature or map service.')
    url = path.replace(/\/$/, '') // a feature layer's own address carries no query
    plan.externalKind = 'arcgis-feature'
    plan.probe = 'feature'
  } else if (type === 'ArcGISMapServiceLayer' || type === 'ArcGISImageServiceLayer' || type === 'ArcGISTiledMapServiceLayer' || type === 'ArcGISTiledImageServiceLayer') {
    if (!SERVICE_RE.test(path)) return leaveOut('Its address is not a map or image service.')
    url = path.replace(/\/$/, '')
    plan.externalKind = 'arcgis-image'
    plan.probe = 'service'
    plan.tiled = type === 'ArcGISTiledMapServiceLayer' || type === 'ArcGISTiledImageServiceLayer'
    const imagery = /\/ImageServer$/i.test(url)
    const subs = arr(layer.layers).map(obj)
    const subDefs = subs.map((s) => obj(s.layerDefinition))
    if (type === 'ArcGISMapServiceLayer' && (Array.isArray(layer.visibleLayers) || subs.some((s) => typeof s.defaultVisibility === 'boolean' || typeof s.visibility === 'boolean'))) {
      lines.push({ kind: 'changed', text: "The map's own choice of which sublayers to show does not come across. The service draws its default sublayers." })
    }
    // One line for each thing lost, however many sublayers the map sets it on.
    const hasFilter = (d: Obj): boolean => !['', '1=1'].includes(oneLineFilter(d.definitionExpression))
    const filtered = subDefs.filter(hasFilter).length
    if (filtered || hasFilter(def) || hasFilter(layer)) {
      lines.push({ kind: 'dropped', text: `The map's filter on ${filtered > 1 ? `${filtered} of its sublayers` : filtered ? 'one of its sublayers' : imagery ? 'this imagery' : 'this service'}. The service draws everything it holds.` })
    }
    if (subDefs.some((d) => isObj(d.drawingInfo)) || (!imagery && isObj(def.drawingInfo))) {
      lines.push({ kind: 'dropped', text: "The map's own drawing of its sublayers, with any labels. The service draws them its own way." })
    }
    if ([layer, ...subs].some((s) => isObj(s.popupInfo) && s.disablePopup !== true)) {
      lines.push({ kind: 'dropped', text: 'Its pop-ups. Talus draws this service as pictures, which do not answer a click.' })
    }
    if (layer.renderingRule != null || layer.mosaicRule != null || layer.bandIds != null || (imagery && isObj(def.drawingInfo))) {
      lines.push({ kind: 'dropped', text: "The map's rendering, mosaic or band settings for this imagery. The service draws its default picture." })
    }
  } else if (type === 'WebTiledLayer') {
    if (!(url.includes('{z}') && url.includes('{x}') && url.includes('{y}'))) {
      return leaveOut('Its tile address has no level, column and row markers.')
    }
    const sr = obj(obj(layer.tileInfo).spatialReference)
    const why = tileProblem(num(sr.latestWkid) ?? num(sr.wkid) ?? 3857, layer.tileInfo)
    if (why) return leaveOut(`${why}.`)
    plan.externalKind = 'xyz'
  } else if (type === 'GeoJSON') {
    plan.externalKind = 'geojson'
    plan.probe = 'geojson'
  } else {
    return leaveOut(`It is a kind of layer Talus does not read (${sourceKind}).`)
  }
  plan.url = url
  if (pageIsHttps && url.toLowerCase().startsWith('http://')) {
    lines.push({ kind: 'changed', text: 'Its address is plain http. A browser on a page served over https will refuse to load it.' })
  }

  const vector = plan.externalKind === 'arcgis-feature' || plan.externalKind === 'geojson'
  if (vector) {
    const where = oneLineFilter(def.definitionExpression)
    const drawing = obj(def.drawingInfo)
    // A map writes a layer's transparency as its opacity or, with its drawing, as a percentage.
    const transparency = num(layer.opacity) === null ? num(drawing.transparency) : 0
    const seeThrough = plan.opacity < 1 || (transparency ?? 0) > 0
    if (seeThrough) lines.push(NO_TRANSPARENCY)
    plan.opacity = 1
    plan.raw = {
      renderer: drawing.renderer,
      popupInfo: layer.popupInfo,
      disablePopup: layer.disablePopup === true,
      labelingInfo: drawing.labelingInfo,
      showLabels: layer.showLabels === true,
      fieldConfigurations: def.fieldConfigurations ?? layer.fieldConfigurations,
      transparencyOfServer: !seeThrough && transparency === null,
    }
    if (where && where !== '1=1') {
      if (plan.externalKind === 'geojson') plan.raw.filter = where
      else if (where.length > MAX_WHERE || hasControl(where)) {
        lines.push({ kind: 'dropped', text: "The layer's filter: it is longer than Talus keeps, or holds characters a filter cannot. The whole layer is drawn." })
      } else {
        plan.where = where
        lines.push({ kind: 'kept', text: "The layer's filter, as written. Its own server applies it.", referenceOnly: true })
      }
    }
    const display = def.displayFilterInfo ?? layer.displayFilterInfo
    if (isObj(display) && ![def, layer].some((o) => o.disableDisplayFilter === true || o.displayFilterEnabled === false)) {
      lines.push({ kind: 'dropped', text: 'Its display filter, which hides some features in ArcGIS. Talus draws them all.' })
    }
  }
  // Settings Talus has no place for, named when the map uses them.
  if (isObj(def.featureReduction) || isObj(layer.featureReduction)) lines.push({ kind: 'dropped', text: 'Clustering. Every feature is drawn by itself.' })
  if ((num(layer.refreshInterval) ?? 0) > 0) lines.push({ kind: 'dropped', text: plan.externalKind === 'arcgis-feature' ? 'Its refresh interval. A reference layer is read again whenever the map moves.' : 'Its refresh interval. Talus does not read this layer again at set times.', referenceOnly: true })
  const effect = Array.isArray(layer.effect) ? layer.effect.length > 0 : layer.effect != null && layer.effect !== ''
  if (effect || isObj(layer.featureEffect) || isObj(def.featureEffect) || (typeof layer.blendMode === 'string' && layer.blendMode !== 'normal')) lines.push({ kind: 'dropped', text: 'Its visual effect or blend mode.' })
  if (isObj(layer.customParameters)) lines.push({ kind: 'dropped', text: 'Extra parameters the map sent with every request. They are not stored.' })
  if (isObj(layer.timeAnimation) || layer.timeAnimation === true || layer.visibilityTimeExtent != null) lines.push({ kind: 'dropped', text: 'Its time settings.' })
  return plan
}

/**
 * Step 1. Read the document and decide what each layer could become. Throws `WebMapImportError` for a
 * document that is not a web map. `pageIsHttps` says whether Talus itself is served over https;
 * `ownHosts` are this Talus server's own hosts (the portal's and the API's, with any port), which no
 * imported layer may name.
 */
export function planWebMapImport(doc: unknown, item: WebMapItemInfo = {}, pageIsHttps = true, ownHosts: string[] = []): WebMapPlan {
  const own = ownHosts.map(sameHostKey)
  if (!isObj(doc)) throw new WebMapImportError('This is not an ArcGIS web map: the file does not hold a JSON object.')
  if (isObj(doc.error) && !('operationalLayers' in doc)) {
    throw new WebMapImportError('ArcGIS answered with an error instead of a map. The map may not be shared with everyone.')
  }
  if (!Array.isArray(doc.operationalLayers)) {
    throw new WebMapImportError('This is not an ArcGIS web map: it has no list of layers. An app, a dashboard or a scene is not a web map.')
  }
  const mapLines: ReportLine[] = []

  // ArcGIS lists layers bottom first; a Talus map lists the top layer first.
  const flat: Flat[] = []
  flatten(doc.operationalLayers, NO_GROUP, 0, flat)
  flat.reverse()

  const layers: LayerPlan[] = []
  let kept = 0
  flat.forEach((f, i) => {
    const plan = planLayer(f, `L${i}`, pageIsHttps, own)
    if (plan.externalKind !== null) {
      if (kept >= MAX_LAYERS) {
        plan.externalKind = null
        plan.probe = null
        plan.lines.push({ kind: 'dropped', text: `A Talus map holds ${MAX_LAYERS} layers, and this one is past that.` })
      } else kept++
    }
    layers.push(plan)
  })

  // The servers the kept layers call, for the person to see before any is contacted.
  const byHost = new Map<string, HostEntry>()
  for (const l of layers) {
    if (l.externalKind === null || !l.url) continue
    // Read exactly as kept: a marker can only be in the path, so the server named here is the one asked.
    const u = new URL(l.url)
    const host = u.host.toLowerCase()
    const entry = byHost.get(host) ?? { host, layers: 0, inside: classifyHost(u.hostname) === 'inside', blocked: false }
    entry.layers++
    if (pageIsHttps && u.protocol === 'http:') entry.blocked = true
    byHost.set(host, entry)
  }

  const basemap = pickBasemap(doc.baseMap, mapLines)

  const viewpoint = obj(obj(doc.initialState).viewpoint)
  const viewNamed = isObj(viewpoint.targetGeometry)
  const docView = viewOf(viewpoint.targetGeometry)
  const area = docView ? null : itemExtent(item.extent)
  const initialView = docView ?? (area && viewForExtent(area))
  if (docView && (num(viewpoint.rotation) ?? 0) % 360 !== 0) mapLines.push({ kind: 'dropped', text: 'The turn of its starting view. A Talus map opens with north up.' })

  const bookmarks = readBookmarks(doc.bookmarks, mapLines)

  const tables = arr(doc.tables).length
  if (tables) mapLines.push({ kind: 'dropped', text: `${tables} table${tables === 1 ? '' : 's'}. A table on a Talus map is a Talus table: import the data, then add it to the map.` })
  if (isObj(obj(doc.widgets).timeSlider) || isObj(doc.timeSlider)) mapLines.push({ kind: 'dropped', text: "The map's time slider." })
  if (isObj(doc.presentation)) mapLines.push({ kind: 'dropped', text: "The map's presentation slides." })

  const title = cleanText(item.title, MAX_TITLE) || 'Imported web map'
  const description = cleanText(item.snippet, Infinity) // cut to fit beside the credits, once they are known

  const credit = cleanText(item.accessInformation, MAX_DESCRIPTION)

  return { title, description, basemap, initialView, viewNamed, viewFromItem: area !== null, credit, bookmarks, layers, hosts: [...byHost.values()], mapLines }
}

/** A map item's extent as ArcGIS lists it: [[west, south], [east, north]] in longitude and latitude. */
function itemExtent(v: unknown): [number, number, number, number] | null {
  const e = arr(v)
  const a = arr(e[0]), b = arr(e[1])
  const w = num(a[0]), s = num(a[1]), x = num(b[0]), n = num(b[1])
  if (w === null || s === null || x === null || n === null) return null
  if (!(w >= -180 && x <= 180 && s >= -90 && n <= 90 && w < x && s < n)) return null
  return [w, s, x, n]
}

// --- step 2: with what each layer's server said ------------------------------------------------------

const WHOLE_NUMBER_TYPES = new Set(['esriFieldTypeInteger', 'esriFieldTypeSmallInteger', 'esriFieldTypeBigInteger', 'esriFieldTypeOID'])
const DECIMAL_TYPES = new Set(['esriFieldTypeDouble', 'esriFieldTypeSingle'])
const NUMBER_TYPES = new Set([...WHOLE_NUMBER_TYPES, ...DECIMAL_TYPES])

const ESRI_FAMILY: Record<string, 'point' | 'line' | 'polygon'> = {
  esriGeometryPoint: 'point', esriGeometryMultipoint: 'point',
  esriGeometryPolyline: 'line', esriGeometryPolygon: 'polygon',
  Point: 'point', MultiPoint: 'point', LineString: 'line', MultiLineString: 'line',
  Polygon: 'polygon', MultiPolygon: 'polygon',
}

function familyOf(geometryType: unknown): 'point' | 'line' | 'polygon' | undefined {
  return typeof geometryType === 'string' && Object.hasOwn(ESRI_FAMILY, geometryType) ? ESRI_FAMILY[geometryType] : undefined
}

/** Match a field name from the map against the server's own list without regard to case; the
 *  server's spelling is the one kept. null = the layer has no such field, or Talus cannot keep its name. */
function fieldNamed(name: unknown, fields: ServerField[]): string | null {
  if (typeof name !== 'string' || name === '' || name.length > MAX_FIELD_NAME) return null
  const want = name.toLowerCase()
  return fields.find((f) => f.name.toLowerCase() === want)?.name ?? null
}

/** Whether the layer does have this field, under a name longer than a Talus map keeps. */
function nameTooLong(name: unknown, fields: ServerField[]): boolean {
  if (typeof name !== 'string' || name.length <= MAX_FIELD_NAME) return false
  const want = name.toLowerCase()
  return fields.some((f) => f.name.toLowerCase() === want)
}

/** What becomes of a pop-up title that a Talus map cannot hold. True of a reference layer and of a copy,
 *  which Talus titles by different things. */
export const OWN_TITLE = 'Talus gives the pop-up a title of its own, which you can change under Popup.'

const LONG_NAME = `longer than the ${MAX_FIELD_NAME} characters Talus keeps`

/**
 * A GeoJSON layer's filter as Talus conditions, or null when it says more than they can. No server
 * applies a filter to a GeoJSON address, so Talus has to do it, and it can when the filter is plain
 * comparisons of a field with a value, all of which must hold.
 */
export function simpleConditions(where: string, fields: ServerField[]): FilterCondition[] | null {
  if (where.length > MAX_WHERE || hasControl(where)) return null
  const tokens = where.match(/'(?:[^']|'')*'|"[^"]+"|[A-Za-z_][\w.]*|-?\d+(?:\.\d+)?|<>|!=|>=|<=|=|[(),]|\S/g) ?? []
  const out: FilterCondition[] = []
  let at = 0
  /** The next value, as Talus writes it, if it is of the field's own kind. */
  const value = (field: ServerField): string | null => {
    const t = tokens[at++] ?? ''
    if (NUMBER_TYPES.has(field.type ?? '')) return /^-?\d/.test(t) ? String(Number(t)) : null
    // A list of values is kept with commas between them and the spaces around them trimmed.
    const text = t.startsWith("'") ? t.slice(1, -1).replaceAll("''", "'") : ''
    return field.type === 'esriFieldTypeString' && text !== '' && text === text.trim() && !text.includes(',') ? text : null
  }
  function condition(): boolean {
    if (tokens[at] === '(') {
      at++
      return all() && tokens[at++] === ')'
    }
    const name = fieldNamed((tokens[at++] ?? '').replaceAll('"', ''), fields)
    const field = fields.find((f) => f.name === name)
    if (!field) return false
    const sign = (tokens[at++] ?? '').toUpperCase()
    if (sign === 'IN') {
      const list: string[] = []
      if (tokens[at++] !== '(') return false
      do {
        const v = value(field)
        if (v === null) return false
        list.push(v)
      } while (tokens[at++] === ',')
      out.push({ field: field.name, op: 'in', value: list.join(',') })
      return tokens[at - 1] === ')'
    }
    const op = ({ '=': 'eq', '<>': 'ne', '!=': 'ne', '>=': 'gte', '<=': 'lte' } as const)[sign]
    const v = value(field)
    // Talus compares text in the browser's order, which is not the order a database keeps it in.
    // And it keeps a field named "id" as text, whatever it held, to know the features by.
    const ordered = NUMBER_TYPES.has(field.type ?? '') && field.name !== 'id'
    if (!op || v === null || ((op === 'gte' || op === 'lte') && !ordered)) return false
    out.push({ field: field.name, op, value: v })
    return true
  }
  function all(): boolean {
    for (;;) {
      if (!condition()) return false
      if ((tokens[at] ?? '').toUpperCase() !== 'AND') return true
      at++
    }
  }
  const whole = all() && at === tokens.length
  return whole && out.length <= MAX_FILTERS ? out : null
}

/** What a pop-up and a table lose of the words and formats the map sets for its fields. */
function readFieldWords(plan: LayerPlan, fields: ServerField[], visible: Obj[], lines: ReportLine[]): void {
  const settings = arr(plan.raw.fieldConfigurations).filter(isObj)
  if (visible.some((f) => isObj(f.format)) || settings.some((c) => isObj(c.fieldFormat))) {
    lines.push({ kind: 'changed', text: "Number and date formats set in the map were left out. Numbers show as they are stored, and dates in each viewer's own format." })
  }
  // ArcGIS copies each field's own display name into the map, so only a name that differs from it
  // was typed by the map's author.
  const renamed = new Set<string>()
  for (const [raw, label] of [...visible.map((f) => [f.fieldName, f.label]), ...settings.map((c) => [c.name, c.alias])]) {
    const name = fieldNamed(raw, fields)
    if (name === null || typeof label !== 'string' || label.trim() === '') continue
    if (label !== raw && label !== name && label !== fields.find((x) => x.name === name)?.alias) renamed.add(name)
  }
  const n = renamed.size
  if (n) lines.push({ kind: 'changed', text: `The new name${n === 1 ? '' : 's'} the map gives ${n} field${n === 1 ? '' : 's'} ${n === 1 ? 'is' : 'are'} not kept.` })
}

/** The words the report counts a pop-up's fields in. A copy that holds fewer of them corrects the count. */
export const visibleFields = (n: number): string => `${n} visible field${n === 1 ? '' : 's'}`

function readPopup(plan: LayerPlan, fields: ServerField[], hasAttachments: boolean, lines: ReportLine[]): WebMapPopupConfig | undefined {
  if (plan.raw.disablePopup) {
    lines.push({ kind: 'kept', text: 'Pop-ups are off for this layer, as in the ArcGIS map.' })
    return { enabled: false }
  }
  if (!isObj(plan.raw.popupInfo)) {
    lines.push({ kind: 'changed', text: 'The map holds no pop-up settings for this layer. Talus shows its own pop-up, with every field.', fromFields: 'list' })
    readFieldWords(plan, fields, [], lines)
    return undefined
  }
  const info = plan.raw.popupInfo
  const out: WebMapPopupConfig = { enabled: true }

  // The title. A map can set one field's value as a pop-up's title; where it sets none, Talus picks one
  // (a feature's number on a reference layer, the display field on a Talus layer) and shows the layer's
  // name above it. A title that names exactly one field gives that field; any fixed words around it are
  // left out. Fixed words alone are often the layer's name, and then nothing is lost.
  const title = typeof info.title === 'string' ? info.title.trim() : ''
  const named = [...title.matchAll(/\{([^{}]+)\}/g)].map((m) => m[1].trim())
  const titleField = named.length === 1 && !named[0].toLowerCase().startsWith('expression/') ? fieldNamed(named[0], fields) : null
  if (titleField) {
    out.titleField = titleField
    if (title.replace(/\{[^{}]+\}/, '').trim() !== '') {
      lines.push({ kind: 'changed', text: `The pop-up's title keeps the field ${quote(titleField)}. The fixed words around it were left out.`, fromFields: 'title' })
    }
  } else if (named.length === 1 && nameTooLong(named[0], fields)) {
    lines.push({ kind: 'changed', text: `The pop-up's title is a field whose name is ${LONG_NAME}. ${OWN_TITLE}` })
  } else if (named.length === 1 && !named[0].toLowerCase().startsWith('expression/')) {
    lines.push({ kind: 'changed', text: `The pop-up's title is a field the layer does not have. ${OWN_TITLE}` })
  } else if (named.length > 0) {
    lines.push({ kind: 'changed', text: `The pop-up's title joins several fields or uses an expression, which Talus cannot build. ${OWN_TITLE}` })
  } else if (title !== '' && title.toLowerCase() !== plan.title.toLowerCase()) {
    lines.push({ kind: 'changed', text: `The pop-up's title is fixed words of its own. ${OWN_TITLE}` })
  }

  // The field lists: ArcGIS's newer pop-ups are made of parts, each list of fields one of them, and a
  // part with no list of its own shows the pop-up's main one. Older pop-ups have the main one alone.
  const elements = arr(info.popupElements).filter(isObj)
  const lists = elements.filter((e) => e.type === 'fields')
  const infos = (lists.length ? lists.map((e) => (Array.isArray(e.fieldInfos) ? e.fieldInfos : info.fieldInfos)) : [info.fieldInfos]).flatMap(arr).filter(isObj)
  const hasText = (typeof info.description === 'string' && info.description.trim() !== '') || elements.some((e) => e.type === 'text')
  const visible = infos.filter((f) => f.visible !== false)
  const names: string[] = []
  let expressions = 0
  let missing = 0
  let long = 0
  for (const f of visible) {
    const raw = typeof f.fieldName === 'string' ? f.fieldName : ''
    if (raw.toLowerCase().startsWith('expression/')) {
      expressions++
      continue
    }
    const name = fieldNamed(raw, fields)
    if (nameTooLong(raw, fields)) long++
    else if (name === null) missing++
    else if (!names.includes(name)) names.push(name)
  }
  if (infos.length > 0 && names.length === 0) {
    out.fields = []
    lines.push(visible.length
      ? { kind: 'changed', text: 'The pop-up lists no fields in Talus.', fromFields: 'list' }
      : { kind: 'kept', text: 'The pop-up, with no fields listed.', fromFields: 'list' })
  } else if (infos.length > 0) {
    if (names.length > MAX_POPUP_FIELDS) {
      lines.push({ kind: 'changed', text: `The pop-up lists ${names.length} fields. A Talus pop-up keeps the first ${MAX_POPUP_FIELDS}.`, fromFields: 'list' })
      names.length = MAX_POPUP_FIELDS
    }
    out.fields = names.map((name) => ({ name }))
    const n = visibleFields(names.length)
    // A pop-up of custom text, or of parts with no list among them, has a list of fields in the map all
    // the same, which ArcGIS does not show.
    lines.push(lists.length === 0 && (hasText || elements.length > 0)
      ? { kind: 'changed', text: `In ArcGIS this pop-up shows no list of fields. In Talus it lists the map's ${n}.`, fromFields: 'list' }
      : { kind: 'kept', text: `The pop-up's ${n}, in order.`, fromFields: 'list' })
    if (lists.length > 1) lines.push({ kind: 'changed', text: `The pop-up's ${lists.length} lists of fields are one list in Talus.`, fromFields: 'list' })
  } else {
    lines.push({ kind: 'changed', text: 'The map names no fields for this pop-up. In Talus it lists every field.', fromFields: 'list' })
  }
  if (expressions || arr(info.expressionInfos).length || elements.some((e) => e.type === 'expression')) lines.push({ kind: 'dropped', text: 'What the pop-up works out by an Arcade expression. Talus runs no expressions.' })
  if (missing) lines.push({ kind: 'dropped', text: `${missing} pop-up field${missing === 1 ? '' : 's'}: the layer's server lists no such field.` })
  if (long) lines.push({ kind: 'dropped', text: `${long} pop-up field${long === 1 ? '' : 's'} with a name ${LONG_NAME}.` })
  if (hasText) lines.push({ kind: 'dropped', text: "The pop-up's custom text. A Talus pop-up is a title and a list of fields." })
  if (arr(info.mediaInfos).length || elements.some((e) => e.type === 'media')) lines.push({ kind: 'dropped', text: "The pop-up's charts and images." })
  // ArcGIS switches attachments on in every pop-up; it is a loss only where the layer has some.
  if (hasAttachments && (info.showAttachments === true || elements.some((e) => e.type === 'attachments'))) lines.push({ kind: 'dropped', text: 'Attachments in the pop-up.' })
  if (isObj(info.relatedRecordsInfo) || elements.some((e) => e.type === 'relationship')) lines.push({ kind: 'dropped', text: 'Related records in the pop-up.' })
  readFieldWords(plan, fields, visible, lines)
  return out
}

function readLabels(plan: LayerPlan, fields: ServerField[], ofServer: unknown, lines: ReportLine[]): WebMapLabelConfig | undefined {
  if (!plan.raw.showLabels) return undefined
  // Labels the map only switches on are the ones set on the layer's server.
  const own = arr(plan.raw.labelingInfo).filter(isObj)
  const classes = own.length ? own : arr(ofServer).filter(isObj)
  if (classes.length === 0) return undefined // ArcGIS has none to draw either
  const first = classes[0]
  if (typeof first.where === 'string' && first.where.trim() !== '') {
    lines.push({ kind: 'dropped', text: 'Labels: the map labels only some features, by a filter Talus labels cannot carry.' })
    return undefined
  }
  const arcade = typeof obj(first.labelExpressionInfo).expression === 'string' ? (obj(first.labelExpressionInfo).expression as string) : ''
  const legacyValue = typeof obj(first.labelExpressionInfo).value === 'string' ? (obj(first.labelExpressionInfo).value as string) : ''
  const legacy = typeof first.labelExpression === 'string' ? first.labelExpression : ''
  const m =
    /^\s*\$feature\.([A-Za-z_][A-Za-z0-9_]*)\s*$/.exec(arcade) ??
    /^\s*\$feature\[\s*["']([^"']+)["']\s*\]\s*$/.exec(arcade) ??
    /^\s*\{([^{}]+)\}\s*$/.exec(legacyValue) ??
    /^\s*\[([^[\]]+)\]\s*$/.exec(legacy)
  const field = m ? fieldNamed(m[1].trim(), fields) : null
  if (!field) {
    lines.push({
      kind: 'dropped',
      text: m && nameTooLong(m[1].trim(), fields)
        ? `Labels: they show a field whose name is ${LONG_NAME}.`
        : m
          ? 'Labels: they show a field the layer does not have.'
          : 'Labels: their text is not one field. Talus labels show one field and run no expressions.',
    })
    return undefined
  }
  const symbol = obj(first.symbol)
  const font = obj(symbol.font)
  const out: WebMapLabelConfig = { field }
  const pt = num(font.size)
  if (pt !== null) out.size = Math.max(8, Math.min(32, Math.round((pt * 4) / 3)))
  const color = esriColor(symbol.color)
  if (color) out.color = color.hex
  const halo = esriColor(symbol.haloColor)
  if (halo) out.haloColor = halo.hex
  if (font.weight === 'bold' || font.weight === 'bolder') out.bold = true
  const lo = num(first.minScale)
  if (lo !== null && lo > 0) {
    const z = round2(scaleToZoom(lo))
    if (z > 0 && z <= 24) out.minZoom = z
  }
  lines.push({ kind: 'kept', text: `Labels, showing the field ${quote(field)}.`, fromFields: 'labels' })
  if (fields.find((x) => x.name === field)?.type === 'esriFieldTypeDate') {
    lines.push({ kind: 'changed', text: `The labels on ${quote(field)} show a long number: its server sends a date that way, and a reference layer's labels show what it sends.`, referenceOnly: true })
  }
  if ((num(first.maxScale) ?? 0) > 0) lines.push({ kind: 'dropped', text: 'The scale past which its labels stop. A Talus label has only a zoom where it starts.', fromFields: 'labels' })
  if (classes.length > 1) lines.push({ kind: 'dropped', text: `${classes.length - 1} more label class${classes.length === 2 ? '' : 'es'}. A Talus layer has one.`, fromFields: 'labels' })
  return out
}

/** The one colour a reference layer is drawn in, from the map's drawing or the server's own. `road` is how
 *  the person can have the colours a reference layer cannot hold, or null when there is no way. */
function readColour(renderer: unknown, index: number, lines: ReportLine[], road: string | null = 'copy the layer into Talus and style the copy'): string {
  const fallback = PALETTE[index % PALETTE.length]
  const toKeep = (what: string): string => (road ? ` To keep the ${what}, ${road}.` : '')
  const r = obj(renderer)
  const type = typeof r.type === 'string' ? r.type : ''
  // A drawing by an expression names no field.
  const on = (field: unknown): string => (typeof field === 'string' && field !== '' ? ` on ${quote(field)}` : '')
  if (arr(r.visualVariables).length) lines.push({ kind: 'dropped', text: 'Colour, size, rotation or transparency that varies by a number.', referenceOnly: true })
  if (type === 'simple') {
    const c = symbolColor(r.symbol)
    if (c === 'unseen') {
      lines.push({ kind: 'changed', text: "ArcGIS draws nothing for its symbol, which has no fill and no line. Talus draws it, in one of Talus's colours.", referenceOnly: true })
      return fallback
    }
    if (c) {
      lines.push({ kind: 'kept', text: 'Its colour.', referenceOnly: true })
      return c
    }
    lines.push({ kind: 'changed', text: "Its symbol is a picture or another kind Talus cannot read. It is drawn in one of Talus's colours.", referenceOnly: true })
    return fallback
  }
  if (type === 'uniqueValue') {
    const n = arr(r.uniqueValueGroups).reduce((sum: number, g) => sum + arr(obj(g).classes).length, 0) || arr(r.uniqueValueInfos).length
    lines.push({ kind: 'changed', text: `It is coloured by category in ArcGIS (${n} categor${n === 1 ? 'y' : 'ies'}${on(r.field1)}). A reference layer is one colour in Talus.${toKeep('categories')}`, referenceOnly: true })
    return fallback
  }
  if (type === 'classBreaks') {
    const n = arr(r.classBreakInfos).length
    lines.push({ kind: 'changed', text: `It is coloured by number range in ArcGIS (${n} range${n === 1 ? '' : 's'}${on(r.field)}). A reference layer is one colour in Talus.${toKeep('ranges')}`, referenceOnly: true })
    return fallback
  }
  if (type === 'heatmap') {
    lines.push({ kind: 'changed', text: 'It is a heat map in ArcGIS. Talus draws its features as plain points in one colour.', referenceOnly: true })
    return fallback
  }
  if (type !== '') {
    lines.push({ kind: 'changed', text: `Its ArcGIS drawing (${cleanText(type, 30)}) has no match in Talus. It is drawn in one colour.`, referenceOnly: true })
    return fallback
  }
  return fallback
}

/**
 * Step 2. `facts[key]` is what the server of layer `key` said, for every layer whose plan asked
 * (`probe` not null). `newId` makes the map's key for a reference layer ("ext_" and eight hex digits).
 */
export function finishWebMapImport(plan: WebMapPlan, facts: Record<string, LayerFacts>, newId: () => string): WebMapImport {
  const ops: WebMapOperationalLayer[] = []
  const copyable: CopyCandidate[] = []
  const reportLayers: ImportReportLayer[] = []
  const credits: string[] = []
  let creditCut = false
  const addCredit = (text: string): void => {
    const credit = cleanText(text, MAX_CREDIT)
    if (credit !== text) creditCut = true
    if (credit && !credits.includes(credit)) credits.push(credit)
  }
  addCredit(plan.credit)
  const boxes: [number, number, number, number][] = []
  let vectorIndex = 0

  for (const l of plan.layers) {
    const lines = [...l.lines]
    const leaveOut = (why: string): void => {
      lines.push({ kind: 'dropped', text: why })
      reportLayers.push({ title: l.title, sourceKind: l.sourceKind, became: null, lines })
    }
    if (l.externalKind === null || !l.url) {
      reportLayers.push({ title: l.title, sourceKind: l.sourceKind, became: null, lines })
      continue
    }
    const f = l.probe === null ? undefined : facts[l.key]
    if (l.probe !== null && (f === undefined || !f.ok)) {
      leaveOut(`Its server could not be read (${cleanText(f && !f.ok ? f.reason : 'no answer', 160)}). It may need a sign-in, be switched off, or not allow other websites to read it.`)
      continue
    }
    const ok = f && f.ok ? f : undefined
    let kind: ExternalKind = l.externalKind
    let url = l.url
    const op: WebMapOperationalLayer = { kind: 'external', visible: l.visible, title: l.title }
    let candidate: CopyCandidate | null = null

    if (kind === 'arcgis-feature') {
      const family = familyOf(ok?.geometryType)
      if (!family) {
        leaveOut('It has no shapes Talus draws (a table, or a geometry type Talus does not have).')
        continue
      }
      if (ok?.supportsGeojson !== true) {
        leaveOut('Its server cannot answer in GeoJSON (an older ArcGIS Server), which a Talus reference layer needs.')
        continue
      }
      const fields = (ok.fields ?? []).filter((x) => typeof x.name === 'string' && x.name !== '')
      op.geometryType = family
      // A Talus layer holds one point for each feature, so a copy of these would take in nothing.
      const manyPoints = ok.geometryType === 'esriGeometryMultipoint'
      op.color = readColour(l.raw.renderer ?? ok.renderer, vectorIndex++, lines, manyPoints ? null : undefined)
      if (l.where) op.where = l.where
      const popup = readPopup(l, fields, ok.hasAttachments === true, lines)
      if (popup) op.popup = popup
      const labels = readLabels(l, fields, ok.labelingInfo, lines)
      if (labels) op.labels = labels
      const coded = fields.filter((x) => x.coded).map((x) => x.name)
      if (coded.length) lines.push({ kind: 'dropped', text: `The words for its codes, in ${coded.length === 1 ? 'the field' : `${coded.length} fields:`} ${cleanText(coded.join(', '), 160)}. Talus shows each code as it is stored, where ArcGIS can show the words for it.` })
      if (l.raw.transparencyOfServer && (ok.transparency ?? 0) > 0) lines.push(NO_TRANSPARENCY)
      if (manyPoints) lines.push({ kind: 'changed', text: 'Each of its features is a set of points. A Talus layer holds one point for each feature, so this layer can be drawn from its server but not copied into Talus.' })
      else candidate = {
        externalId: '', title: l.title, url, where: l.where, geometryType: family,
        renderer: l.raw.renderer ?? ok.renderer,
        dateFields: fields.filter((x) => x.type === 'esriFieldTypeDate').map((x) => x.name),
        wholeNumberFields: fields.filter((x) => WHOLE_NUMBER_TYPES.has(x.type ?? '')).map((x) => x.name),
        decimalFields: fields.filter((x) => DECIMAL_TYPES.has(x.type ?? '')).map((x) => x.name),
        textFields: fields.filter((x) => x.type === 'esriFieldTypeString').map((x) => x.name),
        fields: fields.filter((x) => !/Geometry|Blob|Raster|XML/i.test(x.type ?? '')).map((x) => x.name),
        withDisplayName: fields.filter((x) => x.alias !== undefined && x.alias.trim() !== '' && x.alias !== x.name).map((x) => x.name),
        objectIdField: fields.find((x) => x.type === 'esriFieldTypeOID')?.name,
        hasAttachments: ok.hasAttachments === true,
        hasZ: ok.hasZ === true,
        hasM: ok.hasM === true,
      }
    } else if (kind === 'geojson') {
      // No service stands behind a GeoJSON address, so the map holds the only drawing, filter, pop-up
      // and labels there are.
      const fields = ok?.fields ?? []
      op.geometryType = familyOf(ok?.geometryType) ?? 'point'
      op.color = readColour(l.raw.renderer, vectorIndex++, lines, 'bring it into Talus with Import in the Catalog (choose A web address) and style that layer')
      if (l.raw.filter) {
        const filters = simpleConditions(l.raw.filter, fields)
        if (filters) op.filters = filters
        lines.push(filters
          ? { kind: 'kept', text: "The layer's filter, as a Talus filter you can change under Filter." }
          : { kind: 'dropped', text: "The layer's filter. Talus filters a GeoJSON layer itself, by plain comparisons joined with AND, and cannot hold this one. Every feature is drawn." })
      }
      const popup = readPopup(l, fields, false, lines)
      if (popup) op.popup = popup
      const labels = readLabels(l, fields, undefined, lines)
      if (labels) op.labels = labels
    } else if (kind === 'arcgis-image') {
      const why = tileProblem(ok?.tileWkid, ok?.tileInfo)
      if (l.tiled && why === null) {
        kind = 'xyz'
        url = `${url}/tile/{z}/{y}/{x}`
        if (url.length > MAX_URL) {
          leaveOut('Its tile address is longer than Talus keeps.')
          continue
        }
      } else if (ok?.canExport !== true) {
        leaveOut(l.tiled
          ? `${why}, and its server ${ok?.pictureAsked ? 'gave no picture when it was asked for one' : 'does not draw pictures on request'}.`
          : 'Its server will not draw pictures on request.')
        continue
      } else if (l.tiled) {
        lines.push({ kind: 'changed', text: `${why}. Talus asks its server to draw each picture instead, which is slower.` })
      }
      op.opacity = l.opacity
    } else {
      op.opacity = l.opacity // xyz
    }

    op.externalId = newId()
    op.externalKind = kind
    op.url = url
    if (candidate) copyable.push({ ...candidate, externalId: op.externalId })
    // The scale range: what the map sets, where a 0 means it took the limit off; else what is set on a
    // feature layer's own server; and always inside the range of the groups it was in.
    const ofServer = { min: (l.scales.min === null && ok?.minScale) || 0, max: (l.scales.max === null && ok?.maxScale) || 0 }
    const own = kind === 'arcgis-feature' ? commonScales(l.scales, ofServer) : l.scales
    const scales = commonScales(own, l.groupScales)
    const range = scaleRangeToZoom(scales.min, scales.max)
    if (range.min !== null) op.visibleMinZoom = range.min
    if (range.max !== null) op.visibleMaxZoom = range.max
    if (range.bad) lines.push({ kind: 'dropped', text: 'Its scale range: it could not be turned into a zoom range.' })
    else if (range.min !== null || range.max !== null) {
      const whose = l.groupScales.min || l.groupScales.max ? "Its scale range, inside its group's," : kind === 'arcgis-feature' && (ofServer.min || ofServer.max) ? 'The scale range set on its own server,' : 'Its scale range,'
      lines.push({ kind: 'kept', text: `${whose} as a zoom range.` })
    }
    ops.push(op)
    addCredit(cleanText(ok?.copyright, MAX_DESCRIPTION) || l.credit)
    if (ok?.extent4326) boxes.push(ok.extent4326)
    reportLayers.push({ externalId: op.externalId, title: l.title, sourceKind: l.sourceKind, became: KIND_WORDS[kind], lines })
  }

  const mapLines = [...plan.mapLines]
  let initialView = plan.initialView
  const noView = plan.viewNamed ? "The map's starting view is in a coordinate system the browser cannot convert." : 'The document names no starting view.'
  if (initialView === null && boxes.length) {
    const box: [number, number, number, number] = [
      Math.min(...boxes.map((b) => b[0])), Math.min(...boxes.map((b) => b[1])),
      Math.max(...boxes.map((b) => b[2])), Math.max(...boxes.map((b) => b[3])),
    ]
    initialView = viewForExtent(box)
    mapLines.push({ kind: 'changed', text: `${noView} The map opens on the area its layers cover.` })
  }
  if (initialView === null) {
    initialView = { center: [0, 20], zoom: 1.5 }
    mapLines.push({ kind: 'changed', text: `${noView} The map opens on the whole world; set the view and save.` })
  } else if (plan.viewFromItem) {
    mapLines.push(plan.viewNamed
      ? { kind: 'changed', text: `${noView} The map opens on the area ArcGIS lists for it.` }
      : { kind: 'kept', text: "The map's starting view, from the area ArcGIS lists for it, as a centre and a zoom." })
  } else if (plan.initialView !== null) {
    mapLines.push({ kind: 'kept', text: "The map's starting view, as a centre and a zoom." })
  }

  const line = credits.length ? `Credits: ${credits.join('; ')}` : ''
  // A summary too long to leave room gives way: some credits are a condition of using the layer.
  const room = MAX_DESCRIPTION - (line ? Array.from(line).length + 1 : 0)
  const summary = room > 0 ? cleanText(plan.description, room) : ''
  const description = cleanText(`${summary} ${line}`, MAX_DESCRIPTION)
  if (summary !== plan.description) {
    mapLines.push({ kind: 'changed', text: `The map's summary was ${summary ? 'cut' : 'left out'}${line ? ' to make room for the credits' : ''}. The description of a Talus map holds ${MAX_DESCRIPTION.toLocaleString()} characters.` })
  }
  if (line) {
    mapLines.push(creditCut || Array.from(line).length > MAX_DESCRIPTION
      ? { kind: 'changed', text: "The credit text of the map and its layers was added to the map's description as plain text, but not all of it fitted. Read it in ArcGIS: the end of it can be a condition of use." }
      : { kind: 'kept', text: "The credit text of the map and its layers was added to the map's description as plain text." })
  }

  const definition: WebMapDefinition = {
    version: 1,
    basemap: plan.basemap,
    operationalLayers: ops,
    initialView,
    bookmarks: plan.bookmarks,
  }
  const notes = mapLines.filter((x) => x.kind !== 'kept').length + reportLayers.reduce((n, x) => n + x.lines.filter((y) => y.kind !== 'kept').length, 0)
  return {
    title: plan.title,
    description,
    definition,
    copyable,
    report: {
      map: mapLines,
      layers: reportLayers,
      counts: { layers: reportLayers.length, cameAcross: ops.length, leftOut: reportLayers.length - ops.length, notes },
    },
  }
}

const KIND_HEAD: Record<ReportLine['kind'], string> = { kept: 'Came across', changed: 'Changed', dropped: 'Left out' }

/** The report as a plain text file the person can keep. */
export function reportText(title: string, report: ImportReport): string {
  const out: string[] = [
    `Import report: ${title}`,
    `${report.counts.layers} layer${report.counts.layers === 1 ? '' : 's'} in the ArcGIS map. ${report.counts.cameAcross} came across, ${report.counts.leftOut} left out.`,
    '',
    'The map',
  ]
  for (const l of report.map) out.push(`  ${KIND_HEAD[l.kind]}: ${l.text}`)
  for (const layer of report.layers) {
    out.push('', `${layer.title} (${layer.sourceKind})`)
    out.push(`  ${layer.became ? `Becomes: ${layer.became}.` : 'Left out of the Talus map.'}`)
    for (const l of layer.lines) out.push(`  ${KIND_HEAD[l.kind]}: ${l.text}`)
  }
  return out.join('\n') + '\n'
}

// --- the map's own address -------------------------------------------------------------------------

const ITEM_ID = /^[0-9a-f]{32}$/i

/**
 * Where to read a public web map from, given what the person pasted: an item page, a Map Viewer link,
 * or the map's data address itself. null = no web map id could be found in it. The answer is checked
 * like every other address: http or https, no user name or password, never this computer.
 */
export function parseWebMapAddress(raw: string): { dataUrl: string; infoUrl: string; host: string; inside: boolean } | null {
  const text = raw.trim()
  let u: URL
  try {
    u = new URL(text)
  } catch {
    return null
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return null
  if (u.username !== '' || u.password !== '') return null
  const cls = classifyHost(u.hostname)
  if (cls === 'never') return null
  let id = u.searchParams.get('webmap') ?? u.searchParams.get('id') ?? ''
  const inPath = /\/content\/items\/([0-9a-f]{32})(?:\/|$)/i.exec(u.pathname)
  if (inPath) id = inPath[1]
  if (!ITEM_ID.test(id)) return null
  // The portal's own address is everything before the part that names a page or the sharing API.
  const cut = /\/(home|apps|sharing)\//i.exec(u.pathname)
  const base = `${u.origin}${cut ? u.pathname.slice(0, cut.index) : ''}`.replace(/\/$/, '')
  const itemUrl = `${base}/sharing/rest/content/items/${id.toLowerCase()}`
  return { dataUrl: `${itemUrl}/data?f=json`, infoUrl: `${itemUrl}?f=json`, host: u.host.toLowerCase(), inside: cls === 'inside' }
}
