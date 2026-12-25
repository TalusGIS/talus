/**
 * Import's ArcGIS web map source: give a public web map's address or its JSON file, see which servers
 * it calls, then see the Talus map it becomes beside a report of what came across and what did not.
 * Nothing is made until **Create the map**.
 *
 * Three steps, and the middle one is a question. Map: the address or the file. Servers: the servers
 * the map names, which no request has gone to yet; only the press on its forward button, which says
 * what it does, sends any. Report: the map, the layers that can be copied into Talus, and the report.
 * Which step shows is read from what has been done (a map read, its servers asked), never set by
 * hand, so the report cannot be reached without the servers having been agreed to.
 *
 * Everything is read by this browser. The Talus server fetches nothing from anywhere: it is sent an
 * ordinary map, which it checks as it checks every map, and, for a layer the person chose to copy, an
 * ordinary file of features through the import door every publisher already has. The requests to
 * other people's servers carry no Talus sign-in: those servers are named by a document someone else
 * may have written, so they are plain reads with no cookies and no referrer.
 */
import { useRef, useState } from 'react'

import Callout from '@/components/Callout'
import Fold from '@/components/Fold'
import {
  ApiError,
  apiBaseAbsolute,
  createImportJob,
  createWebMap,
  fetchImportJob,
  fetchLayerColumns,
  httpNote,
  setLayerRenderer,
  type WebMapDefinition,
  type WebMapOperationalLayer,
} from '@/lib/api'
import { matchCopiedField, opForCopiedLayer, talusStyleFromEsri, twinFields, type CopiedField } from '@/features/map/arcgisStyle'
import { convertEsriDateProps } from '@/features/map/esriDates'
import {
  WebMapImportError,
  classifyHost,
  extentTo4326,
  finishWebMapImport,
  parseWebMapAddress,
  planWebMapImport,
  reportText,
  cleanText,
  tileProblem,
  visibleFields,
  type CopyCandidate,
  type LayerFacts,
  type LayerPlan,
  type ReportLine,
  type ServerField,
  type WebMapImport,
  type WebMapItemInfo,
  type WebMapPlan,
} from '@/features/map/arcgisWebMap'
import { newExternalId } from '@/features/map/addFromUrl'
import FilePicker from '@/components/FilePicker'

import type { ImportFlow } from './importFlow'

const MAX_FILE_BYTES = 5 * 1024 * 1024
/** A service's description of itself is small; anything larger is not one. */
const MAX_DESCRIPTION_BYTES = 4 * 1024 * 1024
/** A GeoJSON address is read once here only to learn its geometry type. */
const MAX_GEOJSON_BYTES = 25 * 1024 * 1024
const TIMEOUT_MS = 20_000
const AT_ONCE = 4
/** A copy reads a layer this many features at a time; the server may give fewer. */
const COPY_PAGE = 1000
const MAX_COPY_PAGE_BYTES = 64 * 1024 * 1024
/** A copy is put together in this browser before it is sent to Talus. Past this it is not tried. */
const MAX_COPY_BYTES = 400 * 1024 * 1024
/** How long a copy's import may run on the server before the dialog stops waiting for it. */
const COPY_WAIT_MS = 30 * 60 * 1000
const LARGE_COPY = 50_000

const KIND_WORDS: Record<ReportLine['kind'], string> = { kept: 'Came across', changed: 'Changed', dropped: 'Left out' }

/** Read JSON from another server: no cookies, no referrer, a time limit and a size limit.
 *  `follow` says whether the server may send the request on to another address. The map's own
 *  address, which the person typed, may; a layer's address, which came out of the document, may not:
 *  the person was shown a list of servers, and a redirect would reach one that is not on it. */
async function readJson(url: string, maxBytes: number, follow = false, size?: { bytes: number }): Promise<unknown> {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS)
  try {
    // 'manual' follows nothing and says that a redirect was asked for, so the report can say so.
    const res = await fetch(url, {
      credentials: 'omit', referrerPolicy: 'no-referrer', signal: ctrl.signal, redirect: follow ? 'follow' : 'manual',
    })
    if (res.type === 'opaqueredirect') throw new Error('it sends the request on to another address, which the import does not follow')
    if (res.url && classifyHost(new URL(res.url).hostname) === 'never') throw new Error('it sent the request somewhere it may not go')
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const declared = Number(res.headers.get('content-length') ?? '0')
    if (declared > maxBytes) throw new Error('its answer is too large')
    const text = await res.text()
    if (text.length > maxBytes) throw new Error('its answer is too large')
    if (size) size.bytes += text.length
    return JSON.parse(text) as unknown
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw new Error('its server took longer than 20 seconds to answer', { cause: err })
    if (err instanceof SyntaxError) throw new Error('its answer is not JSON', { cause: err })
    if (err instanceof TypeError) throw new Error('the browser could not reach it', { cause: err })
    throw err
  } finally {
    clearTimeout(timer)
  }
}

type Json = Record<string, unknown>
const asObj = (v: unknown): Json => (typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Json) : {})

/** ArcGIS answers some refusals with HTTP 200 and an error inside. */
function arcgisError(doc: Json): string | null {
  const e = doc.error
  if (typeof e !== 'object' || e === null) return null
  const msg = (e as Json).message
  return typeof msg === 'string' && msg !== '' ? msg : 'the service answered with an error'
}

const numberOr = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

/** The fields of a GeoJSON document, which lists none: every name its features use, typed by what the
 *  name holds when that is all numbers or all text. */
