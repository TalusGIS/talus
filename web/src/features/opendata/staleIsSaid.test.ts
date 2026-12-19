/// <reference types="node" />
// A page that keeps what it had, because reading it again failed, says so; and stops saying so once it is read.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, goTo, held, mount, parts, renew, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: OpenDataDetail } = await import('./OpenDataDetail.tsx')
const { default: OpenDataRasterDetail } = await import('./OpenDataRasterDetail.tsx')
const { default: RecordDetailLoader } = await import('../record-detail/RecordDetailLoader.tsx')

const dataset = {
  layerId: 'trees', rasterId: 'air', title: 'City trees', abstract: 'All trees', license: null, keywords: [], formats: ['csv'], featureCount: 12,
  updatedAt: null, geometryType: 'point', srid: 4326, bandCount: 3, thumbnailUrl: '/t.png', wmtsUrl: '/wmts', wcsUrl: null, downloadable: true, apiUrl: '/x', ogcUrl: null, ownerName: null, topicCategory: null,
}
const feature = { type: 'Feature', id: '7', geometry: null, properties: { name: 'MH-7' } }
const good = (path: string): unknown =>
  path.includes('/columns') ? { columns: [{ name: 'name', type: 'text', label: 'Name' }] }
    : path.includes('/features') ? { type: 'FeatureCollection', numberMatched: 1, numberReturned: 1, features: [feature] }
      : dataset

/** The line of a drawing: what it is about, why, and whether it is about something still shown. */
const line = (d: Drawn) => parts(d, 'ReadFailed').map((n) => [n.props.what, n.props.why, n.props.stale ?? false])
const PAGES = {
  'an Open Data layer': { draw: () => mount(OpenDataDetail, {}), what: 'This dataset', shows: (d: Drawn) => parts(d, 'DetailHero')[0]?.props.title === 'City trees', line: (d: Drawn) => d },
  'an Open Data raster': { draw: () => mount(OpenDataRasterDetail, {}), what: 'This dataset', shows: (d: Drawn) => parts(d, 'DetailHero')[0]?.props.title === 'City trees', line: (d: Drawn) => d },
  'a record on the map': {
    draw: () => mount(RecordDetailLoader, { layerId: 'trees', layerLabel: 'Trees', recordId: '7', onClose: () => {} }),
    what: 'This record',
    shows: (d: Drawn) => (parts(d, 'RecordDetail')[0]?.props.properties as { name?: string } | undefined)?.name === 'MH-7',
    line: (d: Drawn) => parts(d, 'RecordDetail')[0]?.props.notice as Drawn,
  },
}

for (const [name, page] of Object.entries(PAGES)) {
  test(`${name} that could not be read again stays, and says so until it is`, async () => {
    goTo({ layerId: 'trees', rasterId: 'air' })
    server((r) => good(r.path))
    const draw = page.draw()
    const first = await settle(draw)
    assert.ok(page.shows(first))
    assert.deepEqual(line(page.line(first)), [])
    for (const [fault, why] of [[503, 'status 503'], ['lost', 'no usable answer from the server']] as const) {
      server(() => fault)
      renew()
      let d = await settle(draw)
      assert.ok(page.shows(d))
      assert.deepEqual(line(page.line(d)), [[page.what, why, true]])
      const slow = held()
      server(async (r) => {
        await slow.answer
        return good(r.path)
      })
      act(parts(page.line(d), 'ReadFailed')[0], 'onRetry')
      d = await settle(draw)
      assert.equal(line(page.line(d)).length, 1, 'it is not read yet')
      slow.give(null)
      d = await settle(draw)
      assert.ok(page.shows(d))
      assert.deepEqual(line(page.line(d)), [])
    }
  })
}

test('an Open Data page never read gives its place to the reason, and to Loading… while it is tried again', async () => {
  goTo({ layerId: 'trees' })
  server(() => 503)
  const draw = mount(OpenDataDetail, {})
  let d = await settle(draw)
  assert.deepEqual(line(d), [['This dataset', 'status 503', false]])
  server(() => held().answer)
  act(parts(d, 'ReadFailed')[0], 'onRetry')
  d = await settle(draw)
  assert.match(textOf(d), /Loading…/)
})
