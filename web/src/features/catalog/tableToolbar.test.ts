/// <reference types="node" />
// The row of buttons above a layer's rows, on the layer's page and in the map's table panel: which buttons, in
// which order, which one is filled, and that each still opens what it opened. And the layer page's way back.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

Object.assign(globalThis, { window: globalThis })
const { default: TableView } = await import('./TableView.tsx')
const { default: LayerDataView } = await import('./LayerDataView.tsx')

const all = { add: true, attributes: true, geometry: true, delete: true }
const layer = { id: 'hyd', displayName: 'Hydrants', canView: true, canEdit: true, canManage: true, geomType: 'point', editOps: all, featureCount: 3 }
const table = { ...layer, id: 'insp', displayName: 'Inspections', geomType: 'none' }
server((r) => (r.path.includes('/columns') ? { columns: [{ name: 'age', type: 'numeric', label: 'Age', props: true }] }
  : r.path.includes('/features') ? { type: 'FeatureCollection', numberMatched: 0, numberReturned: 0, features: [] }
    : { displayField: null, canManage: false }))

const classes = (n: Drawn): string[] => String(n.props.className ?? '').split(' ')
const toolbar = (d: unknown): Drawn => findAll(d, (n) => classes(n).includes('dtable__toolbar'))[0]
/** The toolbar's buttons from left to right, as "label" or "label*" for a filled one; Export has no words. */
const buttons = (d: unknown): string[] =>
  findAll(toolbar(d), (n) => n.type === 'button' && classes(n).includes('btn')).map(
    (b) => (textOf(b).trim().replace(/\s*▾$/, '') || String(b.props['aria-label'])) + (classes(b).includes('btn--primary') ? '*' : ''),
  )
const press = (d: unknown, label: string): void => act(findAll(toolbar(d), (n) => n.type === 'button' && textOf(n).trim() === label)[0], 'onClick')
const show = async (props: object): Promise<() => Drawn> => {
  const draw = mount(TableView as unknown as (p: object) => unknown, props)
  await settle(draw)
  return draw
}

test('a layer’s page: Columns, Filters, Calculate and Import features, all outlined, then Export', async () => {
  const draw = await show({ layer })
  assert.deepEqual(buttons(draw()), ['Columns', 'Filters', 'Calculate', 'Import features', 'Export'])
})

test('Import features opens the dialog of that name, and Calculate its own', async () => {
  const draw = await show({ layer })
  assert.equal(parts(draw(), 'ImportFeaturesDialog').length, 0)
  press(draw(), 'Import features')
  assert.equal(parts(await settle(draw), 'ImportFeaturesDialog').length, 1)
  assert.equal(parts(draw(), 'CalculateDialog').length, 0)
  press(draw(), 'Calculate')
  assert.equal(parts(await settle(draw), 'CalculateDialog').length, 1)
})

test('a table’s page: Add row is the one filled button and the last in the row; a table has no Import features', async () => {
  const draw = await show({ layer: table })
  const row = buttons(draw())
  assert.deepEqual(row, ['Columns', 'Filters', 'Calculate', 'Export', 'Add row*'])
  assert.equal(row.filter((b) => b.endsWith('*')).length, 1)
  // last of everything in the toolbar, not only of its buttons: the count and Export come before it
  const kids = (toolbar(draw()).props.children as unknown[]).flat().filter((k) => k && typeof k === 'object') as Drawn[]
  assert.equal(textOf(kids[kids.length - 1]).trim(), 'Add row')
  press(draw(), 'Add row')
  assert.equal(parts(await settle(draw), 'RowFormDialog').length, 1)
})

test('the map’s table panel never offers Import features; a table there keeps Add row', async () => {
  assert.deepEqual(buttons((await show({ layer, hideImport: true }))()), ['Columns', 'Filters', 'Calculate', 'Export'])
  assert.deepEqual(buttons((await show({ layer: table, hideImport: true }))()), ['Columns', 'Filters', 'Calculate', 'Export', 'Add row*'])
})

test('what a person may not do is not offered: no adding, no Add row or Import features; no editing, no Calculate', async () => {
  const none = { add: false, attributes: false, geometry: false, delete: false }
  assert.deepEqual(buttons((await show({ layer: { ...layer, editOps: none } }))()), ['Columns', 'Filters', 'Export'])
  assert.deepEqual(buttons((await show({ layer: { ...table, editOps: none } }))()), ['Columns', 'Filters', 'Export'])
  assert.deepEqual(buttons((await show({ layer: { ...table, canEdit: false } }))()), ['Columns', 'Filters', 'Export'])
})

test('Columns and Filters still open their panels', async () => {
  const draw = await show({ layer })
  const open = (d: unknown, name: string): number => findAll(d, (n) => classes(n).includes(name)).length
  assert.equal(open(draw(), 'dtable__cols'), 0)
  press(draw(), 'Columns')
  assert.equal(open(await settle(draw), 'dtable__cols'), 1)
  assert.equal(open(draw(), 'dtable__filters'), 0)
  press(draw(), 'Filters')
  assert.equal(open(await settle(draw), 'dtable__filters'), 1)
})

test('the layer page’s way back is a quiet button, first in its header, and goes back', () => {
  let back = 0
  const d = mount(LayerDataView as unknown as (p: object) => unknown, { layer, onBack: () => void back++ })()
  const header = findAll(d, (n) => classes(n).includes('dview__header'))[0]
  const first = (header.props.children as Drawn[])[0]
  assert.equal(first.type, 'button')
  assert.equal(textOf(first).trim(), 'Catalog')
  assert.ok(classes(first).includes('btn--ghost'), 'no fill and no edge until hovered')
  assert.ok(!classes(first).includes('btn--primary'))
  act(first, 'onClick')
  assert.equal(back, 1)
})