function geojsonFields(features: unknown[]): ServerField[] {
  const kinds = new Map<string, Set<string>>()
  for (const f of features) {
    for (const [name, v] of Object.entries(asObj(asObj(f).properties))) {
      const seen = kinds.get(name) ?? new Set<string>()
      if (v !== null) seen.add(typeof v)
      kinds.set(name, seen)
    }
  }
  return [...kinds].map(([name, seen]) => {
    const only = seen.size === 1 ? [...seen][0] : ''
    return { name, type: only === 'number' ? 'esriFieldTypeDouble' : only === 'string' ? 'esriFieldTypeString' : undefined }
  })
}

/** Whether a service draws a picture when it is asked for one. What it says of itself is enough for an
 *  ordinary service. One made of stored tiles may say the same and draw nothing, so it is asked for one
 *  small picture before a map is built on it. */
async function drawsOnRequest(url: string, doc: Json, ask: boolean): Promise<{ canExport: boolean; pictureAsked?: boolean }> {
  const image = /\/ImageServer$/i.test(url)
  const abilities = String(doc.capabilities ?? '').toLowerCase().split(',').map((c) => c.trim())
  if (!abilities.includes(image ? 'image' : 'map') || abilities.includes('tilesonly')) return { canExport: false }
  if (!ask) return { canExport: true }
  const area = asObj(doc.fullExtent ?? doc.extent ?? doc.initialExtent)
  const bbox = [area.xmin, area.ymin, area.xmax, area.ymax].join(',')
  try {
    const answer = asObj(await readJson(`${url}/${image ? 'exportImage' : 'export'}?${new URLSearchParams({ bbox, size: '16,16', f: 'json' })}`, MAX_DESCRIPTION_BYTES))
    return { canExport: arcgisError(answer) === null && typeof answer.href === 'string', pictureAsked: true }
  } catch {
    return { canExport: false, pictureAsked: true }
  }
}

/** Ask one layer's server what the import needs to know about it. Never throws. */
async function askLayer(layer: LayerPlan): Promise<LayerFacts> {
  try {
    if (layer.probe === 'geojson') {
      const doc = asObj(await readJson(layer.url as string, MAX_GEOJSON_BYTES))
      const features = doc.type === 'FeatureCollection' && Array.isArray(doc.features) ? (doc.features as unknown[]) : doc.type === 'Feature' ? [doc] : null
      if (features === null) return { ok: false, reason: 'the address does not hold GeoJSON features' }
      const first = features.map((f) => asObj(asObj(f).geometry).type).find((t) => typeof t === 'string')
      return { ok: true, geometryType: typeof first === 'string' ? first : undefined, fields: geojsonFields(features) }
    }
    const doc = asObj(await readJson(`${layer.url}?f=json`, MAX_DESCRIPTION_BYTES))
    const err = arcgisError(doc)
    if (err) return { ok: false, reason: err }
    const copyright = typeof doc.copyrightText === 'string' ? doc.copyrightText : undefined
    if (layer.probe === 'feature') {
      return {
        ok: true,
        geometryType: typeof doc.geometryType === 'string' ? doc.geometryType : undefined,
        supportsGeojson: String(doc.supportedQueryFormats ?? '').toLowerCase().includes('geojson'),
        fields: (Array.isArray(doc.fields) ? doc.fields : []).flatMap((f) => {
          const name = asObj(f).name
          const alias = asObj(f).alias
          const type = asObj(f).type
          // A field's codes have their words in a list of the field's own, or, for the field that sorts
          // the layer into types, in the list of types.
          const coded = asObj(asObj(f).domain).type === 'codedValue' || (name === doc.typeIdField && Array.isArray(doc.types) && doc.types.length > 0)
          return typeof name === 'string'
            ? [{ name, alias: typeof alias === 'string' ? alias : undefined, type: typeof type === 'string' ? type : undefined, coded }]
            : []
        }),
        hasAttachments: doc.hasAttachments === true,
        renderer: asObj(doc.drawingInfo).renderer,
        labelingInfo: asObj(doc.drawingInfo).labelingInfo,
        transparency: numberOr(asObj(doc.drawingInfo).transparency),
        hasZ: doc.hasZ === true,
        hasM: doc.hasM === true,
        // The range in force counts the groups the layer is in on its server; not every server gives it.
        minScale: numberOr(doc.effectiveMinScale) ?? numberOr(doc.minScale),
        maxScale: numberOr(doc.effectiveMaxScale) ?? numberOr(doc.maxScale),
        copyright,
        extent4326: extentTo4326(doc.extent),
      }
    }
    const sr = asObj(asObj(doc.tileInfo).spatialReference)
    const wkid = typeof sr.latestWkid === 'number' ? sr.latestWkid : typeof sr.wkid === 'number' ? sr.wkid : null
    const tileWkid = doc.singleFusedMapCache === true || doc.tileInfo ? wkid : null
    return {
      ok: true,
      tileWkid,
      tileInfo: doc.tileInfo,
      ...await drawsOnRequest(layer.url as string, doc, layer.tiled && tileProblem(tileWkid, doc.tileInfo) !== null),
      copyright,
      extent4326: extentTo4326(doc.fullExtent ?? doc.extent ?? doc.initialExtent),
    }
  } catch (err) {
    return { ok: false, reason: err instanceof Error ? err.message : 'it could not be read' }
  }
}

