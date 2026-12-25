/// <reference types="node" />
// Works Import's web map source itself, from the file to "Open the map", against a made-up ArcGIS server and a
// made-up Talus. No real map, place or organization is named, and nothing is sent anywhere.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { setDrive } from '../../testing/portalModules.ts'
import type { WebMapDefinition, WebMapOperationalLayer } from '@/lib/api'

type Json = Record<string, unknown>
type Feature = { type: 'Feature'; id?: number; geometry: unknown; properties: Json }

setDrive(true)
Object.assign(globalThis, { window: { location: { host: 'talus.example.org', origin: 'https://talus.example.org', protocol: 'https:' } } })
const { mount, findAll, textOf } = await import('../../testing/standInReact.ts')
const { createElement } = await import('react')
const { useWebMapFlow } = await import('./ArcgisWebMapFlow.tsx')

/**
 * What the Import wizard draws of this source, flattened so that it can be worked button by button: the screen of
 * the step it is on, the quiet button, and the row of buttons as the shared wizard draws it (the step's own buttons,
 * then the forward button under the name the step gives it, or the last button; all off while work runs).
 */
function Dialog(props: { accessToken: string; onClose: () => void; onCreated: (mapId: string) => void }) {
  const f = useWebMapFlow({ accessToken: props.accessToken, onClose: props.onClose, onOpenMap: props.onCreated })
  const last = f.step >= f.steps.length - 1
  const forward = last
    ? createElement('button', { key: 'last', disabled: f.busy || !f.canFinish, onClick: f.finish }, f.finishLabel)
    : createElement('button', { key: 'next', disabled: f.busy || !f.canNext, onClick: f.next }, f.nextLabel ?? 'Next')
  return createElement(
    'div', { 'data-step': f.steps[f.step] ?? 'over' },
    f.body,
    createElement('button', { key: 'quiet', disabled: f.locked, onClick: f.close }, f.cancelLabel ?? 'Cancel'),
    f.actions ?? [f.extra, forward],
  )
}
const { default: FilePicker } = await import('../../components/FilePicker.tsx')

// --- the made-up servers --------------------------------------------------------------------------

const LAYER = 'https://gis.example.org/arcgis/rest/services/Works/FeatureServer/0'
const TALUS = 'http://localhost:8000'

/** What each address answers with. `asked` keeps every request, in order. */
const world = {
  describe: {} as Json,
  rows: (): Feature[] => [],
  page: 1000,
  afterPage: (): void => {},
  others: {} as Record<string, unknown>,
  refuse: ((): string | null => null) as (f: Feature) => string | null,
  columnsFail: false,
  miscount: 0, // how many more features the server counts than it gives
  asked: [] as string[],
  sent: [] as Feature[],
  style: null as Json | null,
  map: null as WebMapDefinition | null,
  columns: [] as Json[],
  /** What becomes of the map's own save: an answer in place of the ordinary one, or none. */
  save: null as (() => { status: number; body: unknown }) | null,
}

/** Source names the import door makes no field of, because a Talus layer has columns of its own by them. */
const KEPT = ['id', 'geom', 'created_at', 'created_by', 'updated_at', 'updated_by', 'row_version']

/** The type the import door gives a column, from its values, as the server does. */
function typeOf(values: unknown[]): string {
  const kinds = new Set(values.filter((v) => v != null).map((v) => (typeof v === 'number' ? 'numeric' : /^\d{4}-\d{2}-\d{2}$/.test(String(v)) ? 'date' : 'text')))
  return kinds.size === 1 ? [...kinds][0] : 'text'
}

