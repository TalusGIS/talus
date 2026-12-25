/// <reference types="node" />
// "Use in…": it opens on the ways there are, a way chosen shows its steps with the way back, and it
// has no buttons of its own for leaving.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { act, findAll, mount, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: UseInChoices } = await import('./UseInChoices.tsx')
const { default: Fold } = await import('../../components/Fold.tsx')

const goals = [
  { id: 'pro', label: 'View in ArcGIS Pro', hint: 'A live layer, read-only' },
  { id: 'qgis', label: 'View in QGIS', hint: 'A live layer, read-only', unavailable: 'Not for tables yet: download a copy' },
  { id: 'download', label: 'Download a copy', hint: 'GeoPackage, GeoJSON or CSV' },
]
const classed = (d: unknown, name: string): Drawn[] => findAll(d, (n) => String(n.props.className ?? '').split(' ').includes(name))
const drawn = (goal: string | null, said: (string | null)[] = []) =>
  mount(UseInChoices, {
    lead: 'Connect once.', how: 'The long explanation.', goals, goal, onGoal: (g: string | null) => void said.push(g),
    backLabel: 'All ways to use this layer', children: 'the steps',
  } as never)()

test('it opens on the ways there are, with the explanation folded behind one line', () => {
  const said: (string | null)[] = []
  const d = drawn(null, said)
  const fold = findAll(d, (n) => n.type === Fold)[0]
  assert.equal(fold.props.lead, 'Connect once.')
  assert.equal(fold.props.label, 'How connecting works')
  assert.equal(fold.props.startOpen, undefined, 'folded to begin with')
  const ways = classed(d, 'use-in__goal')
  assert.deepEqual(ways.map((w) => textOf(classed(w, 'use-in__goal-label')[0])), ['View in ArcGIS Pro', 'View in QGIS', 'Download a copy'])
  assert.doesNotMatch(textOf(d), /the steps/, 'no steps until a way is chosen')
  act(ways[2], 'onClick')
  assert.deepEqual(said, ['download'])
})

test('a way that is not for this item is shown with its reason and cannot be chosen', () => {
  const [, qgis] = classed(drawn(null), 'use-in__goal')
  assert.equal(qgis.props.disabled, true)
  assert.match(textOf(qgis), /Not for tables yet/)
})

test('a way chosen shows its steps, with the way back above them', () => {
  const said: (string | null)[] = []
  const d = drawn('pro', said)
  assert.equal(classed(d, 'use-in__goal').length, 0)
  assert.match(textOf(d), /All ways to use this layer.*the steps/s)
  act(findAll(d, (n) => n.type === 'button')[0], 'onClick')
  assert.deepEqual(said, [null])
})

test('neither Use in… has buttons of its own for leaving, a first screen of prose, or an internal name in its words', async () => {
  for (const file of ['./UseInWizard.tsx', './RasterUseInWizard.tsx', './UseInChoices.tsx']) {
    const source = readFileSync(new URL(file, import.meta.url), 'utf8')
    assert.doesNotMatch(source, />\s*(Cancel|Back|Next|Finish)\s*</, file)
    assert.doesNotMatch(source, /'intro'|modal__backdrop/, file)
  }
  const { LAYER_GOALS } = await import('./UseInWizard.tsx')
  const { RASTER_GOALS } = await import('./RasterUseInWizard.tsx')
  for (const g of [...LAYER_GOALS, ...RASTER_GOALS]) assert.doesNotMatch(`${g.label} ${g.hint}`, /\(I-\d|\bI-\d\b/, g.label)
  assert.equal(LAYER_GOALS.length, 6)
  assert.equal(RASTER_GOALS.length, 5)
})

// With no address set for other computers, what a person copies or downloads here holds this portal's own. That
// was said on a page everybody passed; folded behind "How connecting works" it is read by almost nobody.
test('that connection addresses are the portal’s own is said in view, above the ways, and not inside the fold', async () => {
  const { UseInContent } = await import('./UseInWizard.tsx')
  const { default: RasterUseInWizard } = await import('./RasterUseInWizard.tsx')
  Object.assign(globalThis, { window: { location: { origin: 'http://portal.test', protocol: 'http:', host: 'portal.test' } } })
  const NOTE = /Connection URLs currently use this portal’s API address\./
  const drawn = async (advertisedBaseUrl: string | null): Promise<Drawn[]> => {
    server(() => ({ advertisedBaseUrl, editingEnabled: true }))
    const layer = mount(UseInContent as never, { layer: { id: 'tal_1', displayName: 'Hydrants', geomType: 'point' }, accessToken: 't', isTable: false } as never) as () => Drawn
    const raster = mount(RasterUseInWizard as never, { raster: { id: 'r1', title: 'Photo' }, accessToken: 't', onClose: () => {} } as never) as () => Drawn
    return [await settle(layer), await settle(raster)]
  }
  for (const d of await drawn(null)) {
    const choices = findAll(d, (n) => (n.type as unknown) === UseInChoices)[0]
    assert.doesNotMatch(textOf(choices.props.how), NOTE, 'not behind the fold')
    assert.match(textOf(d), NOTE, 'in view')
  }
  for (const d of await drawn('https://gis.example.org')) assert.doesNotMatch(textOf(d) + textOf(findAll(d, (n) => (n.type as unknown) === UseInChoices)[0].props.how), NOTE)
})
