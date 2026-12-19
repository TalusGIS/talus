/// <reference types="node" />
import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'

import type { FilterCondition } from '../../lib/api/client.ts'
import {
  externalExtent4326, fetchExternalAllFeatures, fetchExternalColumns, fetchExternalLayerColumnsSoon, fetchExternalRowCount, fetchExternalViewport, newestOnly, questionOf, searchExternalLayers, type ExternalLayerSpec, type ExternalProbe,
} from './addFromUrl.ts'

// A made-up ArcGIS layer of points with ids 1 to `holds`, behind a server with rules of its own.

interface Rules {
  holds: number
  /** The server's own page limit, and whether it tells it. */
  limit?: number
  tells?: boolean
  /** How the server picks a page for an area: it looks at so many records, then leaves out the ones outside. */
  inside?: (id: number) => boolean
  /** Whether it says there is more; some never do. */
  flags?: boolean
  count?: number | null
  alwaysMore?: boolean
  /** What the server gives at most, where that is less than the limit it tells. */
  gives?: number
  /** What each row is, where the id alone does not say it. */
  row?: (n: number) => GeoJSON.Feature
  /** A server that does not read the offset. */
  pages?: boolean
  /** The page that fails. */
  failsAt?: number
  /** What becomes of the question what the layer is. */
  describes?: (answer: unknown) => Promise<unknown>
}

let layers = 0
let asked: URL[] = []

function serve({ holds, limit = 2000, tells = true, inside = () => true, flags = true, count = holds, alwaysMore = false, gives = limit, row, pages = true, failsAt, describes }: Rules): string {
  asked = []
  const feature = (id: number): GeoJSON.Feature => ({ type: 'Feature', id, geometry: { type: 'Point', coordinates: [0, 0] }, properties: { OBJECTID: id, SEEN: Date.UTC(2024, 0, 1) } })
  globalThis.fetch = (async (address: string | URL) => {
    const url = new URL(String(address))
    const q = url.searchParams
    let body: unknown
    if (!url.pathname.endsWith('/query')) {
      if (!tells) return { ok: false, status: 500, json: async () => ({}) }
      if (describes) return { ok: true, status: 200, json: () => describes({ maxRecordCount: limit, fields: [] }) }
      body = { maxRecordCount: limit, fields: [{ name: 'SEEN', alias: 'Seen on', type: 'esriFieldTypeDate' }, { name: 'NAME', type: 'esriFieldTypeString' }] }
    } else if (q.get('returnCountOnly')) {
      body = count === null ? { error: { message: 'no' } } : { count }
    } else {
      asked.push(url)
      if (asked.length === failsAt) return { ok: false, status: 502, json: async () => ({}) }
      const from = pages ? Number(q.get('resultOffset')) : 0
      const to = from + Math.min(limit, gives, Number(q.get('resultRecordCount')))
      const ids = Array.from({ length: Math.max(0, Math.min(to, holds) - from) }, (_, i) => from + i + 1)
      body = { type: 'FeatureCollection', features: ids.filter((id) => !q.get('geometry') || inside(id)).map(row ?? feature), ...(flags && (to < holds || alwaysMore) ? { properties: { exceededTransferLimit: true } } : {}) }
    }
    return { ok: true, status: 200, json: async () => structuredClone(body) }
  }) as typeof fetch
  return `https://gis.example.org/arcgis/rest/services/Works${layers++}/FeatureServer/0` // a new address: what a server says of itself is kept
}

const spec = (url: string): ExternalLayerSpec => ({ externalId: 'ext_00000001', externalKind: 'arcgis-feature', url, title: 'T' })
const probe = (url: string): ExternalProbe => ({ externalKind: 'arcgis-feature', url, title: 'T', extent4326: null, featureCount: null, dateFields: ['SEEN'] })
const view = (url: string, cap = 2000) => fetchExternalViewport(spec(url), '-1,-1,1,1', cap, {})
const idsOf = (features: GeoJSON.Feature[]) => features.map((f) => f.id as number)

test('a server whose own page limit is low loses nothing, on the map or in a copy', async () => {
  for (const [holds, limit] of [[900, 500], [1500, 300], [400, 500], [2000, 1000]]) {
    for (const tells of [true, false]) {
      const url = serve({ holds, limit, tells })
      const { fc, capped } = await view(url)
      assert.equal(fc.features.length, holds, `${holds} by ${limit}, ${tells ? 'limit told' : 'limit not told'}`)
      assert.equal(capped, false)
      assert.equal((await fetchExternalAllFeatures(probe(url))).features.length, holds)
    }
  }
})