async function answer(url: string, init?: RequestInit): Promise<{ status: number; body: unknown }> {
  world.asked.push(url)
  const u = new URL(url)
  if (url.startsWith(TALUS)) {
    const path = u.pathname
    if (path === '/import-jobs') {
      const { features } = JSON.parse(await (init?.body as File).text()) as { features: Feature[] }
      world.sent = features
      const reasons = features.map(world.refuse)
      const names = [...new Set(features.flatMap((f) => Object.keys(f.properties)))]
      const keyed = new Map<string, string>() // one field for one key: the first column to come takes it
      for (const n of names) {
        const key = n.toLowerCase().replace(/[^a-z0-9_]/g, '_').slice(0, 63).replace(/^(objectid|globalid)$/, '$1_src')
        if (!keyed.has(key) && !KEPT.includes(key)) keyed.set(key, n)
      }
      world.columns = [{ name: 'id', type: 'uuid' }, ...[...keyed].map(([name, label]) => ({ name, label, type: typeOf(features.map((f) => f.properties[label])), props: true }))]
      const failed = reasons.filter((r) => r !== null).length
      return { status: 200, body: {
        id: 'job', status: 'completed', error: null, target_layer_id: 'tal_0000000a', processed_rows: features.length, failed_rows: failed,
        inserted_rows: features.length - failed, error_sample: reasons.flatMap((reason, i) => (reason ? [{ row: i + 1, reason }] : [])),
      } }
    }
    if (path.endsWith('/columns')) return world.columnsFail ? { status: 503, body: { detail: 'x' } } : { status: 200, body: { columns: world.columns } }
    if (path.endsWith('/renderer')) world.style = JSON.parse(String(init?.body)) as Json
    if (path === '/web-maps') {
      world.map = (JSON.parse(String(init?.body)) as { definition: WebMapDefinition }).definition
      if (world.save) return world.save()
    }
    return { status: 200, body: { id: 'made' } }
  }
  if (url in world.others) return { status: 200, body: world.others[url] }
  if (!u.pathname.endsWith('/query')) return { status: 200, body: world.describe }
  const above = / > (-?\d+)$/.exec(u.searchParams.get('where') ?? '')
  const now = world.rows().filter((f) => !above || Number(f.properties.OBJECTID) > Number(above[1]))
  if (u.searchParams.get('returnCountOnly')) return { status: 200, body: { count: now.length + world.miscount } }
  if (u.searchParams.get('orderByFields')) now.sort((a, b) => Number(a.properties.OBJECTID) - Number(b.properties.OBJECTID))
  const from = Number(u.searchParams.get('resultOffset') ?? 0)
  const to = from + Math.min(world.page, Number(u.searchParams.get('resultRecordCount')))
  const body = structuredClone({ type: 'FeatureCollection', features: now.slice(from, to), ...(to < now.length ? { properties: { exceededTransferLimit: true } } : {}) })
  world.afterPage()
  return { status: 200, body }
}

globalThis.fetch = (async (url: string | URL, init?: RequestInit) => {
  const { status, body } = await answer(String(url), init)
  return { ok: status < 400, status, type: 'basic', url: String(url), headers: new Headers(), json: async () => body, text: async () => JSON.stringify(body) }
}) as typeof fetch

const FIELDS = [{ name: 'OBJECTID', type: 'esriFieldTypeOID' }, { name: 'NAME', type: 'esriFieldTypeString' }]
const point = (id: number, more: Json = {}): Feature => ({ type: 'Feature', id, geometry: { type: 'Point', coordinates: [0, 0] }, properties: { OBJECTID: id, NAME: `n${id}`, ...more } })
const points = (n: number): Feature[] => Array.from({ length: n }, (_, i) => point(i + 1))
const server = (over: Partial<typeof world> = {}, describe: Json = {}): void => {
  Object.assign(world, {
    rows: () => points(3), page: 1000, afterPage: () => {}, others: {}, refuse: () => null, columnsFail: false, miscount: 0, asked: [], sent: [], style: null, map: null, columns: [], save: null,
    describe: { geometryType: 'esriGeometryPoint', supportedQueryFormats: 'JSON, geoJSON', fields: FIELDS, ...describe }, ...over,
  })
}

// --- the dialog, worked as a person works it ----------------------------------------------------------

const turn = (): Promise<void> => new Promise((r) => setTimeout(r, 2))
const webmap = (layer: Json): Json => ({ operationalLayers: [{ layerType: 'ArcGISFeatureLayer', title: 'Hydrants', url: LAYER, ...layer }] })

function open(onClose: () => void = () => {}) {
  const draw = mount(Dialog, { accessToken: 't', onClose, onCreated: () => {} })
  const all = (type: string) => findAll(draw(), (n) => n.type === type)
  const button = (label: RegExp) => {
    const found = all('button').find((b) => label.test(textOf(b)))
    assert.ok(found, `no button ${label}`)
    return found.props as { disabled?: boolean; onClick: () => void }
  }
  return {
    draw, all, button,
    until: async (ready: () => boolean) => {
      for (let i = 0; i < 2000 && !ready(); i++) await turn()
      assert.ok(ready(), 'the dialog never got there')
    },
    choose: (doc: unknown, target: Json = {}) => {
      const input = findAll(draw(), (n) => (n.type as unknown) === FilePicker)[0] // the picker hands on the input's own change event
      const picked = Object.assign(target, { files: [new File([typeof doc === 'string' ? doc : JSON.stringify(doc)], 'map.json')], value: 'map.json' })
      ;(input?.props.onChange as (e: unknown) => void)({ target: picked })
    },
    has: (label: RegExp) => all('button').some((b) => label.test(textOf(b))),
    report: () => findAll(draw(), (n) => n.props.className === 'webmapimport__layer').map((l) => [findAll(l, (n) => n.type === 'p' || n.type === 'li').map(textOf).join('\n')].join('')),
  }
}