/** Ask every layer that needs asking, a few at a time, until `stopped` says nobody is waiting any more. */
async function askAll(layers: LayerPlan[], onProgress: (done: number) => void, stopped: () => boolean): Promise<Record<string, LayerFacts>> {
  const todo = layers.filter((l) => l.externalKind !== null && l.probe !== null)
  const facts: Record<string, LayerFacts> = {}
  let next = 0
  let done = 0
  const worker = async (): Promise<void> => {
    while (next < todo.length && !stopped()) {
      const layer = todo[next++]
      facts[layer.key] = await askLayer(layer)
      onProgress(++done)
    }
  }
  await Promise.all(Array.from({ length: Math.min(AT_ONCE, todo.length) }, worker))
  return facts
}

/** Words from a server or a refusal, as one sentence: cut to length, with one full stop at the end. */
const sentence = (words: string, max: number): string => `${cleanText(words, max).replace(/[.\s]+$/, '')}.`

/** "1 feature", "597 features". */
const nFeatures = (n: number): string => `${n.toLocaleString()} feature${n === 1 ? '' : 's'}`

const NOT_COPIED = 'The copy into Talus was not made:'

const queryUrl = (c: CopyCandidate, more: Record<string, string>): string =>
  `${c.url}/query?${new URLSearchParams({ where: c.where ?? '1=1', f: 'json', ...more })}`

/** How many features a copy of this layer would hold, or null when its server will not say. */
async function countFeatures(c: CopyCandidate): Promise<number | null> {
  try {
    const doc = asObj(await readJson(queryUrl(c, { returnCountOnly: 'true' }), MAX_DESCRIPTION_BYTES))
    return typeof doc.count === 'number' ? doc.count : null
  } catch {
    return null
  }
}

/** What marks a feature apart from the next, to tell a page that has come round again. */
const featureMark = (f: GeoJSON.Feature | undefined): string =>
  f === undefined ? '' : JSON.stringify([f.id ?? null, f.properties ?? null]).slice(0, 2000)

/**
 * Every feature of a layer, read one page at a time from its own server. A copy is whole or it is not
 * made: the server is asked first how many features there are, a page that comes round again stops the
 * copy, and a total short of the count stops it too. A server that will not say how many there are
 * cannot be checked as whole, so its layer is not copied.
 *
 * Where the server names its record-number field, each page asks for the numbers above the last one
 * read. Asking by place in the list ("the next ones after the first 1,000") would skip a feature
 * whenever one already read is deleted meanwhile, and the total would not show it. A server without
 * such a field is asked by place. So is one where several features share a number, as in a joined layer:
 * there a page can end between two of them. It shows in numbers that do not rise, or in a total that is
 * short, and the layer is then read by place from the start, never from where the other way had come to.
 */
async function readAllFeatures(c: CopyCandidate, say: (stage: string) => void): Promise<GeoJSON.Feature[]> {
  let expected = await countFeatures(c)
  if (expected === null) throw new Error('its server will not say how many features it holds, so a copy could not be checked as whole')
  const features: GeoJSON.Feature[] = []
  const size = { bytes: 0 }
  let lastMark = ''
  let idField = c.objectIdField
  let lastId = -Infinity
  const startByPlace = (): void => {
    idField = undefined
    features.length = 0
    size.bytes = 0
    lastMark = ''
  }
  for (;;) {
    const above = idField && features.length > 0 ? `${idField} > ${lastId}` : null
    const url = queryUrl(c, {
      outFields: '*', f: 'geojson', outSR: '4326', resultRecordCount: String(COPY_PAGE),
      ...(c.objectIdField ? { orderByFields: c.objectIdField } : {}),
      ...(above ? { where: c.where ? `(${c.where}) AND ${above}` : above } : { resultOffset: String(features.length) }),
    })
    const page = asObj(await readJson(url, MAX_COPY_PAGE_BYTES, false, size))
    const err = arcgisError(page)
    if (err) throw new Error(err)
    const got = (Array.isArray(page.features) ? page.features : []) as GeoJSON.Feature[]
    if (idField) {
      let top = lastId
      for (const f of got) {
        const id = asObj(f.properties)[idField]
        top = typeof id === 'number' && id > top ? id : NaN
      }
      if (got.length === 0 && features.length > 0 && features.length < expected) {
        // Fewer than were counted. If the layer now says this many, some were deleted while it was read, and
        // what came is the whole of it: read by record number, nothing that stayed can have been missed.
        const now = await countFeatures(c)
        if (now === features.length) {
          expected = now
          break
        }
        top = NaN
      }
      if (Number.isNaN(top)) {
        startByPlace()
        continue
      }
      lastId = top
    }
    const mark = featureMark(got[0])
    if (got.length > 0 && mark === lastMark) throw new Error('its server gave the same features twice, so it does not hand them out in pages and cannot be copied whole here')
    lastMark = mark
    features.push(...got)
    say(`read ${nFeatures(features.length)} of ${expected.toLocaleString()}`)
    if (size.bytes > MAX_COPY_BYTES) throw new Error('it is too large to copy through a browser; import it from a file instead (Catalog → Import → A file)')
    const more = (page.exceededTransferLimit ?? asObj(page.properties).exceededTransferLimit) === true
    if (got.length === 0) break
    // By record number the end is an empty page, whatever was counted: features may have come and gone
    // meanwhile. By place it is the count, unless the server says there is more.
    if (!idField && features.length >= expected && !more) break
  }
  if (features.length === 0) throw new Error('its server returned no features')
  if (features.length < expected) {
    throw new Error(`its server gave ${nFeatures(features.length)}, and had first counted ${expected.toLocaleString()}: the layer may have changed while it was read. A copy that is not whole is not made`)
  }
  return features
}