test('the map asks for no more than the server gives, and says when there is more than it holds', async () => {
  const url = serve({ holds: 2600, limit: 500 })
  const { fc, capped } = await view(url)
  assert.equal(fc.features.length, 2000)
  assert.equal(capped, true)
  // The first question of all does not wait to hear the limit.
  assert.deepEqual(asked.map((u) => u.searchParams.get('resultRecordCount')), ['1000', '500', '500', '500'])
  asked = []
  await view(url)
  assert.deepEqual(asked.map((u) => u.searchParams.get('resultRecordCount')), ['500', '500', '500', '500'])
  // Pages that do not add up to what the map holds: never more than that, and said.
  for (const holds of [2600, 2050]) {
    const odd = await view(serve({ holds, limit: 300 }))
    assert.deepEqual([odd.fc.features.length, odd.capped], [2000, true])
  }
})

test('an empty or thin page that says there is more is not the end', async () => {
  // The area holds records 1,901 to 2,600 alone; the server looks at a thousand records for each page.
  const url = serve({ holds: 2600, limit: 1000, inside: (id) => id > 1900 })
  const { fc, capped } = await view(url)
  assert.deepEqual(idsOf(fc.features), Array.from({ length: 700 }, (_, i) => 1901 + i))
  assert.equal(capped, false)
  // Two in every page of a thousand: the read goes on past the thousand looked at, not past the two.
  const thin = await view(serve({ holds: 10000, limit: 1000, inside: (id) => id % 500 === 0 }))
  assert.equal(thin.fc.features.length, 20)
  assert.equal(thin.capped, false)
  assert.equal(asked.length, 11) // one more than it takes, to learn how the server counts
  const thinner = await view(serve({ holds: 60000, limit: 1000, inside: (id) => id % 1000 === 0 }))
  assert.equal(thinner.fc.features.length, 60)
  assert.equal(thinner.capped, false)
})

test('a server that says "more" for ever is left, and the map says there may be more', async () => {
  const url = serve({ holds: 10, alwaysMore: true })
  const { fc, capped } = await view(url)
  assert.equal(fc.features.length, 10)
  assert.equal(capped, true)
  assert.ok(asked.length <= 25, `${asked.length} requests`)
  await assert.rejects(fetchExternalAllFeatures(probe(serve({ holds: 10, count: 12, alwaysMore: true }))), /gave 10 of the 12 features it counted/)
})

test('a feature that comes twice is drawn once; two rows that share a number are both kept', async () => {
  const url = serve({ holds: 6, limit: 4, tells: false, inside: (id) => id !== 2 }) // a thin page, then one that overlaps it
  const ids = idsOf((await view(url)).fc.features)
  assert.deepEqual(ids, [1, 3, 4, 5, 6])
  const real = globalThis.fetch
  globalThis.fetch = (async (a: string | URL) => {
    const res = await real(a)
    return { ...res, json: async () => {
      const body = (await res.json()) as GeoJSON.FeatureCollection
      return { ...body, features: body.features?.flatMap((f) => (f.id === 5 ? [f, { ...f, properties: { ...f.properties, OWNER: 'second' } }] : [f])) }
    } }
  }) as typeof fetch
  assert.deepEqual(idsOf((await view(url)).fc.features), [1, 3, 4, 5, 5, 6])
})

test('a one-time copy is checked against the count its server gives', async () => {
  await assert.rejects(fetchExternalAllFeatures(probe(serve({ holds: 2998, count: 2999 }))), /gave 2,998 of the 2,999 features it counted, so nothing was imported\. The layer may have changed/)
  // A server that gives no count is believed when it says there is no more.
  assert.equal((await fetchExternalAllFeatures(probe(serve({ holds: 2998, count: null })))).features.length, 2998)
  // One that never says whether there is more is read until the count is reached.
  assert.equal((await fetchExternalAllFeatures(probe(serve({ holds: 2600, limit: 1000, flags: false })))).features.length, 2600)
  const { features } = await fetchExternalAllFeatures(probe(serve({ holds: 2 })))
  assert.equal(features[0].properties?.SEEN, '2024-01-01') // dates are still turned into days
})

test("the table knows which columns are dates, and shows the server's display names", async () => {
  const { columns } = await fetchExternalColumns(spec(serve({ holds: 1 })), {})
  assert.deepEqual(columns, [{ name: 'SEEN', alias: 'Seen on', date: true }, { name: 'NAME', alias: 'NAME', date: false }])
})

test('a server that gives fewer than the limit it tells loses nothing', async () => {
  const { fc, capped } = await view(serve({ holds: 900, limit: 2000, gives: 200 }))
  assert.equal(fc.features.length, 900)
  assert.equal(capped, false)
})

