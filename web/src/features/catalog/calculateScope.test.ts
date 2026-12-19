/// <reference types="node" />
// Calculate says which rows it applies to. Without the rows their number is not known, and "all 0 rows" is untrue of a
// change that reaches every row of the layer.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

Object.assign(globalThis, { window: globalThis })
const { default: TableView } = await import('./TableView.tsx')

const layer = { id: 'hyd', displayName: 'Hydrants', canView: true, canEdit: true, canManage: true, geomType: 'point', editOps: { add: true, attributes: true, geometry: true, delete: true }, featureCount: 3 }
const column = { name: 'age', type: 'numeric', label: 'Age', props: true }
let fault: number | null = null
server((r) => (r.path.includes('/columns') ? { columns: [column] }
  : r.path.includes('/features') ? (fault ?? { type: 'FeatureCollection', numberMatched: 3, numberReturned: 3, features: [1, 2, 3].map((i) => ({ type: 'Feature', id: String(i), geometry: null, properties: { props: { age: i } } })) })
    : { displayField: null, canManage: false }))

/** The table asks for its rows a quarter of a second after the last change. */
const drawn = async (draw: () => Drawn) => {
  await settle(draw)
  await new Promise((r) => setTimeout(r, 280))
  return settle(draw)
}

test('the number of rows is left out while the rows could not be read', async () => {
  const draw = mount(TableView as unknown as (p: object) => unknown, { layer })
  let d = await settle(draw) // the columns are there, the rows not yet
  act(findAll(d, (n) => n.type === 'button' && textOf(n).includes('Calculate'))[0], 'onClick')
  const scope = async (next: Promise<Drawn>) => String(parts(await next, 'CalculateDialog')[0].props.scopeLabel)
  assert.equal(await scope(settle(draw)), 'all rows')
  assert.equal(await scope(drawn(draw)), 'all 3 rows')
  fault = 503
  d = draw()
  act(findAll(d, (n) => n.type === 'button' && textOf(n) === 'Age')[0], 'onClick') // sorted: another question, and no answer
  assert.equal(await scope(drawn(draw)), 'all rows')
  fault = null
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Age')[0], 'onClick')
  assert.equal(await scope(drawn(draw)), 'all 3 rows')
})