interface Copied {
  layerId: string
  inserted: number
  /** The copy's fields, or null when Talus did not list them: the copy is then kept as it is, with
   *  no style, and the map keeps Talus's own pop-up and no labels for it. */
  columns: CopiedField[] | null
  lines: ReportLine[]
}

/** Why the import refused some of its features, in its own words, each reason once. */
function reasonsOf(samples: { reason: string }[] | null): string {
  const reasons = [...new Set((samples ?? []).map((s) => cleanText(s.reason, 120)).filter((r) => r !== ''))]
  return reasons.length ? ` (${reasons.slice(0, 2).join('; ')}${reasons.length > 2 ? '; and others' : ''})` : ''
}

/** A value the import door counts as a whole number, or none. One past 32 bits it takes as a decimal. */
const wholeOrNothing = (v: unknown): boolean => v == null || (Number.isInteger(v) && Math.abs(v as number) < 2 ** 31)

/** Whether a shape's coordinates hold a point at all. A server can write a feature with no shape as a shape
 *  with nothing in it. */
const holdsPoint = (coordinates: unknown): boolean =>
  Array.isArray(coordinates) && (typeof coordinates[0] === 'number' || coordinates.some(holdsPoint))

const TYPE_WORDS: Record<string, string> = { text: 'text', numeric: 'a number', date: 'a date', 'timestamp with time zone': 'a date and time', boolean: 'yes or no' }

/** The fields that are of another type on the copy than on their own server, in words. The import door is
 *  given the values alone and reads each field's type from them, so an empty field becomes text, and a
 *  decimal one that has held only whole numbers so far takes whole numbers alone. */
function otherTypes(c: CopyCandidate, features: GeoJSON.Feature[], columns: CopiedField[]): string[] {
  const out: string[] = []
  const compare = (names: string[], expected: string): void => {
    for (const name of names) {
      const key = matchCopiedField(name, columns)
      const type = columns.find((x) => x.name === key)?.type
      if (key === null || key === 'notes' || type === undefined) continue
      if (type !== expected) out.push(`${name} is ${TYPE_WORDS[type] ?? type}`)
      else if (c.decimalFields.includes(name) && features.every((f) => wholeOrNothing(f.properties?.[name]))) out.push(`${name} takes whole numbers only`)
    }
  }
  compare(c.dateFields, 'date')
  compare([...c.wholeNumberFields, ...c.decimalFields], 'numeric')
  compare(c.textFields, 'text')
  return out
}

/**
 * Copy one layer into Talus: read every feature from its own server in this browser; hand them to the
 * ordinary import door as a new layer; then give the new layer the style its ArcGIS drawing
 * translates to. The reads carry no Talus sign-in, like every other read here. `token` gives the
 * sign-in as it is now: a copy can outlast the one it began with. Throws with a sentence when the
 * copy cannot be made; the caller keeps the layer as a reference.
 */