test('a server that does not hand features out in pages is asked twice, not over and over', async () => {
  const { fc, capped } = await view(serve({ holds: 1000, limit: 1000, pages: false, alwaysMore: true }))
  assert.equal(fc.features.length, 1000)
  assert.equal(capped, true)
  assert.equal(asked.length, 2)
  await assert.rejects(fetchExternalAllFeatures(probe(serve({ holds: 1000, limit: 1000, count: 1500, pages: false, alwaysMore: true }))), /gave 1,000 of the 1,500/)
})

test('rows that share a number are all taken: alike in everything in a copy, unlike in shape on the map', async () => {
  const alike = (n: number): GeoJSON.Feature => ({ type: 'Feature', id: n <= 50 ? 1 : n, geometry: { type: 'Point', coordinates: [0, 0] }, properties: { KIND: 'a' } })
  assert.equal((await fetchExternalAllFeatures(probe(serve({ holds: 2600, limit: 1000, row: alike })))).features.length, 2600)
  const shapes = (n: number): GeoJSON.Feature => ({ ...alike(1), id: 0, geometry: { type: 'Point', coordinates: [n, 0] } })
  assert.equal((await view(serve({ holds: 1500, limit: 1000, row: shapes }))).fc.features.length, 1500)
  assert.equal((await view(serve({ holds: 40, row: alike }))).fc.features.length, 40) // one page never repeats itself
})

test('on the map a page that fails keeps what had come, and a copy does not', async () => {
  const { fc, capped } = await view(serve({ holds: 1500, limit: 500, failsAt: 3 }))
  assert.equal(fc.features.length, 1000)
  assert.equal(capped, true)
  await assert.rejects(view(serve({ holds: 1500, failsAt: 1 })), /HTTP 502/) // nothing came: what is drawn stays
  await assert.rejects(fetchExternalAllFeatures(probe(serve({ holds: 1500, limit: 500, failsAt: 3 }))), /HTTP 502/)
})

test('a server that never describes itself still has its layer drawn, and its pop-ups opened', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] })
  const never = () => new Promise<unknown>(() => {})
  // One page is enough: nothing is waited for.
  assert.equal((await view(serve({ holds: 300, describes: never }))).fc.features.length, 300)
  // More than one: a few seconds, once.
  const url = serve({ holds: 1500, limit: 500, describes: never })
  const first = view(url)
  for (let i = 0; i < 20; i++) await Promise.resolve()
  t.mock.timers.tick(4000)
  assert.equal((await first).fc.features.length, 1500)
  const later = view(url)
  for (let i = 0; i < 20; i++) await Promise.resolve()
  t.mock.timers.tick(0)
  assert.equal((await later).fc.features.length, 1500)
  const columns = fetchExternalLayerColumnsSoon({ ...spec(url), externalId: 'ext_0000000a' }, {})
  t.mock.timers.tick(0)
  assert.equal(await columns, null)
})

test('of two reads for one layer only the newer one counts, whichever ends last', async () => {
  const read = newestOnly()
  const drawn: string[] = []
  const ends: Record<string, (v: string) => void> = {}
  const signals: Record<string, AbortSignal> = {}
  const start = (layer: string, name: string) => read(layer, (signal) => { signals[name] = signal; return new Promise<string>((r) => { ends[name] = r }) }, (v) => drawn.push(v))
  const runs = [start('a', 'whole world'), start('b', 'other layer'), start('a', 'this view')]
  assert.deepEqual([signals['whole world'].aborted, signals['this view'].aborted, signals['other layer'].aborted], [true, false, false])
  for (const name of ['this view', 'whole world', 'other layer']) ends[name](name)
  await Promise.all(runs)
  assert.deepEqual(drawn, ['this view', 'other layer'])
  // A read that fails is the caller's to handle, and the next one is not held up by it.
  await assert.rejects(read('a', () => Promise.reject(new Error('gone')), () => {}), /gone/)
  await read('a', async () => 'again', (v) => drawn.push(v))
  assert.equal(drawn.at(-1), 'again')
})

test('a read for a view that was left stops asking', async () => {
  const url = serve({ holds: 5000, limit: 500 })
  const stop = new AbortController()
  const real = globalThis.fetch
  globalThis.fetch = (async (a: string | URL, init?: RequestInit) => {
    if (init?.signal?.aborted && String(a).includes('/query')) throw new DOMException('stopped', 'AbortError')
    const res = await real(a)
    if (asked.length === 2) stop.abort()
    return res
  }) as typeof fetch
  await assert.rejects(fetchExternalViewport(spec(url), '-1,-1,1,1', 2000, {}, undefined, stop.signal), { name: 'AbortError' })
  assert.equal(asked.length, 2)
})

