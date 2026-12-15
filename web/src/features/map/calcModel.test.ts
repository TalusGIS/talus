/// <reference types="node" />
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const { applyCalculations, calcOrder, compute, roundHalfAway } = await import('./calcModel.ts')

interface CaseFile {
  fields: { key: string; type: string; mode?: 'always' | 'on_create'; rank?: number; calc?: Record<string, unknown> }[]
  cases: { name: string; old?: Record<string, unknown>; props: Record<string, unknown>; expect: Record<string, unknown> }[]
}
const data = JSON.parse(readFileSync(new URL('./calcCases.json', import.meta.url), 'utf-8')) as CaseFile
const fields = data.fields.map((f) => ({
  fieldKey: f.key,
  dataType: f.type as 'text',
  calc: (f.calc ?? null) as never,
  calcMode: f.mode ?? null,
}))

// The same file runs through the trigger in PostgreSQL (api/tests/test_calc_trigger_live.py).
for (const c of data.cases) {
  test(`calculation, shared with the server: ${c.name}`, () => {
    let got: Record<string, unknown>
    if (c.old) {
      const stored = applyCalculations(fields, c.old, { creating: true })
      got = applyCalculations(fields, { ...stored, ...c.props }, { creating: false })
    } else {
      got = applyCalculations(fields, c.props, { creating: true })
    }
    for (const [k, want] of Object.entries(c.expect)) assert.deepEqual(got[k] ?? null, want, `${k}`)
  })
}

test('the order matches the ranks the server stores', () => {
  const order = calcOrder(fields).map((f) => f.fieldKey)
  for (const f of data.fields.filter((x) => x.calc)) {
    const readers = data.fields.filter((x) => x.calc && JSON.stringify(x.calc).includes(`"${f.key}"`))
    for (const r of readers) assert.ok(order.indexOf(r.key) > order.indexOf(f.key), `${r.key} after ${f.key}`)
  }
})

test('a point: degrees from the fix; the layer CRS is the server alone', () => {
  const at = { lon: -82.53, lat: 27.34 }
  assert.equal(compute({ op: 'point_x' }, {}, 'number', at), -82.53)
  assert.equal(compute({ op: 'point_y', crs: 'wgs84' }, {}, 'number', at), 27.34)
  assert.equal(compute({ op: 'point_x', crs: 'layer' }, {}, 'number', at), undefined)
  assert.equal(compute({ op: 'point_x' }, {}, 'number', null), null)
  const kept = applyCalculations([{ fieldKey: 'e', dataType: 'number', calc: { op: 'point_x', crs: 'layer' }, calcMode: 'always' }], { e: 5 }, { creating: true })
  assert.equal(kept.e, 5, 'a value the preview cannot know is left as it is')
})

test('copy into text gives text, as the server does', () => {
  assert.equal(compute({ op: 'copy', field: 'n' }, { n: 4.25 }, 'text'), '4.25')
  assert.equal(compute({ op: 'copy', field: 'b' }, { b: true }, 'text'), 'true')
})

test('round half away from zero', () => {
  assert.equal(roundHalfAway(1.005, 2), 1.01)
  assert.equal(roundHalfAway(-2.5, 0), -3)
  assert.equal(roundHalfAway(2.675, 2), 2.68)
})

test('days: an impossible date is empty, not a guess', () => {
  assert.equal(compute({ op: 'add_days', field: 'd', days: 1 }, { d: '2026-02-30' }, 'date'), null)
})

test('days: a result outside the years 1 to 9999 is empty, as the server gives it', () => {
  assert.equal(compute({ op: 'add_days', field: 'd', days: 60 }, { d: '9999-12-01' }, 'date'), null)
  assert.equal(compute({ op: 'add_days', field: 'd', days: -30 }, { d: '0001-01-10' }, 'date'), null)
  assert.equal(compute({ op: 'add_days', field: 'd', days: -9 }, { d: '0001-01-10' }, 'date'), '0001-01-01')
  assert.equal(compute({ op: 'add_days', field: 'd', days: 5 }, { d: '0999-12-30' }, 'date'), '1000-01-04')
})

test('days: there is no year 0000, in a date read or a date written', () => {
  // the server reads 0000-06-01 as empty, so nothing is worked out from it
  assert.equal(compute({ op: 'add_days', field: 'd', days: 365 }, { d: '0000-06-01' }, 'date'), null)
  assert.equal(compute({ op: 'days_between', fields: ['a', 'b'] }, { a: '0000-01-01', b: '0001-01-01' }, 'number'), null)
  // and a number of days that is not a number gives an empty date, not the text "NaN"
  assert.equal(compute({ op: 'add_days', field: 'd', days: Number.NaN }, { d: '2026-01-01' }, 'date'), null)
})