/** File, Continue, tick every layer that can be copied, create the map. */
async function bring(doc: unknown, { copy = true } = {}): Promise<{ text: string; ticks: number; op: WebMapOperationalLayer | undefined }> {
  const d = open()
  d.choose(doc)
  await d.until(() => d.has(/^Continue/))
  d.button(/^Continue/).onClick()
  await d.until(() => d.has(/reate the map/))
  const ticks = d.all('input').filter((n) => n.props.type === 'checkbox')
  if (copy) for (const t of ticks) (t.props.onChange as (e: unknown) => void)({ target: { checked: true } })
  if (!d.button(/reate the map/).disabled) {
    d.button(/reate the map/).onClick()
    await d.until(() => d.has(/Open the map/))
  }
  return { text: d.report().join('\n'), ticks: ticks.length, op: world.map?.operationalLayers[0] }
}

// --- a copy is whole or it is not made ----------------------------------------------------------------

test('a layer is copied, and the copy takes its place in the map', async () => {
  server()
  const { text, op } = await bring(webmap({ popupInfo: { title: '{NAME}', fieldInfos: [{ fieldName: 'NAME', visible: true }] } }))
  assert.equal(op?.kind, 'layer')
  assert.deepEqual(op?.popup, { enabled: true, titleField: 'name', fields: [{ name: 'name' }] })
  assert.match(text, /a new Talus layer, copied from its server \(3 features\)/)
  assert.equal(world.sent.length, 3)
})

test('a layer\'s server is asked with no cookie and no sign-in, and may not send the request on', async () => {
  server()
  const asked: [string, RequestInit | undefined][] = []
  const real = globalThis.fetch
  globalThis.fetch = ((url: string | URL, init?: RequestInit) => {
    if (!String(url).startsWith(TALUS)) asked.push([String(url), init])
    return real(url, init)
  }) as typeof fetch
  try {
    await bring(webmap({}))
  } finally {
    globalThis.fetch = real
  }
  assert.ok(asked.some(([url]) => url.includes('/query?')), 'the copy never read the layer')
  for (const [url, init] of asked) {
    assert.equal(init?.credentials, 'omit', url)
    assert.equal(init?.redirect, 'manual', url)
    assert.equal(init?.referrerPolicy, 'no-referrer', url)
    assert.equal(new Headers(init?.headers).has('authorization'), false, url)
  }
})

test('a copy that took in nothing is not made: the map keeps the layer it had', async () => {
  server({ refuse: () => 'Geometry type (MultiPoint) does not match column type (Point)' })
  const { text, op } = await bring(webmap({}))
  assert.equal(op?.kind, 'external')
  assert.equal(op?.url, LAYER)
  assert.match(text, /The copy into Talus was not made: Talus refused all 3 features \(Geometry type \(MultiPoint\) does not match column type \(Point\)\)\. An empty layer named “Hydrants” was left in the Catalog\. The layer stays a reference\./)
  assert.doesNotMatch(text, /a new Talus layer/)
})

test('a copy with some features refused leaves the map on the layer it had, and says how many and why', async () => {
  server({ rows: () => points(4), refuse: (f) => (f.id === 2 ? 'when: not a date' : f.id === 3 ? 'when: not a date' : null) })
  const { text, op } = await bring(webmap({}))
  assert.equal(op?.kind, 'external')
  assert.match(text, /Talus refused 2 of its 4 features \(when: not a date\)\. The 2 it took in are in the Catalog, in a layer named “Hydrants” that this map does not use\. The layer stays a reference\./)
})

test('a layer of point sets is drawn from its server and is not offered as a copy', async () => {
  server({}, { geometryType: 'esriGeometryMultipoint' })
  const { text, ticks, op } = await bring(webmap({}))
  assert.equal(ticks, 0)
  assert.equal(op?.kind, 'external')
  assert.equal(op?.geometryType, 'point')
  assert.match(text, /set of points.*can be drawn from its server but not copied into Talus/)
})

test('a layer edited while it is read loses nothing: the read goes by record number', async () => {
  let rows = points(9)
  let pages = 0
  server({
    rows: () => [...rows], page: 3,
    afterPage: () => { if (++pages === 1) rows = [...rows.filter((f) => f.id !== 1), point(10)] }, // one already read is deleted, one is added
  })
  const { op } = await bring(webmap({}))
  assert.equal(op?.kind, 'layer')
  const ids = world.sent.map((f) => f.properties.OBJECTID)
  for (const id of [2, 3, 4, 5, 6, 7, 8, 9]) assert.ok(ids.includes(id), `record ${id} is missing`)
  assert.equal(new Set(ids).size, ids.length)
})

test('a filter is kept around the record number, whatever the filter says', async () => {
  let pages = 0
  server({ rows: () => points(5), page: 2, afterPage: () => { pages++ } })
  await bring(webmap({ layerDefinition: { definitionExpression: "NAME = 'a' OR NAME = 'b  c'" } }))
  const wheres = world.asked.filter((a) => a.includes('resultRecordCount')).map((a) => new URL(a).searchParams.get('where'))
  assert.equal(wheres[0], "NAME = 'a' OR NAME = 'b  c'")
  assert.equal(wheres[1], "(NAME = 'a' OR NAME = 'b  c') AND OBJECTID > 2")
  assert.equal(pages, 4) // three pages of features, then the empty one that ends the read
})

