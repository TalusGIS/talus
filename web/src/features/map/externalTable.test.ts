/// <reference types="node" />
// The attribute table of a reference layer, drawn from a made-up ArcGIS server's answers.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { setDrive } from '../../testing/portalModules.ts'

setDrive(true)
const { mount, findAll, textOf } = await import('../../testing/standInReact.ts')
const { default: ExternalTableView } = await import('./ExternalTableView.tsx')
const { temporalText } = await import('../../lib/formatTemporal.ts')

test('the table of a reference layer shows its dates as dates, and the stored value on hover', async () => {
  const day = Date.UTC(2023, 9, 22)
  globalThis.fetch = (async (address: string | URL) => {
    const url = new URL(String(address))
    const body = !url.pathname.endsWith('/query')
      ? { objectIdField: 'OBJECTID', fields: [{ name: 'OBJECTID', type: 'esriFieldTypeOID' }, { name: 'SALEDATE', alias: 'Sale Date', type: 'esriFieldTypeDate' }, { name: 'RECEIPT', type: 'esriFieldTypeDouble' }] }
      : url.searchParams.get('returnCountOnly') ? { count: 2 }
        : { features: [{ attributes: { OBJECTID: 1, SALEDATE: day, RECEIPT: day } }, { attributes: { OBJECTID: 2, SALEDATE: null, RECEIPT: 2 } }] }
    return { ok: true, json: async () => body }
  }) as typeof fetch
  const draw = mount(ExternalTableView, {
    spec: { externalId: 'ext_00000001', externalKind: 'arcgis-feature' as const, url: 'https://gis.example.org/arcgis/rest/services/Sales/FeatureServer/0', title: 'Sales' }, onLocate: () => {},
  })
  const cells = () => findAll(draw(), (n) => n.type === 'td')
  for (let i = 0; i < 200 && cells().length < 6; i++) await new Promise((r) => setTimeout(r, 2))
  assert.match(textOf(findAll(draw(), (n) => n.type === 'thead')), /Sale Date/)
  assert.deepEqual(cells().map(textOf).filter((_, i) => i !== 1), ['1', String(day), '2', '—', '2'])
  assert.match(textOf(cells()[1]), /2023/)
  assert.doesNotMatch(textOf(cells()[1]), /^\d+$/)
  assert.equal(cells()[1].props.title, '2023-10-22')
})

// The map itself needs a browser, so this is a check of its source: a pop-up can only show a reference
// layer's names and dates if the map hands it what the layer's server says of its fields.
test("the map hands a reference layer's fields to its pop-up's rows and title", () => {
  const source = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
  assert.match(source, /popupTitleFor\(config, hit\.props, popupCfg, slotDefs, extCols\)/)
  assert.match(source, /popupRowsFor\(config, hit\.props, popupCfg, slotDefs, extCols\)/)
})

test('the map draws a reference layer through the rule that only the newest view counts', () => {
  const source = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
  assert.match(source, /const \[newestRead\] = useState\(newestOnly\)/)
  const calls = [...source.matchAll(/fetchExternalViewport\(/g)]
  assert.equal(calls.length, 1)
  assert.match(source, /await newestRead\(\s*layerId,\s*\(signal\) => fetchExternalViewport\([^)]*signal\)/)
  // What is drawn stays after a failed read only for the same question, so the map has to say which it asks.
  assert.match(source, /const conds = filtersRef\.current\[layerId\][\s\S]{0,1200}questionOf\(ext, conds\),\s*\(\) => draw\(\{ type: 'FeatureCollection', features: \[\] \}, false\),/)
})

test('a search result titled by a date reads as a date', async () => {
  Object.assign(globalThis, { window: globalThis })
  const { default: LocatePanel } = await import('./LocatePanel.tsx')
  const hit = { layer_id: 'ext_00000002', id: '1', label: 'x', properties: { SOLD: '2023-10-22' }, rank: 0, match_kind: 'exact' as const, point: null, bbox: null }
  const draw = mount(LocatePanel, {
    accessToken: 't', onPick: () => {}, searchExternal: async () => [hit],
    layers: [{ id: 'ext_00000002', label: 'Sales', geometryType: 'point' as const, titleField: 'SOLD', external: true }],
  })
  const found = () => findAll(draw(), (n) => n.props.className === 'locate-panel__opt-label').map(textOf)
  ;(findAll(draw(), (n) => n.type === 'button')[0].props.onClick as () => void)()
  ;(findAll(draw(), (n) => n.type === 'input')[0].props.onChange as (e: unknown) => void)({ target: { value: 'elm' } })
  for (let i = 0; i < 300 && found().length === 0; i++) await new Promise((r) => setTimeout(r, 5))
  assert.deepEqual(found(), [temporalText('2023-10-22')])
})