async function copyLayer(c: CopyCandidate, token: () => string, say: (stage: string) => void): Promise<Copied> {
  const all = await readAllFeatures(c, say)
  const lines: ReportLine[] = []
  // The import door wants a shape on every feature; one without is left out and counted.
  const features = all.filter((f) => holdsPoint(asObj(f.geometry).coordinates))
  if (features.length === 0) throw new Error('none of its features has a shape')
  if (features.length < all.length) lines.push({ kind: 'changed', text: `${nFeatures(all.length - features.length)} with no shape ${all.length - features.length === 1 ? 'is' : 'are'} not in the copy.` })
  convertEsriDateProps(features, c.dateFields)
  const twins = twinFields(c.fields)
  for (const f of features) for (const name of twins) if (f.properties) delete f.properties[name]
  if (twins.length) lines.push({ kind: 'dropped', text: `${twins.length} of its fields (${cleanText(twins.join(', '), 160)}): Talus would give ${twins.length === 1 ? 'it' : 'each'} the same name as another of its fields.` })
  if (c.hasAttachments) lines.push({ kind: 'dropped', text: 'Its attachments. A copy brings the features, not the files attached to them.' })
  if (c.hasZ || c.hasM) lines.push({ kind: 'dropped', text: `The ${c.hasZ ? 'heights (Z)' : ''}${c.hasZ && c.hasM ? ' and ' : ''}${c.hasM ? 'measures (M)' : ''} of its shapes. Talus does not keep them.` })

  say(`sending ${nFeatures(features.length)} to Talus`)
  const name = cleanText(c.title, 80) || 'Copied layer'
  const mayBeLeft = ` If a layer named “${name}” is in the Catalog, it is left from this try and may be incomplete.`
  const file = new File([JSON.stringify({ type: 'FeatureCollection', features })], `${name.replace(/[\\/:*?"<>|]+/g, '_')}.geojson`, { type: 'application/geo+json' })
  let job
  try {
    job = await createImportJob(file, { format: 'geojson', name }, token())
  } catch (err) {
    const why = err instanceof ApiError ? err.message : 'the request failed'
    // The door asks which zone a file's times are in; this dialog has no way to answer it.
    if (/time_zone/.test(why)) throw new Error(`it holds times with no zone; import it by itself (Catalog → Import → A web address), which asks which zone they are in.${mayBeLeft}`, { cause: err })
    throw new Error(`${sentence(why, 200)}${mayBeLeft}`, { cause: err })
  }
  const made = ` A layer named “${name}” was made in the Catalog and may be incomplete.`
  const until = Date.now() + COPY_WAIT_MS
  let refused = 0
  while (job.status === 'pending' || job.status === 'running') {
    if (Date.now() > until) throw new Error(`its import is still running on the Talus server.${made}`)
    await new Promise((r) => setTimeout(r, 2000))
    try {
      job = await fetchImportJob(job.id, token())
      refused = 0
    } catch (err) {
      // A passing fault is asked again. A sign-in that stays refused, or a job that is gone, is not passing.
      if (err instanceof ApiError && (err.status === 403 || err.status === 404 || (err.status === 401 && ++refused >= 5))) {
        throw new Error(`Talus stopped answering for its import (${httpNote(err)}).${made}`, { cause: err })
      }
    }
    say(`Talus has gone through ${job.processed_rows.toLocaleString()} of ${nFeatures(features.length)}`)
  }
  if (job.status !== 'completed') throw new Error(`${sentence(job.error ?? `its import ended as ${job.status}`, 200)}${made}`)

  // A copy with features missing does not take the layer's place in the map: there the layer is whole.
  if (job.inserted_rows === 0) {
    throw new Error(`Talus refused ${features.length === 1 ? 'its one feature' : `all ${nFeatures(features.length)}`}${reasonsOf(job.error_sample)}. An empty layer named “${name}” was left in the Catalog`)
  }
  if (job.failed_rows > 0) {
    throw new Error(`Talus refused ${job.failed_rows.toLocaleString()} of its ${nFeatures(features.length)}${reasonsOf(job.error_sample)}. The ${job.inserted_rows.toLocaleString()} it took in ${job.inserted_rows === 1 ? 'is' : 'are'} in the Catalog, in a layer named “${name}” that this map does not use`)
  }
  // From here the layer exists and is whole. What follows dresses it; none of it undoes the copy.
  let columns: CopiedField[] | null
  try {
    columns = (await fetchLayerColumns(job.target_layer_id, token())).columns.map((x) => ({ name: x.name, label: x.label, type: x.type, props: x.props }))
  } catch {
    columns = null
  }
  const days = c.dateFields.filter((f) => {
    const type = columns?.find((x) => x.name === matchCopiedField(f, columns ?? []))?.type
    return !twins.includes(f) && features.some((x) => x.properties?.[f] != null) && (columns === null || type === 'date')
  })
  if (days.length) lines.push({ kind: 'changed', text: `Its date field${days.length === 1 ? '' : 's'} (${cleanText(days.join(', '), 120)}) keep${days.length === 1 ? 's' : ''} the day in UTC, which can be the next day for an evening time, and lose${days.length === 1 ? 's' : ''} the time of day.` })
  const renamed = c.withDisplayName.filter((f) => !twins.includes(f) && (columns === null || matchCopiedField(f, columns) !== null))
  if (renamed.length) {
    const example = cleanText(renamed[0], 60)
    lines.push({ kind: 'dropped', text: renamed.length === 1
      ? `The display name its server gives one of its fields. The copy shows the field's own name, “${example}”.`
      : `The display names its server gives ${renamed.length} of its fields. The copy shows the fields' own names, such as “${example}”.` })
  }
  if (columns === null) return { layerId: job.target_layer_id, inserted: job.inserted_rows, columns, lines }
  const listed = columns
  const other = otherTypes(c, features, listed)
  if (other.length) lines.push({ kind: 'changed', text: `Talus reads a field's type from its values, so ${other.length === 1 ? 'one field is' : `${other.length} fields are`} not of the same type on the copy: ${cleanText(other.join(', '), 300)}.` })
  const lost = c.fields.filter((f) => !twins.includes(f) && matchCopiedField(f, listed) === null)
  if (lost.length) lines.push({ kind: 'dropped', text: `${lost.length} of its fields made no field on the copy (${cleanText(lost.join(', '), 160)}): Talus keeps those names for itself, or the import could not hold them.` })
  const style = talusStyleFromEsri(c.renderer, c.geometryType, listed, c.wholeNumberFields)
  if (style.renderer) {
    try {
      await setLayerRenderer(job.target_layer_id, style.renderer, token())
      lines.push(...style.lines)
    } catch (err) {
      lines.push({ kind: 'changed', text: `Talus did not take the copy's style (${err instanceof ApiError ? cleanText(err.message, 160) : 'the request failed'}). The copy is drawn in its plain colour.` })
    }
  } else lines.push(...style.lines)
  return { layerId: job.target_layer_id, inserted: job.inserted_rows, columns, lines }
}

