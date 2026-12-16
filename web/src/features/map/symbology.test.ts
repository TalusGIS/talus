/// <reference types="node" />
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { test } from 'node:test'

import type { Renderer } from '@/lib/api'
import { rendererTileField, resolveColor, styleFieldWasRefused } from './symbology.ts'

const refusal = (detail: string, status = 422) => ({ status, body: new Blob([JSON.stringify({ detail })]) })

test('a style coloured by category names the field its tiles must carry', () => {
  const stops = [{ value: 'a', color: '#111111' }]
  assert.equal(rendererTileField({ type: 'uniqueValue', field: 'kind', stops }), 'kind')
  assert.equal(rendererTileField({ type: 'uniqueValue', field: 'kind', stops: [] }), null)
  assert.equal(rendererTileField({ type: 'simple', symbol: { color: '#111111' } }), null)
  assert.equal(rendererTileField(null), null)
})

test('only a refusal that names the styled field counts', async () => {
  assert.equal(await styleFieldWasRefused(refusal("unknown field 'kind'"), 'kind'), true)
  assert.equal(await styleFieldWasRefused(refusal("unknown field 'owner'"), 'kind'), false) // a label's field
  assert.equal(await styleFieldWasRefused(refusal("unknown field 'kind'", 403), 'kind'), false)
  assert.equal(await styleFieldWasRefused(refusal("unknown field 'kind'"), null), false)
  assert.equal(await styleFieldWasRefused(new Error('Failed to fetch'), 'kind'), false)
  // The tile door's other 422s name a field too; only the style field's own refusal means "draw it
  // without that field". A filter on the same retired field is refused first, in other words.
  assert.equal(await styleFieldWasRefused(refusal("unknown filter field 'kind'"), 'kind'), false)
})

// --- number ranges, read by the map's own expression engine ------------------------------------

const ranges: Renderer = {
  type: 'classBreaks',
  field: 'n',
  breaks: [{ min: null, color: '#110000' }, { min: 10, color: '#220000' }, { min: 20, color: '#330000' }],
  default: { color: '#cccccc' },
}
const spec = createRequire(import.meta.url)('@maplibre/maplibre-gl-style-spec')
const drawn = (r: Renderer, properties: Record<string, unknown>): string => {
  const made = spec.createPropertyExpression(resolveColor(r, '#000000'), spec.latest.paint_circle['circle-color'])
  assert.equal(made.result, 'success')
  const { r: red, g, b } = made.value.evaluate({ zoom: 12 }, { type: 1, properties })
  return '#' + [red, g, b].map((x: number) => Math.round(x * 255).toString(16).padStart(2, '0')).join('')
}

test('a number takes its range, sent as a number or as text; an edge belongs to the range above', () => {
  for (const as of [Number, String]) {
    assert.equal(drawn(ranges, { n: as(-40) }), '#110000')
    assert.equal(drawn(ranges, { n: as(0) }), '#110000')
    assert.equal(drawn(ranges, { n: as(9.99) }), '#110000')
    assert.equal(drawn(ranges, { n: as(10) }), '#220000')
    assert.equal(drawn(ranges, { n: as(20) }), '#330000')
    assert.equal(drawn(ranges, { n: as(1e9) }), '#330000')
  }
})

test('a blank is never drawn as zero', () => {
  for (const properties of [{}, { n: null }, { n: '' }, { n: 'n/a' }, { n: '1,200' }]) {
    assert.equal(drawn(ranges, properties), '#cccccc', JSON.stringify(properties))
  }
})

test('a lowest range with a start leaves the numbers below it out', () => {
  const started = { ...ranges, breaks: [{ min: 1, color: '#110000' }, ...ranges.breaks!.slice(1)] }
  assert.equal(drawn(started, { n: 0 }), '#cccccc')
  assert.equal(drawn(started, { n: 1 }), '#110000')
})

test('a range style names its field for the tiles, and without ranges draws one colour', () => {
  assert.equal(rendererTileField(ranges), 'n')
  assert.equal(rendererTileField({ ...ranges, breaks: [] }), null)
  assert.equal(resolveColor({ ...ranges, breaks: [] }, '#abcdef'), '#abcdef')
})