test('a search result from a layer with dates carries them as dates', async () => {
  globalThis.fetch = (async (a: string | URL) => ({ ok: true, json: async () => (String(a).includes('/query')
    ? { features: [{ type: 'Feature', id: 1, geometry: null, properties: { SEEN: Date.UTC(2024, 0, 1), NAME: 'Elm' } }] }
    : { fields: [{ name: 'NAME', type: 'esriFieldTypeString' }, { name: 'SEEN', type: 'esriFieldTypeDate' }] }) })) as typeof fetch
  const [hit] = await searchExternalLayers([{ ...spec('https://gis.example.org/arcgis/rest/services/Search/FeatureServer/0'), externalId: 'ext_0000000b' }], 'elm', {}, {})
  assert.equal(hit.properties?.SEEN, '2024-01-01')
  assert.equal(hit.label, 'Elm', 'titled by its first word, not by a date')
})

// --- a GeoJSON document on its way --------------------------------------------------------------------

/** A layer of one GeoJSON document of two trees, whose every download ends when the test says so, and the
 *  map that draws it. Times are the test's own. */
function slowDocument(t: TestContext) {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] })
  const url = `https://gis.example.org/open/trees${layers++}.geojson`
  const trees = { type: 'FeatureCollection', features: ['oak', 'elm'].map((KIND, i) => ({ type: 'Feature', id: i, geometry: { type: 'Point', coordinates: [i, i] }, properties: { KIND } })) }
  const out: { comes: () => void; fails: () => void }[] = []
  globalThis.fetch = ((address: string | URL) => {
    assert.equal(String(address), url)
    return new Promise<Response>((resolve, reject) => out.push({
      comes: () => resolve({ ok: true, status: 200, json: async () => structuredClone(trees) } as Response), fails: () => reject(new TypeError('Failed to fetch')),
    }))
  }) as typeof fetch
  const layer: ExternalLayerSpec = { externalId: 'ext_0000000c', externalKind: 'geojson', url, title: 'Trees' }
  const cache: Record<string, GeoJSON.FeatureCollection> = {}
  const newest = newestOnly()
  const drawn: unknown[][] = []
  const kinds = (fc: GeoJSON.FeatureCollection) => fc.features.map((f) => f.properties?.KIND)
  return {
    layer, cache, out, drawn,
    /** The map was opened, moved or filtered. The answer says how the read ended. */
    look: (conds?: FilterCondition[]) => newest(layer.externalId, (signal) => fetchExternalViewport(layer, '-1,-1,1,1', 2000, cache, conds, signal), ({ fc }) => { drawn.push(kinds(fc)) }).then(() => 'ended', () => 'failed'),
    later: async (ms: number) => { t.mock.timers.tick(ms); for (let i = 0; i < 20; i++) await Promise.resolve() },
  }
}

test('a map moved while a GeoJSON document is on its way draws it as it comes, from one download', async (t) => {
  const d = slowDocument(t)
  const reads = [d.look()]
  await d.later(15_000)
  reads.push(d.look(), d.look([{ field: 'KIND', op: 'eq', value: 'elm' }]))
  await d.later(5_000)
  assert.equal(d.out.length, 1)
  d.out[0].comes()
  assert.deepEqual(await Promise.all(reads), ['ended', 'ended', 'ended'])
  assert.deepEqual(d.drawn, [['elm']]) // once, by the filter now in force
  await d.look()
  assert.equal(d.out.length, 1) // and from then on from what is held
  assert.deepEqual(d.drawn.at(-1), ['oak', 'elm'])
})

test('a download that fails is tried again for a read that waited for it, and by the next read when none did', async (t) => {
  const d = slowDocument(t)
  const alone = d.look()
  d.out[0].fails()
  assert.equal(await alone, 'failed')
  const [first, second, third] = [d.look(), d.look(), d.look()]
  assert.equal(d.out.length, 2)
  d.out[1].fails()
  assert.equal(await first, 'failed')
  await d.later(0)
  assert.equal(d.out.length, 3) // one more for the two that waited, not one each
  d.out[2].comes()
  assert.deepEqual([await second, await third], ['ended', 'ended'])
  assert.deepEqual(d.drawn, [['oak', 'elm']])
  // A server that is down is not asked over and over for one move of the map.
  t.mock.timers.reset()
  const gone = slowDocument(t)
  const both = [gone.look(), gone.look()]
  gone.out[0].fails()
  await gone.later(0)
  gone.out[1].fails()
  assert.deepEqual(await Promise.all(both), ['failed', 'failed'])
  assert.equal(gone.out.length, 2)
})