test('a server without rising record numbers is still read whole, by place', async () => {
  // A joined layer gives one number to several rows: at once, only further on, across the edge of a page,
  // or across an edge and further on as well.
  for (const ids of [[1, 1, 2, 3, 4, 4, 5], [1, 2, 3, 3, 4, 5, 5], [1, 2, 2, 3, 4], [1, 2, 2, 3, 4, 5, 5, 6]]) {
    const rows = ids.map((id, i) => ({ ...point(id), properties: { OBJECTID: id, NAME: `row ${i}` } }))
    server({ rows: () => [...rows], page: 2 })
    const { op } = await bring(webmap({}))
    assert.equal(op?.kind, 'layer')
    assert.deepEqual(world.sent.map((f) => f.properties.NAME), rows.map((f) => f.properties.NAME))
  }
  // And one that names no record-number field at all.
  server({ rows: () => points(7), page: 3 }, { fields: [{ name: 'NAME', type: 'esriFieldTypeString' }] })
  await bring(webmap({}))
  assert.equal(world.sent.length, 7)
})

test('a layer that only lost features while it was read is copied as it now stands', async () => {
  let rows = points(6)
  let pages = 0
  server({ rows: () => [...rows], page: 3, afterPage: () => { if (++pages === 1) rows = rows.filter((f) => f.id !== 6) } })
  const { op } = await bring(webmap({}))
  assert.equal(op?.kind, 'layer')
  assert.deepEqual(world.sent.map((f) => f.id), [1, 2, 3, 4, 5])
})

test('a server that goes on counting more than it gives is not copied, and is not blamed', async () => {
  server({ rows: () => points(5), page: 3, miscount: 1 })
  const { text, op } = await bring(webmap({}))
  assert.equal(op?.kind, 'external')
  assert.match(text, /its server gave 5 features, and had first counted 6: the layer may have changed while it was read\. A copy that is not whole is not made\./)
})

// --- what a copy loses is named --------------------------------------------------------------------------

test('two columns that make one Talus name: the first keeps its own values, and the other is named', async () => {
  const long = 'WORKS.DBO.A_TABLE_WITH_A_NAME_LONG_ENOUGH_TO_FILL_A_KEY_BY_ITSELF.OWNER_ADDRESS'
  const pair = [`${long}_1`, `${long}_2`]
  server(
    { rows: () => [point(1, { [pair[0]]: '9 Elm', [pair[1]]: 'Suite 9', 'SHAPE.AREA': 1.5, SHAPE_AREA: 2.5 })] },
    { fields: [...FIELDS, ...pair.map((name) => ({ name, type: 'esriFieldTypeString' })), { name: 'SHAPE.AREA', type: 'esriFieldTypeDouble' }, { name: 'SHAPE_AREA', type: 'esriFieldTypeDouble' }] },
  )
  const { text, op } = await bring(webmap({ popupInfo: { fieldInfos: [{ fieldName: 'SHAPE_AREA' }, { fieldName: 'SHAPE.AREA' }] } }))
  assert.deepEqual(Object.keys(world.sent[0].properties), ['OBJECTID', 'NAME', pair[0], 'SHAPE.AREA'])
  assert.match(text, /Left out: 2 of its fields \(.*SHAPE_AREA\): Talus would give each the same name as another of its fields\./)
  // The pop-up row on the column left out is not pointed at the other one's values.
  assert.deepEqual(op?.popup?.fields, [{ name: 'shape_area' }])
  assert.match(text, /1 pop-up field: the copy holds no such field/)
})

test('the two names Talus changes, and ordinary joined names, are not taken for a pair', async () => {
  server({ rows: () => [point(1, { 'A.PIN': '1', 'B.PIN': '2', Notes: 'x' })] }, { fields: [...FIELDS, { name: 'A.PIN', type: 'esriFieldTypeString' }, { name: 'B.PIN', type: 'esriFieldTypeString' }, { name: 'Notes', type: 'esriFieldTypeString' }] })
  const { text } = await bring(webmap({}))
  assert.equal(Object.keys(world.sent[0].properties).length, 5)
  assert.doesNotMatch(text, /the same name as another/)
})

