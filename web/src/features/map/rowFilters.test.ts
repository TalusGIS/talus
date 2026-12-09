/// <reference types="node" />
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import type { FilterCondition, FormInbox } from '@/lib/api'

const { inInbox, instantOf, isPast, passesFilters, passesInboxCondition, sortInbox } = await import('./rowFilters.ts')

interface CaseFile {
  ownerTypes: Record<string, 'text' | 'number' | 'date' | 'datetime' | 'boolean' | 'coded'>
  rows: { id: string; objectid: number; created_at: string; props: Record<string, unknown> }[]
  cases: { name: string; filters: FilterCondition[]; expect: string[] }[]
}
const data = JSON.parse(readFileSync(new URL('./rowFilterCases.json', import.meta.url), 'utf-8')) as CaseFile

// The same file runs through the server's filter in PostgreSQL (api/tests/test_row_filter_cases.py).
for (const c of data.cases) {
  test(`map filter, shared with the server: ${c.name}`, () => {
    const got = data.rows.filter((r) => passesFilters(c.filters, r, data.ownerTypes)).map((r) => r.id)
    assert.deepEqual(got.sort(), [...c.expect].sort())
  })
}

test('an operator the device does not know matches nothing', () => {
  const f = [{ field: 'status', op: 'like', value: 'assigned' }] as unknown as FilterCondition[]
  assert.equal(data.rows.filter((r) => passesFilters(f, r, data.ownerTypes)).length, 0)
})

test('a pack row reads an owner field from props, not the flattened copy a system column overwrote', () => {
  // the pack flattens owner values to the top level, and a system column wins a clash there
  const row = { id: 'x', objectid: 9, notes: 'system', props: { notes_owner: 'a' }, status: 'assigned' }
  assert.equal(passesFilters([{ field: 'status', op: 'eq', value: 'assigned' }], row, { status: 'coded' }), false)
  assert.equal(passesFilters([{ field: 'notes', op: 'eq', value: 'system' }], row, {}), true)
})

test('instantOf: a day is UTC midnight; a zoneless time is UTC; junk is null', () => {
  assert.equal(instantOf('2026-12-07'), Date.UTC(2026, 11, 7))
  assert.equal(instantOf('2026-12-07T05:00:00'), Date.UTC(2026, 11, 7, 5))
  assert.equal(instantOf('2026-12-07 05:00:00+00'), Date.UTC(2026, 11, 7, 5))
  assert.equal(instantOf('soon'), null)
})

// --- inboxes -------------------------------------------------------------------------------------------

const MINE: FormInbox = {
  id: 'mine', name: 'Assigned to me',
  where: [{ field: 'assigned_to', me: true }, { field: 'status', in: ['assigned', 'in_progress', 'paused'] }],
  sort: { field: 'due', dir: 'asc' },
}
const row = (id: string, objectid: number, props: Record<string, unknown>) => ({ id, objectid, props })

test('me: the username ignoring case and surrounding spaces', () => {
  const rows = data.rows.filter((r) => inInbox(MINE, r, 'BJONES'))
  assert.deepEqual(rows.map((r) => r.id), ['r1', 'r2'])
})

test('me with nobody known matches nothing, even an empty field', () => {
  assert.equal(passesInboxCondition({ field: 'assigned_to', me: true }, row('a', 1, { assigned_to: '' }), ''), false)
  assert.equal(passesInboxCondition({ field: 'assigned_to', me: true }, row('a', 1, {}), '  '), false)
})

test('me does not match a number that happens to read the same', () => {
  assert.equal(passesInboxCondition({ field: 'assigned_to', me: true }, row('a', 1, { assigned_to: 42 }), '42'), false)
})

test('form operators mean what they mean in a form rule', () => {
  const r = row('a', 1, { status: 'assigned', lit: false, note: '' })
  assert.equal(passesInboxCondition({ field: 'status', eq: 'assigned' }, r, ''), true)
  assert.equal(passesInboxCondition({ field: 'status', in: ['paused'] }, r, ''), false)
  assert.equal(passesInboxCondition({ field: 'lit', eq: false }, r, ''), true)
  assert.equal(passesInboxCondition({ field: 'gone', eq: false }, r, ''), true, 'an empty yes/no is no, as the form shows it')
  assert.equal(passesInboxCondition({ field: 'note', isEmpty: true }, r, ''), true)
  assert.equal(passesInboxCondition({ field: 'status', notEmpty: true }, r, ''), true)
})

test('a record leaves the inbox when an edit makes it stop matching', () => {
  const r = row('a', 1, { assigned_to: 'bjones', status: 'in_progress' })
  assert.equal(inInbox(MINE, r, 'bjones'), true)
  r.props.status = 'completed'
  assert.equal(inInbox(MINE, r, 'bjones'), false)
})

test('sort: by the field, empty values last both ways, then object id', () => {
  const owner = { due: 'date' as const }
  const rows = [row('a', 3, { due: '2026-12-10' }), row('b', 1, {}), row('c', 2, { due: '2026-12-01' }), row('d', 4, { due: '2026-12-01' })]
  assert.deepEqual(sortInbox(rows, MINE, owner).map((r) => r.id), ['c', 'd', 'a', 'b'])
  assert.deepEqual(sortInbox(rows, { ...MINE, sort: { field: 'due', dir: 'desc' } }, owner).map((r) => r.id), ['a', 'c', 'd', 'b'])
  assert.deepEqual(sortInbox(rows, { ...MINE, sort: undefined }, owner).map((r) => r.id), ['b', 'c', 'a', 'd'])
})

test('sort: numbers as numbers', () => {
  const rows = [row('a', 1, { n: 100 }), row('b', 2, { n: 12 }), row('c', 3, { n: 7.5 })]
  assert.deepEqual(sortInbox(rows, { ...MINE, sort: { field: 'n' } }, { n: 'number' }).map((r) => r.id), ['c', 'b', 'a'])
})

test('isPast: a day before today, a time before now', () => {
  const now = new Date(2026, 11, 7, 12, 0, 0)
  assert.equal(isPast('2026-12-06', 'date', now), true)
  assert.equal(isPast('2026-12-07', 'date', now), false)
  assert.equal(isPast(new Date(now.getTime() - 60000).toISOString(), 'datetime', now), true)
  assert.equal(isPast('2026-12-06', 'text', now), false)
  assert.equal(isPast(null, 'date', now), false)
})

test('featuresPassing: the collection itself with no filter; only matching features with one', async () => {
  const { featuresPassing, ownerTypesOf } = await import('./rowFilters.ts')
  const fc: GeoJSON.FeatureCollection = {
    type: 'FeatureCollection',
    features: data.rows.map((r) => ({ type: 'Feature', geometry: null as unknown as GeoJSON.Geometry, properties: { ...r.props, ...r } })),
  }
  assert.equal(featuresPassing(fc, [], data.ownerTypes), fc)
  const owner = ownerTypesOf(Object.entries(data.ownerTypes).map(([fieldKey, dataType]) => ({ fieldKey, dataType })))
  const out = featuresPassing(fc, [{ field: 'status', op: 'eq', value: 'assigned' }], owner)
  assert.deepEqual(out.features.map((f) => (f.properties as { id: string }).id), ['r1', 'r5'])
})