const ft4 = await import('./calcModel.ts')
type F4 = Parameters<typeof ft4.applyCalculations>[0][number]
const ft4Fields: F4[] = [
  { fieldKey: 'zone', dataType: 'text' },
  { fieldKey: 'ward', dataType: 'text', calc: { op: 'in_polygon', layer: 'tal_0123abcd', take: 'ward' }, calcMode: 'always' },
  { fieldKey: 'psi', dataType: 'number', calc: { op: 'lookup', layer: 'tal_0123abcd', layerKey: 'z', key: 'zone', take: 'p' }, calcMode: 'always' },
  { fieldKey: 'asset_id', dataType: 'text', calc: { op: 'number', prefix: 'HYD-', start: 1, width: 5 }, calcMode: 'always' },
  { fieldKey: 'done_at', dataType: 'datetime', calc: { op: 'stamp', field: 'zone', value: 'x' }, calcMode: 'always' },
]

test('ft4: the server-only types are never computed in the form; what the record holds is left as it is', () => {
  const out = ft4.applyCalculations(ft4Fields, { zone: 'Z1', ward: 'Ward 1', asset_id: 'HYD-00007' }, { creating: false })
  assert.deepEqual(out, { zone: 'Z1', ward: 'Ward 1', asset_id: 'HYD-00007' })
  const created = ft4.applyCalculations(ft4Fields, { zone: 'Z1' }, { creating: true, point: { lon: -82.5, lat: 27.3 } })
  assert.deepEqual(created, { zone: 'Z1' })
})

test('ft4: which fields the server fills, and what of this record they read', () => {
  assert.deepEqual(ft4Fields.filter(ft4.isServerOnly).map((f) => f.fieldKey), ['ward', 'psi', 'asset_id', 'done_at'])
  assert.deepEqual(ft4.inputsOf(ft4Fields[2].calc), ['zone'])
  assert.deepEqual(ft4.inputsOf(ft4Fields[1].calc), [])
  assert.deepEqual(ft4.inputsOf(ft4Fields[3].calc), [])
  assert.deepEqual(ft4.inputsOf(ft4Fields[4].calc), ['zone'])
})

test('a field the server fills in on every save is not missing from a form, nor is one worked out from it', () => {
  const fields: F4[] = [
    ...ft4Fields,
    { fieldKey: 'label', dataType: 'text', calc: { op: 'join', fields: ['asset_id', 'zone'] }, calcMode: 'always' },
    { fieldKey: 'label2', dataType: 'text', calc: { op: 'copy', field: 'label' }, calcMode: 'always' },
    { fieldKey: 'x_layer', dataType: 'number', calc: { op: 'point_x', crs: 'layer' }, calcMode: 'always' },
    { fieldKey: 'x_wgs', dataType: 'number', calc: { op: 'point_x', crs: 'wgs84' }, calcMode: 'always' },
    { fieldKey: 'zone2', dataType: 'text', calc: { op: 'copy', field: 'zone' }, calcMode: 'always' },
    { fieldKey: 'once', dataType: 'text', calc: { op: 'lookup', layer: 'tal_0123abcd', layerKey: 'z', key: 'zone', take: 'p' }, calcMode: 'on_create' },
  ]
  // not x_wgs or zone2 (the form shows those), nor `once` (an ordinary field: the crew can type in it)
  assert.deepEqual([...ft4.filledInOnSave(fields)].sort(), ['asset_id', 'done_at', 'label', 'label2', 'psi', 'ward', 'x_layer'])
})

test('which fields are worked out from where the record is', () => {
  const fields: F4[] = [
    { fieldKey: 'x', dataType: 'number', calc: { op: 'point_x', crs: 'wgs84' }, calcMode: 'on_create' },
    { fieldKey: 'x1', dataType: 'number', calc: { op: 'round', field: 'x', places: 1 }, calcMode: 'on_create' },
    { fieldKey: 'n', dataType: 'number' },
    { fieldKey: 'n1', dataType: 'number', calc: { op: 'round', field: 'n', places: 1 }, calcMode: 'on_create' },
  ]
  assert.deepEqual([...ft4.readsLocation(fields)].sort(), ['x', 'x1'])
})