test('a download that hangs holds a later read for half a minute at most, and whichever ends first is drawn', async (t) => {
  const hung = slowDocument(t)
  void hung.look()
  await hung.later(10_000)
  const read = hung.look()
  await hung.later(19_000)
  assert.equal(hung.out.length, 1)
  await hung.later(1_000)
  assert.equal(hung.out.length, 2)
  hung.out[1].comes()
  assert.equal(await read, 'ended')
  assert.deepEqual(hung.drawn, [['oak', 'elm']])
  // Slow and not hung: the first download is the first to end, for a read that began long after it too.
  t.mock.timers.reset()
  const slow = slowDocument(t)
  void slow.look()
  await slow.later(40_000)
  void slow.look()
  await slow.later(0)
  await slow.later(40_000)
  const last = slow.look()
  await slow.later(0)
  assert.equal(slow.out.length, 3)
  slow.out[0].comes()
  assert.equal(await last, 'ended')
  assert.deepEqual(slow.drawn, [['oak', 'elm']])
})

test('"zoom to" and the table share the download with the map, and leave it features that can be picked', async (t) => {
  const d = slowDocument(t)
  const all = Promise.all([externalExtent4326(d.layer, d.cache), d.look(), fetchExternalRowCount(d.layer, {})])
  await d.later(0)
  assert.equal(d.out.length, 1)
  d.out[0].comes()
  assert.deepEqual(await all, [[0, 0, 1, 1], 'ended', 2])
  assert.deepEqual(d.cache[d.layer.externalId].features.map((f) => f.properties?.id), ['0', '1'])
})

// --- a server that refuses ---------------------------------------------------------------------------------

test('a refusal worded as an ordinary answer is a read that failed, not an empty area', async () => {
  const url = serve({ holds: 900, limit: 500 })
  const real = globalThis.fetch
  let refusedFrom = 1
  globalThis.fetch = (async (a: string | URL) => {
    const res = await real(a)
    return String(a).includes('geometry=') && asked.length >= refusedFrom ? { ...res, json: async () => ({ error: { code: 429, message: 'Too many requests' } }) } : res
  }) as typeof fetch
  await assert.rejects(view(url), /The service answered: Too many requests/)
  asked = []
  refusedFrom = 2 // the pages that came before it are still drawn
  const { fc, capped } = await view(url)
  assert.deepEqual([fc.features.length, capped], [500, true])
})

test('when a read fails, what is drawn stays for another view of the same question and goes for another question', async () => {
  const elm: FilterCondition[] = [{ field: 'KIND', op: 'eq', value: 'elm' }]
  const layer = spec('https://gis.example.org/arcgis/rest/services/Trees/FeatureServer/0')
  const read = newestOnly()
  let drawn = 'nothing'
  const look = (of: ExternalLayerSpec, conds: FilterCondition[] | undefined, answer: Promise<string>) =>
    read(layer.externalId, () => answer, (a) => { drawn = a }, questionOf(of, conds), () => { drawn = 'nothing' }).catch(() => {})
  const refused = () => Promise.reject(new Error('The service answered: no'))
  await look(layer, undefined, Promise.resolve('all'))
  await look(layer, undefined, refused()) // the map was moved
  await look(layer, [], refused()) // no filter, written the other way
  assert.equal(drawn, 'all')
  await look(layer, elm, refused())
  assert.equal(drawn, 'nothing', 'every tree under a filter for elms')
  await look(layer, elm, Promise.resolve('elms'))
  await look(layer, elm, refused())
  assert.equal(drawn, 'elms')
  for (const other of [{ ...layer, where: 'A = 1' }, { ...layer, url: `${layer.url.slice(0, -1)}1` }]) {
    await look(other, elm, refused())
    assert.equal(drawn, 'nothing')
    await look(layer, elm, Promise.resolve('elms'))
  }
  // A read left for a newer one says nothing of what is drawn, however it ends.
  let end: () => void = () => {}
  const left = look(layer, undefined, new Promise((_, no) => { end = () => no(new Error('stopped')) }))
  let come: (a: string) => void = () => {}
  const now = look(layer, elm, new Promise((yes) => { come = yes }))
  end()
  await left
  assert.equal(drawn, 'elms', 'taken away by a read nobody waits for')
  come('elms again')
  await now
  assert.equal(drawn, 'elms again')
})
