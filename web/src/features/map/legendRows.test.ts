/// <reference types="node" />
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import {
  defaultRowLabel,
  formatEdge,
  holdsNumbers,
  legendRows,
  NO_VALUE_LABEL,
  OTHER_LABEL,
  rangeLabel,
  rangesProblem,
} from './legendRows.ts'

const c = '#111111'
const at = (...mins: (number | null)[]) => mins.map((min) => ({ min, color: c }))

test('a layer in one colour has no rows', () => {
  assert.deepEqual(legendRows(null, c), [])
  assert.deepEqual(legendRows({ type: 'simple', symbol: { color: c } }, c), [])
  assert.deepEqual(legendRows({ type: 'uniqueValue', field: 'f', stops: [] }, c), [])
})

test('categories list their labels, then the default', () => {
  const rows = legendRows({
    type: 'uniqueValue', field: 'f',
    stops: [{ value: 'a', color: '#aa0000', label: 'Good' }, { value: 'b', color: '#00aa00' }],
    default: { color: '#cccccc', label: 'Other' },
  })
  assert.deepEqual(rows.map((r) => [r.label, r.color, r.isDefault]), [['Good', '#aa0000', false], ['b', '#00aa00', false], ['Other', '#cccccc', true]])
})

test('a style without a default gains a last row only when the caller says which colour the map uses', () => {
  const r = { type: 'uniqueValue' as const, field: 'f', stops: [{ value: 'a', color: c }] }
  assert.equal(legendRows(r).length, 1)
  assert.deepEqual(legendRows(r, '#123456')[1], { key: 'default', color: '#123456', label: 'Other', isDefault: true })
})

test('ranges are worded from their edges', () => {
  const open = at(null, 1950, 1980)
  assert.deepEqual(open.map((_, i) => rangeLabel(open, i)), ['Under 1950', '1950 to under 1980', '1980 or more'])
  const started = at(1800, 250_000)
  assert.deepEqual(started.map((_, i) => rangeLabel(started, i)), ['1800 to under 250,000', '250,000 or more'])
  assert.equal(rangeLabel([{ min: null, color: c, label: ' Poor ' }, { min: 5, color: c }], 0), 'Poor')
  assert.equal(formatEdge(-12.5), '-12.5')
})

test('"no value" is said only when it is true, and chosen words are kept', () => {
  assert.equal(defaultRowLabel(undefined, false), NO_VALUE_LABEL)
  assert.equal(defaultRowLabel(NO_VALUE_LABEL, true), OTHER_LABEL)
  assert.equal(defaultRowLabel(OTHER_LABEL, false), NO_VALUE_LABEL)
  assert.equal(defaultRowLabel('No zoning recorded', true), 'No zoning recorded')
})

test('only fields that hold amounts are offered', () => {
  assert.equal(holdsNumbers({ type: 'number' }), true)
  assert.equal(holdsNumbers({ type: 'integer', customDomain: null }), true)
  assert.equal(holdsNumbers({ type: 'integer', customDomain: 'd' }), false)
  assert.equal(holdsNumbers({ type: 'text' }), false)
})

test('ranges that cannot be drawn are explained', () => {
  assert.equal(rangesProblem(at(null, 1, 2)), null)
  assert.equal(rangesProblem(at(0, 1)), null)
  assert.match(rangesProblem(at(null)) ?? '', /at least two/)
  assert.match(rangesProblem(at(null, 5, 5)) ?? '', /above the one before/)
  assert.match(rangesProblem(at(9, 5)) ?? '', /5 comes after 9/)
  assert.match(rangesProblem(at(null, null)) ?? '', /starting number/)
})

test('the shared cases: numbers and ranges are worded as the ArcGIS door words them', () => {
  const cases = JSON.parse(readFileSync(new URL('./legendCases.json', import.meta.url), 'utf-8')) as {
    edges: [number, string][]
    ranges: { breaks: { min: number | null; label?: string }[]; labels: string[] }[]
  }
  for (const [n, text] of cases.edges) assert.equal(formatEdge(n), text, String(n))
  for (const r of cases.ranges) {
    const breaks = r.breaks.map((b) => ({ ...b, color: c }))
    assert.deepEqual(breaks.map((_, i) => rangeLabel(breaks, i)), r.labels)
  }
})
