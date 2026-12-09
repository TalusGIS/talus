/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

// A zone west of UTC, so a day sent as a bare day (read by the database as UTC midnight) and a day sent
// as the viewer's own midnight differ by hours.
process.env.TZ = 'America/Chicago'
const { normaliseTimeRow, rowsFromSaved, timeConditions } = await import('./timeFilter.ts')

const row = (op: string, value: string, value2 = '') => ({ field: 'inspected_at', op, value, value2 })

test('"is on" a day is the viewer’s whole day, as a gte/lt pair', () => {
  assert.deepEqual(timeConditions(row('on', '2026-09-04')), [
    { field: 'inspected_at', op: 'gte', value: '2026-09-04T05:00:00Z' },
    { field: 'inspected_at', op: 'lt', value: '2026-09-05T05:00:00Z' },
  ])
})

test('"on or before" keeps the last day’s evening (the last-day fix for created_at and updated_at)', () => {
  assert.deepEqual(timeConditions({ ...row('lte', '2026-09-04'), field: 'created_at' }), [
    { field: 'created_at', op: 'lt', value: '2026-09-05T05:00:00Z' },
  ])
  assert.deepEqual(timeConditions(row('gte', '2026-09-01')), [
    { field: 'inspected_at', op: 'gte', value: '2026-09-01T05:00:00Z' },
  ])
})

test('"between" covers both days whole, and either end may be open', () => {
  assert.deepEqual(timeConditions(row('between', '2026-09-01', '2026-09-04')), [
    { field: 'inspected_at', op: 'gte', value: '2026-09-01T05:00:00Z' },
    { field: 'inspected_at', op: 'lt', value: '2026-09-05T05:00:00Z' },
  ])
  assert.deepEqual(timeConditions(row('between', '', '2026-09-04')), [
    { field: 'inspected_at', op: 'lt', value: '2026-09-05T05:00:00Z' },
  ])
  assert.deepEqual(timeConditions(row('on', '')), [])
})

test('a saved filter reads back as the days that were picked', () => {
  const saved = [
    ...timeConditions(row('on', '2026-09-04')),
    ...timeConditions({ ...row('between', '2026-01-01', '2026-03-31'), field: 'updated_at' }),
    { field: 'status', op: 'eq', value: 'open' },
  ]
  assert.deepEqual(rowsFromSaved(saved), [
    { field: 'inspected_at', op: 'on', value: '2026-09-04', value2: '' },
    // A range wider than a day is two rows, as a saved pair always was.
    { field: 'updated_at', op: 'gte', value: '2026-01-01', value2: '' },
    { field: 'updated_at', op: 'lte', value: '2026-03-31', value2: '' },
    { field: 'status', op: 'eq', value: 'open', value2: '' },
  ])
})

test('a filter saved before (bare days) reads back as it was and is sent as whole days from then on', () => {
  const old = [
    { field: 'created_at', op: 'gte', value: '2026-09-01' },
    { field: 'created_at', op: 'lte', value: '2026-09-04' },
    { field: 'created_at', op: 'eq', value: '2026-09-02' },
  ]
  const rows = rowsFromSaved(old)
  assert.deepEqual(rows[1], { field: 'created_at', op: 'lte', value: '2026-09-04', value2: '' })
  assert.deepEqual(timeConditions(rows[1]), [{ field: 'created_at', op: 'lt', value: '2026-09-05T05:00:00Z' }])
  assert.deepEqual(normaliseTimeRow(rows[2]), { field: 'created_at', op: 'on', value: '2026-09-02', value2: '' })
})

test('a value that is not a day is not turned into a time', () => {
  assert.deepEqual(timeConditions(row('on', 'yesterday')), [])
  assert.deepEqual(timeConditions(row('ne', '2026-09-04')), [{ field: 'inspected_at', op: 'ne', value: '2026-09-04' }])
})