export function useWebMapFlow({
  accessToken,
  onClose,
  onOpenMap,
}: {
  accessToken: string
  onClose: () => void
  /** The map was made and the person asked to open it. */
  onOpenMap: (mapId: string) => void
}): ImportFlow {
  const [address, setAddress] = useState('')
  const [plan, setPlan] = useState<WebMapPlan | null>(null)
  const [result, setResult] = useState<WebMapImport | null>(null)
  const [title, setTitle] = useState('')
  const [asked, setAsked] = useState<{ done: number; of: number } | null>(null)
  const [madeId, setMadeId] = useState<string | null>(null)
  // Which layers to copy into Talus (by the reference layer each would replace), how many features
  // each holds once asked, and what the copying is doing right now.
  const [toCopy, setToCopy] = useState<Record<string, boolean>>({})
  const [counts, setCounts] = useState<Record<string, number | null>>({})
  const [copying, setCopying] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = useRef(0) // a newer read replaces an older one still in flight
  // The sign-in as it is now. A copy can outlast the one it began with, so each call to Talus reads this.
  const tokenRef = useRef(accessToken)
  tokenRef.current = accessToken

  const reset = (): void => {
    run.current++
    setPlan(null)
    setResult(null)
    setAsked(null)
    setError(null)
    setToCopy({})
    setCounts({})
    setCopying(null)
  }

  const tickCopy = (c: CopyCandidate, on: boolean): void => {
    setToCopy((m) => ({ ...m, [c.externalId]: on }))
    if (on && !(c.externalId in counts)) void countFeatures(c).then((n) => setCounts((m) => ({ ...m, [c.externalId]: n })))
  }

  /** Step 1: the document, from wherever it came. */
  const take = (doc: unknown, item: WebMapItemInfo): void => {
    try {
      const ownHosts = [window.location.host, new URL(apiBaseAbsolute()).host]
      const p = planWebMapImport(doc, item, window.location.protocol === 'https:', ownHosts)
      setPlan(p)
      setTitle(p.title)
    } catch (err) {
      setError(err instanceof WebMapImportError ? err.message : 'The document could not be read as an ArcGIS web map.')
    }
  }

  const readAddress = async (): Promise<void> => {
    reset()
    const where = parseWebMapAddress(address)
    if (where === null) {
      setError("No web map was found in that address. Paste the map's item page or its Map Viewer link, or choose its JSON file.")
      return
    }
    const mine = ++run.current
    setBusy(true)
    try {
      const doc = await readJson(where.dataUrl, MAX_FILE_BYTES, true)
      // The title and summary are a nicety: a map imports without them.
      const item = await readJson(where.infoUrl, MAX_DESCRIPTION_BYTES, true).then(asObj, () => ({}))
      if (mine !== run.current) return
      take(doc, arcgisError(item) ? {} : item)
    } catch (err) {
      if (mine !== run.current) return
      setError(`The map could not be read from ${where.host}: ${err instanceof Error ? err.message : 'no answer'}. It may not be shared with everyone, or its portal may not let other websites read it. Its JSON file can be imported instead.`)
    } finally {
      if (mine === run.current) setBusy(false)
    }
  }

  const readFile = async (f: File | undefined): Promise<void> => {
    reset()
    if (!f) return
    if (f.size > MAX_FILE_BYTES) {
      setError('The file is larger than 5 MB; a web map document is far smaller.')
      return
    }
    let doc: unknown
    try {
      doc = JSON.parse(await f.text())
    } catch {
      setError('The file is not JSON. Choose the web map document saved from ArcGIS.')
      return
    }
    take(doc, { title: f.name.replace(/\.json$/i, '') })
  }

  /** Step 2: ask the layers' servers, then work out the map and the report. */
  const ask = async (): Promise<void> => {
    if (!plan) return
    const mine = ++run.current
    const of = plan.layers.filter((l) => l.externalKind !== null && l.probe !== null).length
    setBusy(true)
    setError(null)
    setAsked({ done: 0, of })
    try {
      const facts = await askAll(plan.layers, (done) => {
        if (mine === run.current) setAsked({ done, of })
      }, () => mine !== run.current)
      if (mine !== run.current) return
      setResult(finishWebMapImport(plan, facts, newExternalId))
    } finally {
      if (mine === run.current) setBusy(false)
    }
  }

  /** Copy each ticked layer, one after another, and put each copy in its reference layer's place.
   *  A copy that fails leaves its layer a reference, with the reason in the report. */
  const copyTicked = async (from: WebMapImport): Promise<WebMapImport> => {
    let ops = from.definition.operationalLayers
    const layers = from.report.layers.map((l) => ({ ...l }))
    const left: CopyCandidate[] = []
    for (const c of from.copyable) {
      if (!toCopy[c.externalId]) {
        left.push(c)
        continue
      }
      const entry = layers.find((l) => l.externalId === c.externalId)
      try {
        const copied = await copyLayer(c, () => tokenRef.current, (stage) => setCopying(`${c.title}: ${stage}`))
        const reference = ops.find((o) => o.externalId === c.externalId)
        if (!reference) throw new Error('its place in the map was lost')
        // With no field list there is nothing to point a pop-up or a label at: the entry carries neither.
        // Pop-ups switched off need no field, and stay off.
        const off = reference.popup?.enabled === false
        const bare: WebMapOperationalLayer = { kind: 'external', visible: reference.visible, visibleMinZoom: reference.visibleMinZoom, visibleMaxZoom: reference.visibleMaxZoom, popup: off ? { enabled: false } : undefined }
        const unlisted = copied.columns === null
        const swapped = opForCopiedLayer(unlisted ? bare : reference, copied.layerId, copied.columns ?? [])
        if (unlisted) {
          swapped.lines.push({
            kind: 'changed',
            text: `Talus did not list the copy's fields, so its style${off ? '' : ', pop-up'} and labels were not carried. The copy is whole; set its style on the layer, and its ${off ? '' : 'pop-up and '}labels on the map.`,
          })
        }
        ops = ops.map((o) => (o.externalId === c.externalId ? swapped.op : o))
        if (entry) {
          entry.externalId = undefined
          entry.became = `a new Talus layer, copied from its server (${nFeatures(copied.inserted)})`
          // What the lines above said of the pop-up and labels holds only for the fields the copy has.
          const gone = (l: ReportLine): boolean => l.fromFields !== undefined && (unlisted || swapped.lost.includes(l.fromFields))
          const had = visibleFields(reference.popup?.fields?.length ?? 0)
          const has = visibleFields(swapped.op.popup?.fields?.length ?? 0)
          const still = entry.lines.filter((l) => !l.referenceOnly && !gone(l)).map((l) => (l.fromFields === 'list' ? { ...l, text: l.text.replace(had, has) } : l))
          entry.lines = [...still, ...copied.lines, ...swapped.lines]
          if (c.where) entry.lines.push({ kind: 'kept', text: "The layer's filter: only the features it lets through were copied." })
        }
      } catch (err) {
        left.push(c)
        const why = err instanceof Error ? err.message : 'it failed'
        // True only while the layer is still a reference: a later try that copies it drops the line.
        if (entry) entry.lines = [...entry.lines.filter((l) => !l.text.startsWith(NOT_COPIED)), { kind: 'changed', text: `${NOT_COPIED} ${sentence(why, 600)} The layer stays a reference.`, referenceOnly: true }]
      }
    }
    const definition: WebMapDefinition = { ...from.definition, operationalLayers: ops }
    const notes = from.report.map.filter((x) => x.kind !== 'kept').length + layers.reduce((n, x) => n + x.lines.filter((y) => y.kind !== 'kept').length, 0)
    return { ...from, definition, copyable: left, report: { ...from.report, layers, counts: { ...from.report.counts, notes } } }
  }

  const create = async (): Promise<void> => {
    if (!result) return
    setBusy(true)
    setError(null)
    let current = result
    try {
      if (current.copyable.some((c) => toCopy[c.externalId])) {
        current = await copyTicked(current)
        // Kept at once: if the map itself is then refused, a second try must not copy the layers again.
        setResult(current)
        setToCopy({})
        setCopying(null)
      }
      const made = await createWebMap(
        { title: title.trim(), description: current.description || null, definition: current.definition },
        tokenRef.current,
      )
      setMadeId(made.id)
    } catch (err) {
      // A copy that was made left the list of layers still to copy shorter.
      const copiedSome = current.copyable.length < result.copyable.length
      // A refusal is an answer: no map was made. With no answer, or only the word of a server in between,
      // the map may have been saved and the answer lost on its way back.
      const refused = err instanceof ApiError && (err.status < 502 || err.status === 503)
      setError(`${refused ? `The map was not made: ${err.message}` : 'Talus did not answer, so the map may or may not have been made. Look for it in the Catalog before you try again.'}${copiedSome ? ' The layers already copied are in the Catalog.' : ''}`)
    } finally {
      setCopying(null)
      setBusy(false)
    }
  }

  const saveReport = (): void => {
    if (!result) return
    const blob = new Blob([reportText(title.trim() || result.title, result.report)], { type: 'text/plain' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${(title.trim() || 'web map').replace(/[\\/:*?"<>|]+/g, '_').slice(0, 80)} import report.txt`
    a.click()
    URL.revokeObjectURL(url)
  }

  const copyOf = (externalId: string | undefined): CopyCandidate | undefined =>
    externalId ? result?.copyable.find((c) => c.externalId === externalId) : undefined
  const copies = result ? result.copyable.filter((c) => toCopy[c.externalId]).length : 0
  const toContact = plan ? plan.layers.filter((l) => l.externalKind !== null).length : 0
  const leftOutEarly = plan ? plan.layers.length - toContact : 0

  // Reading can be stopped at any moment, and nothing is lost by it. Copying and saving cannot.
  const locked = busy && result !== null
  const close = (): void => {
    run.current++ // what is still being read is then for nobody
    onClose()
  }

  // ---- what each step shows --------------------------------------------------------------------------

  const mapStep = (
    <section className="modal__section">
      <Fold lead="Give a public web map’s address, or its JSON file.">
        <p>
          Talus shows the servers the map calls, then the map it would make and a report of what came across and what
          did not, before anything is made. Each layer stays on its own server and is drawn live from there, a layer of
          features in one colour, unless you choose to copy it into Talus. Your browser does the reading; the Talus
          server fetches nothing.
        </p>
      </Fold>
      <label className="sign-form__field">
        <span>Web map address</span>
        <input value={address} disabled={busy} maxLength={2000} aria-label="Web map address"
          placeholder="The map's item page or Map Viewer link"
          onChange={(e) => setAddress(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && address.trim() !== '' && !busy) void readAddress() }} />
      </label>
      <label className="sign-form__field">
        <span>Or its JSON file</span>
        <FilePicker accept=".json,application/json" disabled={busy}
          onChange={(e) => {
            const f = e.target.files?.[0]
            e.target.value = '' // choosing the same file again, once corrected, must be noticed
            if (f) void readFile(f)
          }} />
      </label>
      {busy && !plan && <p className="modal__muted">Reading the map…</p>}
    </section>
  )

  const serversStep = plan && (
    <section className="modal__section webmapimport__hosts">
      <p className="webmapimport__summary">
        <strong>{plan.title}</strong>: {plan.layers.length} layer{plan.layers.length === 1 ? '' : 's'}
        {leftOutEarly > 0 && <>, {leftOutEarly} of which Talus cannot bring across</>}.
      </p>
      {plan.hosts.length > 0 ? (
        <>
          {/* The question this step puts, in view above the list it is about. */}
          <Callout tone="warning">
            This map calls {plan.hosts.length === 1 ? 'this server' : 'these servers'}. Continue only if you expect {plan.hosts.length === 1 ? 'it' : 'them'}.
          </Callout>
          <ul>
            {plan.hosts.map((h) => (
              <li key={h.host}>
                <code>{h.host}</code>, {h.layers} layer{h.layers === 1 ? '' : 's'}
                {h.inside && <span className="webmapimport__flag"> · on a private network: only browsers on that network can draw it</span>}
                {h.blocked && <span className="webmapimport__flag"> · plain http: this browser will refuse it</span>}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p>No layer of this map can be brought across. Continue to see why.</p>
      )}
      {asked && busy && <p className="modal__muted">Asking the layers&rsquo; servers… {asked.done} of {asked.of}</p>}
    </section>
  )

  const reportStep = result && (
    <section className="modal__section webmapimport">
      <p className="webmapimport__summary">
        {madeId ? 'Made a map with ' : 'Makes a map with '}
        {result.report.counts.cameAcross} of {result.report.counts.layers} layer{result.report.counts.layers === 1 ? '' : 's'}.{' '}
        {result.report.counts.leftOut} left out. {result.report.counts.notes} thing{result.report.counts.notes === 1 ? '' : 's'} changed or left out, listed below.
      </p>
      {!madeId && (
        <label className="sign-form__field">
          <span>Name</span>
          <input value={title} maxLength={200} disabled={busy} onChange={(e) => setTitle(e.target.value)} aria-label="Name" />
        </label>
      )}
      {/* The reason the last button is off, said where it can be read. */}
      {!madeId && result.report.counts.cameAcross === 0 && <p className="modal__muted">No layer came across, so there is no map to make.</p>}
      {result.description && <p className="modal__muted">Description: {result.description}</p>}
      <div className="webmapimport__report">
        <h3>The map</h3>
        <ul>
          {result.report.map.map((l, i) => (
            <li key={i} className={`webmapimport__line webmapimport__line--${l.kind}`}><strong>{KIND_WORDS[l.kind]}:</strong> {l.text}</li>
          ))}
        </ul>
        {result.report.layers.map((layer, i) => (
          <div key={i} className="webmapimport__layer">
            <h3>{layer.title} <span className="modal__muted">({layer.sourceKind})</span></h3>
            <p className={layer.became ? undefined : 'webmapimport__line--dropped'}>
              {layer.became ? <>Becomes: {layer.became}.</> : <strong>Left out of the Talus map.</strong>}
            </p>
            {!madeId && copyOf(layer.externalId) && (
              <label className="webmapimport__copy">
                <input type="checkbox" disabled={busy} checked={toCopy[layer.externalId as string] === true}
                  onChange={(e) => tickCopy(copyOf(layer.externalId) as CopyCandidate, e.target.checked)} />
                <span>
                  Copy into Talus instead: a new Talus layer of its features, with its colours where Talus can hold
                  them. The report will say what the copy kept.
                  {toCopy[layer.externalId as string] && layer.externalId as string in counts && (
                    counts[layer.externalId as string] === null
                      ? ' Its server did not say how many features it holds.'
                      : ` ${nFeatures(counts[layer.externalId as string] as number)}.${(counts[layer.externalId as string] as number) > LARGE_COPY ? ' A copy this large is put together in this browser and can take several minutes.' : ''}`
                  )}
                </span>
              </label>
            )}
            {layer.lines.length > 0 && (
              <ul>
                {layer.lines.map((l, j) => (
                  <li key={j} className={`webmapimport__line webmapimport__line--${l.kind}`}><strong>{KIND_WORDS[l.kind]}:</strong> {l.text}</li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
    </section>
  )

  // Which step shows is what has been done so far.
  const at = result ? 2 : plan ? 1 : 0
  const steps = ['Map', 'Servers', 'Report']
  const saveButton = <button type="button" className="btn" onClick={saveReport}>Save the report (text)</button>

  return {
    steps,
    step: madeId ? steps.length : at,
    body: (
      <>
        {at === 0 ? mapStep : at === 1 ? serversStep : reportStep}
        {error && <p className="sign-form__error">{error}</p>}
        {copying && <p className="modal__muted" role="status">Copying. {copying}…</p>}
      </>
    ),
    // Back from the report asks nothing of anyone: the servers' answers are dropped, and going forward
    // again is the same press on the same question. Back from the servers drops the map that was read.
    back: () => {
      if (at === 2) {
        run.current++
        setResult(null)
        setAsked(null)
        setError(null)
        setToCopy({})
        setCounts({})
      } else reset()
    },
    next: () => void (at === 0 ? readAddress() : ask()),
    canNext: at === 0 ? address.trim() !== '' : true,
    nextLabel: at === 0 ? 'Read the map' : plan && plan.hosts.length > 0 ? 'Continue: ask these servers' : 'Continue',
    finishLabel: copies > 0 ? `Copy ${copies} layer${copies === 1 ? '' : 's'} and create the map` : 'Create the map',
    busyLabel: 'Making…',
    finish: () => void create(),
    canFinish: result !== null && title.trim() !== '' && result.report.counts.cameAcross > 0,
    extra: at === 2 ? (
      <>
        {saveButton}
        <button type="button" className="btn" disabled={busy} onClick={reset}>Start again</button>
      </>
    ) : undefined,
    actions: madeId ? (
      <>
        {saveButton}
        <button type="button" className="btn btn--primary" onClick={() => onOpenMap(madeId)}>Open the map</button>
      </>
    ) : undefined,
    cancelLabel: madeId ? 'Close' : undefined,
    dirty: !madeId && (address.trim() !== '' || plan !== null),
    busy,
    locked,
    size: at === 2 ? 'lg' : 'md',
    close,
  }
}