test('the report says which fields changed type, and speaks of a date only where the copy holds one', async () => {
  const typed = [['DONE', 'esriFieldTypeDate'], ['NEVER', 'esriFieldTypeDate'], ['COST', 'esriFieldTypeDouble'], ['FLOW', 'esriFieldTypeDouble'], ['AREA', 'esriFieldTypeDouble'], ['N', 'esriFieldTypeInteger']]
  server(
    { rows: () => [1, 2].map((i) => point(i, { DONE: Date.UTC(2024, 0, i, 23), NEVER: null, COST: null, FLOW: i, AREA: i + 0.5, N: i })) },
    { fields: [...FIELDS, ...typed.map(([name, type]) => ({ name, type }))] },
  )
  const { text } = await bring(webmap({}))
  assert.match(text, /Its date field \(DONE\) keeps the day in UTC, which can be the next day for an evening time, and loses the time of day\./)
  assert.match(text, /Talus reads a field's type from its values, so 3 fields are not of the same type on the copy: NEVER is text, COST is text, FLOW takes whole numbers only\./)
})

test('a field of codes is named as losing its words, on a reference and on a copy', async () => {
  const coded = { fields: [...FIELDS, { name: 'STATUS', type: 'esriFieldTypeString', domain: { type: 'codedValue', codedValues: [{ code: 'A', name: 'Active' }] } }, { name: 'KIND', type: 'esriFieldTypeInteger' }], typeIdField: 'KIND', types: [{ id: 1, name: 'Dry' }] }
  for (const copy of [false, true]) {
    server({ rows: () => [point(1, { STATUS: 'A', KIND: 1 })] }, coded)
    const { text } = await bring(webmap({}), { copy })
    assert.match(text, /Left out: The words for its codes, in 2 fields: STATUS, KIND\. Talus shows each code as it is stored/)
  }
  server()
  assert.doesNotMatch((await bring(webmap({}))).text, /words for its codes/)
})

test('when Talus cannot list the copy\'s fields, pop-ups that were off stay off, and no line claims what was not carried', async () => {
  server({ columnsFail: true })
  const off = await bring(webmap({ disablePopup: true }))
  assert.deepEqual(off.op, { kind: 'layer', layerId: 'tal_0000000a', visible: true, popup: { enabled: false } })
  assert.match(off.text, /Pop-ups are off for this layer/)
  assert.match(off.text, /so its style and labels were not carried\. The copy is whole; set its style on the layer, and its labels on the map\./)
  server({ columnsFail: true })
  const on = await bring(webmap({
    popupInfo: { title: 'No. {NAME}', fieldInfos: [{ fieldName: 'NAME', visible: true }] }, showLabels: true,
    layerDefinition: { drawingInfo: { labelingInfo: [{ labelExpressionInfo: { expression: '$feature.NAME' } }] } },
  }))
  assert.equal(on.op?.popup, undefined)
  assert.match(on.text, /so its style, pop-up and labels were not carried/)
  assert.doesNotMatch(on.text, /visible field|Labels, showing|title keeps the field/)
})

test('what the report said of a pop-up and labels holds only for the fields the copy has', async () => {
  const doc = webmap({
    popupInfo: { title: 'No. {ID}', fieldInfos: [{ fieldName: 'ID', visible: true }, { fieldName: 'NAME', visible: true }] }, showLabels: true,
    layerDefinition: { drawingInfo: { labelingInfo: [{ labelExpression: '[ID]', maxScale: 1000 }, {}] } },
  })
  const withId = { fields: [...FIELDS, { name: 'ID', type: 'esriFieldTypeString' }] }
  server({ rows: () => [point(1, { ID: 'a' })] }, withId)
  const { text, op } = await bring(doc)
  assert.deepEqual(op?.popup, { enabled: true, fields: [{ name: 'name' }] })
  assert.equal(op?.labels, undefined)
  // Nothing is said to have come across and then to be missing.
  assert.doesNotMatch(text, /title keeps the field|Labels, showing|its labels stop|label class|2 visible fields/)
  assert.match(text, /Came across: The pop-up's 1 visible field, in order\./)
  assert.match(text, /Left out: 1 pop-up field: the copy holds no such field\./)
  assert.match(text, /The pop-up's title field “ID” is not on the copy\. Talus gives the pop-up a title of its own, which you can change under Popup\./)
  assert.match(text, /Left out: Labels: the copy holds no field “ID”\./)
  // With no field left, the list is not said to have come across at all; the reference layer still has both.
  server({ rows: () => [point(1, { ID: 'a' })] }, withId)
  const alone = await bring(webmap({ popupInfo: { fieldInfos: [{ fieldName: 'ID', visible: true }] } }))
  assert.deepEqual(alone.op?.popup?.fields, [])
  assert.doesNotMatch(alone.text, /visible field/)
  server({ rows: () => [point(1, { ID: 'a' })] }, withId)
  const reference = (await bring(doc, { copy: false })).text
  assert.match(reference, /Came across: The pop-up's 2 visible fields, in order\./)
  assert.match(reference, /Came across: Labels, showing the field “ID”\./)
})

test("a copy's fields go by their own names, and the report says whose display names were left", async () => {
  const fields = [FIELDS[0], { name: 'NAME', type: 'esriFieldTypeString', alias: 'NAME' }, { name: 'PIPE_DIAM', type: 'esriFieldTypeDouble', alias: 'Pipe diameter (in)' }, { name: 'ID', type: 'esriFieldTypeString', alias: 'Number' }]
  const rows = () => [point(1, { PIPE_DIAM: 1.5, ID: 'a', LAID: 'x' })]
  server({ rows }, { fields })
  // "ID" makes no field, so its display name is no loss of its own.
  assert.match((await bring(webmap({}))).text, /Left out: The display name its server gives one of its fields\. The copy shows the field's own name, “PIPE_DIAM”\./)
  assert.equal(world.columns.find((c) => c.name === 'pipe_diam')?.label, 'PIPE_DIAM')
  server({ rows }, { fields: [...fields, { name: 'LAID', type: 'esriFieldTypeString', alias: 'Laid in' }] })
  const renamed = { popupInfo: { fieldInfos: [{ fieldName: 'PIPE_DIAM', label: 'Width' }, { fieldName: 'LAID', label: 'Year' }] } }
  const both = (await bring(webmap(renamed))).text
  // A name given in the map is kept by neither; what is shown instead is not the same on a copy and on a reference.
  assert.match(both, /Changed: The new names the map gives 2 fields are not kept\./)
  assert.doesNotMatch(both, /the server's own name/)
  assert.match(both, /Left out: The display names its server gives 2 of its fields\. The copy shows the fields' own names, such as “PIPE_DIAM”\./)
  server({ rows }, { fields })
  assert.doesNotMatch((await bring(webmap({}), { copy: false })).text, /display name/)
  server()
  assert.doesNotMatch((await bring(webmap({}))).text, /display name/)
})

test('a feature whose shape holds nothing is left out and counted, as one with no shape is', async () => {
  const empty = (geometry: unknown, i: number): Feature => ({ ...point(i + 4), geometry })
  const shapes = [null, {}, { type: 'Polygon', coordinates: [] }, { type: 'MultiPolygon', coordinates: [[], [[]]] }, { type: 'Point', coordinates: ['NaN', 'NaN'] }]
  server({ rows: () => [...points(3), ...shapes.map(empty)], refuse: (f) => (f.id && f.id > 3 ? 'missing or unsupported geometry' : null) })
  const { text, op } = await bring(webmap({}))
  assert.equal(op?.kind, 'layer')
  assert.deepEqual(world.sent.map((f) => f.id), [1, 2, 3])
  assert.match(text, /copied from its server \(3 features\)/)
  assert.match(text, /Changed: 5 features with no shape are not in the copy\./)
  server({ rows: () => shapes.map(empty) })
  assert.match((await bring(webmap({}))).text, /The copy into Talus was not made: none of its features has a shape\./)
})

test('heights and measures are named as left out of a copy, and a transparency its server sets of either', async () => {
  const said = async (describe: Json, copy = true) => {
    server({}, describe)
    return (await bring(webmap({}), { copy })).text
  }
  assert.match(await said({ hasZ: true, hasM: true }), /Left out: The heights \(Z\) and measures \(M\) of its shapes\. Talus does not keep them\./)
  assert.match(await said({ hasZ: true, hasM: false }), /Left out: The heights \(Z\) of its shapes\./)
  assert.match(await said({ hasM: true }), /Left out: The measures \(M\) of its shapes\./)
  for (const none of [await said({ hasZ: false }), await said({ hasZ: true }, false)]) assert.doesNotMatch(none, /of its shapes/)
  for (const copy of [true, false]) assert.match(await said({ drawingInfo: { transparency: 60 } }, copy), /Left out: Its transparency\./)
})

test("when Talus's answer to the save is lost, the map is not said to be unmade", async () => {
  const error = async (save: () => { status: number; body: unknown }, copy = false): Promise<string> => {
    server({ save })
    const d = open()
    d.choose(webmap({}))
    await d.until(() => d.has(/^Continue/))
    d.button(/^Continue/).onClick()
    await d.until(() => d.has(/reate the map/))
    if (copy) (d.all('input').find((n) => n.props.type === 'checkbox')?.props.onChange as (e: unknown) => void)({ target: { checked: true } })
    d.button(/reate the map/).onClick()
    const shown = () => textOf(findAll(d.draw(), (n) => n.props.className === 'sign-form__error'))
    await d.until(() => shown() !== '')
    assert.equal(d.button(/^Create the map/).disabled, false)
    return shown()
  }
  const lost = 'Talus did not answer, so the map may or may not have been made. Look for it in the Catalog before you try again.'
  assert.equal(await error(() => { throw new TypeError('Failed to fetch') }), lost)
  assert.ok(world.map, 'the made-up Talus had saved it')
  // A server in between that lost Talus, or waited too long for it, does not know either.
  for (const status of [502, 504]) assert.equal(await error(() => ({ status, body: {} })), lost)
  assert.equal(await error(() => { throw new TypeError('Failed to fetch') }, true), `${lost} The layers already copied are in the Catalog.`)
  // A refusal by Talus itself is an answer.
  for (const status of [403, 422, 503]) assert.equal(await error(() => ({ status, body: { detail: 'not now' } })), 'The map was not made: not now')
})

// --- what a layer's own server says ------------------------------------------------------------------------

test("a layer takes the scale range and the labels its server sets, where the map leaves them to it", async () => {
  server({}, { minScale: 9027.977411, effectiveMinScale: 18055.954822, maxScale: 0, drawingInfo: { labelingInfo: [{ labelExpression: '[NAME]', symbol: {} }] } })
  const { text, op } = await bring(webmap({ showLabels: true }), { copy: false })
  assert.equal(op?.visibleMinZoom, 14)
  assert.equal(op?.visibleMaxZoom, undefined)
  assert.equal(op?.labels?.field, 'NAME')
  assert.match(text, /The scale range set on its own server, as a zoom range/)
})

const CACHE = 'https://gis.example.org/arcgis/rest/services/Aerial/ImageServer'
const EXPORT = `${CACHE}/exportImage?bbox=0%2C0%2C10%2C10&size=16%2C16&f=json`
const tiled = (describe: Json, others: Json = {}) => {
  server({ others: { [`${CACHE}?f=json`]: { fullExtent: { xmin: 0, ymin: 0, xmax: 10, ymax: 10, spatialReference: { wkid: 102100 } }, ...describe }, ...others } })
  return bring({ operationalLayers: [{ layerType: 'ArcGISTiledImageServiceLayer', title: 'Aerial', url: CACHE }] }, { copy: false })
}

test('a tiled service Talus cannot draw as tiles is drawn on request only if it does draw when asked', async () => {
  const raw = { capabilities: 'Image,Tilemap', tileInfo: { rows: 512, cols: 512, format: 'LERC', spatialReference: { wkid: 102100 } } }
  const draws = await tiled(raw, { [EXPORT]: { href: 'https://gis.example.org/out.png' } })
  assert.equal(draws.op?.externalKind, 'arcgis-image')
  assert.match(draws.text, /Its tiles are 512 pixels across, where Talus draws tiles of 256\. Talus asks its server to draw each picture instead, which is slower\./)
  const refuses = await tiled(raw, { [EXPORT]: { error: { message: 'not supported' } } })
  assert.equal(refuses.op, undefined)
  assert.match(refuses.text, /Its tiles are 512 pixels across, where Talus draws tiles of 256, and its server gave no picture when it was asked for one\./)
  // A list of abilities that names only the tiles is not one that draws, and is not asked.
  const only = await tiled({ ...raw, capabilities: 'Tilemap' })
  assert.equal(only.op, undefined)
  assert.match(only.text, /and its server does not draw pictures on request\./)
  assert.ok(!world.asked.some((a) => a.includes('exportImage')))
})

test('a GeoJSON layer keeps its filter, colour, pop-up and labels, read from the features themselves', async () => {
  const url = 'https://gis.example.org/open/trees.geojson'
  server({ others: { [url]: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [0, 0] }, properties: { Status: 'PUBLIC', height: 4 } }, { type: 'Feature', geometry: null, properties: { Status: null, height: 5.5 } }] } } })
  const { text, op, ticks } = await bring({ operationalLayers: [{
    layerType: 'GeoJSON', title: 'Trees', url, showLabels: true, popupInfo: { title: '{STATUS}', fieldInfos: [{ fieldName: 'height' }, { fieldName: 'gone' }] },
    layerDefinition: { definitionExpression: "STATUS = 'PUBLIC' AND (height >= 4.0)", drawingInfo: { renderer: { type: 'simple', symbol: { type: 'esriSMS', color: [255, 0, 0, 255] } }, labelingInfo: [{ labelExpressionInfo: { expression: '$feature.Status' } }] } },
  }] })
  assert.equal(ticks, 0)
  assert.equal(op?.color, '#ff0000')
  assert.deepEqual(op?.filters, [{ field: 'Status', op: 'eq', value: 'PUBLIC' }, { field: 'height', op: 'gte', value: '4' }])
  assert.deepEqual(op?.popup, { enabled: true, titleField: 'Status', fields: [{ name: 'height' }] })
  assert.equal(op?.labels?.field, 'Status')
  assert.match(text, /Came across: The layer's filter, as a Talus filter/)
})

// --- the dialog's own manners --------------------------------------------------------------------------------

test('reading can be left at any moment, and then no more servers are asked; copying cannot', async () => {
  server()
  const hold: (() => void)[] = []
  const real = globalThis.fetch
  globalThis.fetch = (async (url: string | URL, init?: RequestInit) => {
    await new Promise<void>((r) => hold.push(r))
    return real(url as string, init)
  }) as typeof fetch
  try {
    let closed = 0
    const d = open(() => { closed++ })
    d.choose({ operationalLayers: Array.from({ length: 9 }, (_, i) => ({ layerType: 'ArcGISFeatureLayer', title: `L${i}`, url: `${LAYER.slice(0, -1)}${i}` })) })
    await d.until(() => d.has(/^Continue/))
    d.button(/^Continue/).onClick()
    await d.until(() => hold.length === 4)
    assert.equal(d.button(/^Cancel$/).disabled, false)
    d.button(/^Cancel$/).onClick()
    assert.equal(closed, 1)
    hold.splice(0).forEach((go) => go())
    for (let i = 0; i < 20; i++) await turn()
    assert.equal(world.asked.length, 4) // the five not yet asked never are

    const busy = open()
    busy.choose(webmap({}))
    await busy.until(() => busy.has(/^Continue/))
    busy.button(/^Continue/).onClick()
    await busy.until(() => hold.length === 1)
    hold.splice(0).forEach((go) => go())
    await busy.until(() => busy.has(/^Create the map/))
    busy.button(/^Create the map/).onClick()
    await busy.until(() => hold.length === 1)
    assert.equal(busy.button(/^Cancel$/).disabled, true) // held: neither Cancel, the close button nor Escape closes it
    // A name typed now would be lost, since the map is being made with the one it had.
    assert.equal(busy.all('input').find((n) => n.props['aria-label'] === 'Name')?.props.disabled, true)
    hold.splice(0).forEach((go) => go())
    await busy.until(() => busy.has(/Open the map/))
  } finally {
    globalThis.fetch = real
  }
})

test('a file corrected and chosen again is read again', async () => {
  server()
  const d = open()
  const input: Json = {}
  d.choose('{ not json', input)
  await d.until(() => findAll(d.draw(), (n) => n.props.className === 'sign-form__error').length > 0)
  assert.equal(input.value, '') // or choosing the same file again is no change to the browser
})

// --- the servers are agreed to before any is asked ------------------------------------------------------

test('reading the map asks none of its servers; the report is reached only by the press that says it asks them', async () => {
  server()
  const d = open()
  const step = () => d.draw().props['data-step']
  assert.equal(step(), 'Map')
  assert.equal(d.button(/^Read the map$/).disabled, true, 'nothing to read yet')
  d.choose(webmap({}))
  await d.until(() => step() === 'Servers')
  for (let i = 0; i < 10; i++) await turn()
  assert.deepEqual(world.asked, [], 'the map was read from the file: no server has been asked anything')
  assert.equal(step(), 'Servers', 'and it waits there')
  // The step's one forward button names what it does; there is no plain Next and no way to the report beside it.
  assert.deepEqual(d.all('button').map((b) => textOf(b)), ['Cancel', 'Continue: ask these servers'])
  assert.match(textOf(d.draw()), /This map calls this server\. Continue only if you expect it\./)
  assert.match(textOf(d.draw()), /gis\.example\.org, 1 layer/)
  d.button(/^Continue: ask these servers$/).onClick()
  await d.until(() => step() === 'Report')
  const after = world.asked as string[]
  assert.ok(after.length > 0 && after.every((u) => u.startsWith('https://gis.example.org/')), 'only then, and only the server that was shown')
})

test('Back from the report drops the servers’ answers: going forward again is the same question', async () => {
  server()
  const { useWebMapFlow: use } = await import('./ArcgisWebMapFlow.tsx')
  let flow: ReturnType<typeof use> | undefined
  const draw = mount((p: { accessToken: string }) => {
    flow = use({ accessToken: p.accessToken, onClose: () => {}, onOpenMap: () => {} })
    return createElement('div', null, flow.body)
  }, { accessToken: 't' })
  const picker = () => findAll(draw(), (n) => (n.type as unknown) === FilePicker)[0]
  ;(picker().props.onChange as (e: unknown) => void)({ target: { files: [new File([JSON.stringify(webmap({}))], 'map.json')], value: 'map.json' } })
  for (let i = 0; i < 200 && (draw(), flow?.step) !== 1; i++) await turn()
  flow?.next()
  for (let i = 0; i < 2000 && (draw(), flow?.step) !== 2; i++) await turn()
  assert.equal(flow?.step, 2)
  assert.equal(flow?.size, 'lg', 'the report has the wide dialog')
  flow?.back()
  draw()
  assert.equal(flow?.step, 1, 'back on the question')
  assert.equal(flow?.nextLabel, 'Continue: ask these servers')
  flow?.back()
  draw()
  assert.equal(flow?.step, 0, 'and from there back to the address or the file')
  assert.equal(flow?.dirty, false)
})
