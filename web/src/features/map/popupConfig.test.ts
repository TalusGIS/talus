/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import '../../testing/portalModules.ts'
import type { LayerColumn, WebMapPopupConfig } from '@/lib/api'
import type { LayerConfig } from '@/features/map/types'

process.env.TZ = 'America/New_York'
const { popupRowsFor, popupTitleFor } = await import('./popupConfig.ts')
const { buildExternalLayerDef } = await import('./layers.ts')
const { esriDateToIso } = await import('./esriDates.ts')

const layer = buildExternalLayerDef({ externalId: 'ext_00000001', title: 'Parcels', geometryType: 'polygon' }) as unknown as LayerConfig<unknown>

// What the layer's server says of its fields, and one feature as it sends it.
const COLUMNS: LayerColumn[] = [
  { name: 'PARCELNO', type: 'text', domain: null, label: 'Parcel Number' },
  { name: 'SALEDATE', type: 'timestamp with time zone', domain: null, label: 'Sale Date' },
  { name: 'INSPECTED', type: 'timestamp with time zone', domain: null },
  { name: 'RECEIPT', type: 'bigint', domain: null, label: 'Receipt' },
]
const MIDNIGHT = Date.UTC(2023, 9, 22)
const AFTERNOON = Date.UTC(2023, 9, 22, 18, 30)
const PROPS = { id: '7', PARCELNO: '12-34', SALEDATE: MIDNIGHT, INSPECTED: AFTERNOON, RECEIPT: 1697932800000 }

test("a reference layer's pop-up shows its server's display names, and its dates as dates", () => {
  const cfg: WebMapPopupConfig = { enabled: true, fields: [{ name: 'PARCELNO' }, { name: 'SALEDATE' }, { name: 'INSPECTED' }, { name: 'RECEIPT' }] }
  assert.deepEqual(popupRowsFor(layer, PROPS, cfg, null, COLUMNS), [
    ['Parcel Number', '12-34'],
    ['Sale Date', '2023-10-22'], // entered with no time: the day, and the same day for every viewer
    ['INSPECTED', '2023-10-22T18:30:00.000Z'], // the time of day is kept
    ['Receipt', '1697932800000'], // a long number in a field of numbers is a number
  ])
})

test('a reference layer with no pop-up settings lists every field the same way', () => {
  assert.deepEqual(popupRowsFor(layer, PROPS, undefined, null, COLUMNS), [
    ['Parcel Number', '12-34'], ['Sale Date', '2023-10-22'], ['INSPECTED', '2023-10-22T18:30:00.000Z'], ['Receipt', '1697932800000'],
  ])
})

test('a pop-up titled by a date reads as a date', () => {
  const title = popupTitleFor(layer, PROPS, { enabled: true, titleField: 'SALEDATE' }, null, COLUMNS).title
  assert.match(title, /2023/)
  assert.doesNotMatch(title, /16979|2023-10-22/)
  assert.equal(popupTitleFor(layer, PROPS, { enabled: true, titleField: 'PARCELNO' }, null, COLUMNS).title, '12-34')
})

test('saved settings go by the stored name, and a pop-up opens though the server does not answer', () => {
  // The configured field is the stored name, not the display name.
  assert.deepEqual(popupRowsFor(layer, PROPS, { enabled: true, fields: [{ name: 'Parcel Number' }] }, null, COLUMNS), [['Parcel Number', '—']])
  assert.deepEqual(popupRowsFor(layer, PROPS, { enabled: true, fields: [{ name: 'SALEDATE' }] }, null, null), [['SALEDATE', String(MIDNIGHT)]])
  assert.equal(popupRowsFor(layer, PROPS, undefined, null).length, 4)
})

test('a date value is shown with its time of day, or as its day alone when it has none', () => {
  assert.equal(esriDateToIso(MIDNIGHT), '2023-10-22')
  assert.equal(esriDateToIso(AFTERNOON), '2023-10-22T18:30:00.000Z')
  assert.equal(esriDateToIso(0), '1970-01-01')
  for (const same of [null, undefined, '2023-10-22', 8.7e15, Number.NaN]) assert.equal(esriDateToIso(same), same)
})
