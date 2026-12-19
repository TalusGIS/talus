import assert from 'node:assert/strict'
import { test } from 'node:test'

import { assembleProps, seedValues } from '../map/slotFormValues.ts'
import { extentOf } from './extentBox.ts'
import { refEdit } from './externalRefEdit.ts'

const opened = { title: 'Parcels', description: '', url: 'https://old.example.org/FeatureServer/0', where: "CITY = 'A'", color: '#112233' }
const now = {
  id: 'r1', title: 'Parcels', description: 'County parcels', externalKind: 'arcgis-feature' as const,
  url: 'https://new.example.org/FeatureServer/0', geometryType: 'polygon' as const, color: '#112233', where: "CITY = 'B'",
  updated_at: '2026-12-01T00:00:00Z',
}

test('correcting a title keeps the address, filter and description somebody changed meanwhile', () => {
  assert.deepEqual(refEdit(opened, { ...opened, title: ' Parcels 2026 ' }, now, true), {
    title: 'Parcels 2026', description: 'County parcels', url: now.url, geometryType: 'polygon', color: '#112233', where: now.where,
  })
})

test('what was changed in the form is what is sent, an emptied box too', () => {
  const sent = refEdit(opened, { ...opened, url: 'https://third.example.org/FeatureServer/2', where: ' ', color: '#445566' }, now, true)
  assert.equal(sent.url, 'https://third.example.org/FeatureServer/2')
  assert.equal('where' in sent, false)
  assert.equal(sent.color, '#445566')
  assert.equal('color' in refEdit(opened, opened, now, false), false, 'an image has no colour')
})

test('an extent is asked for once it is whole, never while it is being typed', () => {
  const town = { lonMin: '-80.2', latMin: '25.1', lonMax: '-80.1', latMax: '' }
  const asked = ['', '2', '25', '25.', '25.3'].map((latMax) => extentOf({ ...town, latMax }).bbox)
  assert.deepEqual(asked, [undefined, undefined, undefined, undefined, '-80.2,25.1,-80.1,25.3'])
  assert.equal(extentOf(town).hint, undefined)
  assert.match(extentOf({ ...town, latMax: '25' }).hint ?? '', /smaller than its maximum/)
})

test('a number too long for a browser is not sent back rounded unless it was changed', () => {
  const field = (fieldKey: string) => ({ fieldKey, dataType: 'number', defaultValue: null }) as never
  const fields = [field('parcel'), field('floors'), field('area')]
  const props = JSON.parse('{"parcel": 74434321010010013, "floors": 3, "area": 12.5}') as Record<string, unknown>
  const values = seedValues(fields, props, false)
  assert.deepEqual(assembleProps(fields, { ...values, floors: '4' }, new Set(), props), { floors: 4, area: 12.5 })
  assert.deepEqual(assembleProps(fields, { ...values, parcel: '12' }, new Set(), props), { parcel: 12, floors: 3, area: 12.5 })
  assert.deepEqual(assembleProps(fields, { ...values, parcel: '' }, new Set(), props), { parcel: null, floors: 3, area: 12.5 })
})
