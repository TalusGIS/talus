/// <reference types="node" />
// The inspector's tabs say where a change goes, and what each says is true of that tab. A tab whose first
// line is "On this map" sends nothing when its button is pressed: it hands the change to the map, which keeps
// it in what it saves. A tab whose first line is "On the layer" writes to the layer at that press, and its
// button is named for it. Visibility does both, each under its own heading, with one filled button.
// The server is made up; nothing is sent anywhere.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, mount, server, settle, standIn, textOf, type Drawn } from '../../testing/screen.ts'

// The colour picker is a package that draws itself in a browser; nothing here looks inside it.
standIn('react-colorful', 'export const HexColorInput = () => null; export const HexColorPicker = () => null')

const { default: ScopeLine, SCOPE_WORDS, SAVE_TO_LAYER } = await import('./ScopeLine.tsx')
const { default: LabelsPanel } = await import('./LabelsPanel.tsx')
const { default: FilterPanel } = await import('./FilterPanel.tsx')
const { default: PopupsPanel } = await import('./PopupsPanel.tsx')
const { default: StylesPanel } = await import('./StylesPanel.tsx')
const { default: FormPanel } = await import('./FormPanel.tsx')
const { default: VisibilityPanel } = await import('./VisibilityPanel.tsx')

const columns = [
  { name: 'status', label: 'Status', type: 'text' },
  { name: 'height', label: 'Height', type: 'number' },
]
const field = { id: 'f1', fieldKey: 'status', label: 'Status', dataType: 'text', required: false, defaultValue: null, sortOrder: 0, active: true, domainId: null, constraints: null, defaultKind: 'none', numericSubtype: null, parentFieldKey: null, contingentValues: null, createdAt: '', updatedAt: '' }

beforeEach(() => {
  asked.length = 0
  server((r) => {
    if (r.method === 'GET' && r.path.endsWith('/custom-fields')) return { fields: [field] }
    if (r.method === 'GET' && r.path.endsWith('/form')) return null
    if (r.method === 'GET' && r.path.endsWith('/fields')) return { fields: [] }
    if (r.method === 'PATCH' && r.path.endsWith('/renderer')) return {}
    if (r.method === 'PUT' && r.path.endsWith('/form')) return r.body
    return 503
  })
})

/** The writes sent, in order: "METHOD path". */
const writes = (): string[] => asked.filter((r) => r.method !== 'GET').map((r) => `${r.method} ${r.path}`)
const scopes = (d: Drawn): string[] => findAll(d, (n) => (n.type as unknown) === ScopeLine).map((n) => String(n.props.scope))
const buttons = (d: Drawn): Drawn[] => findAll(d, (n) => n.type === 'button')
const filled = (d: Drawn): Drawn[] => buttons(d).filter((b) => String(b.props.className).includes('btn--primary'))
const named = (d: Drawn, name: string): Drawn | undefined => buttons(d).find((b) => textOf(b).trim() === name)
/** The first thing drawn inside the panel that a person can see docked (the panel's own header is hidden there). */
const firstInView = (d: Drawn): Drawn => (d.props.children as Drawn[]).filter((c) => c && typeof c === 'object')[1]

test('the line is one sentence for the map and one for the layer, and both tell where and when', () => {
  const map = textOf(mount(ScopeLine, { scope: 'map' })())
  const layer = textOf(mount(ScopeLine, { scope: 'layer' })())
  assert.equal(map.replace(/\s+/g, ' ').trim(), 'On this map. Kept when you save the map.')
  assert.equal(layer.replace(/\s+/g, ' ').trim(), 'On the layer, in every map that uses it. Saved when you press Save to layer.')
  assert.equal(SCOPE_WORDS.map.when, 'Kept when you save the map.')
  assert.equal(SAVE_TO_LAYER, 'Save to layer')
})

test('Labels, Filter and Popup open with "On this map", keep Apply, and Apply sends nothing', async () => {
  const given: unknown[] = []
  const common = { layerId: 'tal_1', layerLabel: 'Hydrants', accessToken: 't', onClose: () => {}, columnsOverride: columns, onApply: (c: unknown) => void given.push(c) }
  // One screen is drawn at a time, so each tab is opened when its turn comes.
  const tabs: [string, () => () => Drawn][] = [
    ['Labels', () => mount(LabelsPanel, { ...common, initial: { field: 'status' } } as never)],
    ['Filter', () => mount(FilterPanel, { ...common, initial: [] } as never)],
    ['Popup', () => mount(PopupsPanel, { ...common, initial: null } as never)],
  ]
  for (const [name, open] of tabs) {
    const draw = open()
    const d = await settle(draw, 2)
    assert.deepEqual(scopes(d), ['map'], `${name}: one line, the map's`)
    assert.equal((firstInView(d).type as unknown) === ScopeLine, true, `${name}: the line comes before every control`)
    const [apply, ...others] = filled(d)
    assert.equal(others.length, 0, `${name}: one filled button`)
    assert.equal(textOf(apply).trim(), 'Apply')
    assert.equal(named(d, SAVE_TO_LAYER), undefined, `${name}: nothing here goes to the layer`)
    const before = given.length
    act(apply, 'onClick')
    await settle(draw, 2)
    assert.equal(given.length, before + 1, `${name}: the change is handed to the map`)
  }
  assert.deepEqual(asked.filter((r) => r.method !== 'GET'), [], 'no tab of this kind wrote anything')
})

test('what those three tabs hand to the map is map state only, and it is in what the map saves', () => {
  const source = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
  /** The text of one of the map's own functions: from where it is named to the next one named at the same depth. */
  const body = (name: string): string => {
    const start = source.indexOf(`  const ${name} = `)
    assert.ok(start > 0, `${name} is there`)
    const rest = source.slice(start + 10)
    const end = rest.search(/\n {2}(const|function|async function) /)
    return rest.slice(0, end)
  }
  for (const name of ['applyLayerFilter', 'applyLayerLabels', 'applyLayerPopup', 'applyMapZoomRange']) {
    assert.doesNotMatch(body(name), /await |accessToken|fetch\(/, `${name} asks nothing of the server`)
  }
  assert.match(body('saveLayerDefaultRange'), /await setLayerRenderer\(/, 'the layer’s default range is written when asked')
  const saved = source.slice(source.indexOf('function buildDefinition('), source.indexOf('function buildDefinition(') + 3000)
  for (const kept of ['c.layerFilters[id]', 'c.layerLabels[id]', 'c.layerPopups[id]', 'c.layerZoomRanges[id]']) {
    assert.ok(saved.includes(kept), `${kept} is in what Save map writes`)
  }
})

test('Style opens with "On the layer", its button is Save to layer, and that press writes the layer', async () => {
  const saved: unknown[] = []
  const draw = mount(StylesPanel, {
    layerId: 'tal_1', layerLabel: 'Hydrants', geometryType: 'point', fallbackColor: '#336699', renderer: null, accessToken: 't',
    onSaved: (r: unknown) => void saved.push(r), onClose: () => {},
  } as never)
  const d = await settle(draw, 2)
  assert.deepEqual(scopes(d), ['layer'])
  assert.equal((firstInView(d).type as unknown) === ScopeLine, true, 'the line comes before every control')
  const [save, ...others] = filled(d)
  assert.equal(others.length, 0)
  assert.equal(textOf(save).trim(), SAVE_TO_LAYER)
  assert.equal(named(d, 'Apply'), undefined)
  assert.deepEqual(writes(), [], 'nothing is written before the press')
  act(save, 'onClick')
  await settle(draw, 3)
  assert.deepEqual(writes(), ['PATCH /layers/tal_1/renderer'])
  assert.equal(saved.length, 1)
})

test('Form opens with "On the layer", its button is Save to layer, and that press writes the layer', async () => {
  const saved: unknown[] = []
  const draw = mount(FormPanel, {
    layerId: 'tal_1', layerLabel: 'Hydrants', noun: 'point', accessToken: 't', initial: null, attachmentsEnabled: false,
    onSaved: (c: unknown) => void saved.push(c), onClose: () => {},
  } as never)
  const d = await settle(draw, 4)
  assert.deepEqual(scopes(d), ['layer'])
  assert.equal((firstInView(d).type as unknown) === ScopeLine, true, 'the line comes before every control')
  const [save, ...others] = filled(d)
  assert.equal(others.length, 0)
  assert.equal(textOf(save).trim(), SAVE_TO_LAYER)
  assert.deepEqual(writes(), [])
  act(save, 'onClick')
  await settle(draw, 3)
  assert.deepEqual(writes(), ['PUT /layers/tal_1/form'])
  assert.equal(saved.length, 1)
})

// "Reset to default" writes to the layer too, and under a line that says a change is saved by the button
// beside it. It asks first, and its question says what goes: on Form that is the whole form, for every map and
// for the phone app, and no screen brings it back.
const question = (d: Drawn): Drawn | undefined => findAll(d, (n) => (n.type as { name?: string }).name === 'ConfirmDialog')[0]

test('Reset to default on Style asks first, says what changes, and writes only after the answer', async () => {
  server((r) => (r.method === 'DELETE' && r.path.endsWith('/renderer') ? {} : 503))
  const saved: unknown[] = []
  const draw = mount(StylesPanel, {
    layerId: 'tal_1', layerLabel: 'Hydrants', geometryType: 'point', fallbackColor: '#336699', renderer: null, accessToken: 't',
    onSaved: (r: unknown) => void saved.push(r), onClose: () => {},
  } as never)
  act(named(await settle(draw, 2), 'Reset to default'), 'onClick')
  await settle(draw, 2)
  assert.deepEqual(writes(), [], 'the press writes nothing')
  const asked1 = question(draw())!
  assert.equal(asked1.props.title, 'Reset this layer’s style?')
  assert.equal(asked1.props.consequence, 'Every map that uses it goes back to a single symbol.')
  assert.equal(asked1.props.confirmLabel, 'Reset style')
  act(asked1, 'onCancel')
  await settle(draw, 2)
  assert.deepEqual(writes(), [], 'nor does Cancel')
  assert.equal(question(draw()), undefined)
  act(named(draw(), 'Reset to default'), 'onClick')
  act(question(draw()), 'onConfirm')
  await settle(draw, 3)
  assert.deepEqual(writes(), ['DELETE /layers/tal_1/renderer'])
  assert.deepEqual(saved, [null])
})

test('Reset to default on Form asks first and names what is removed; nothing goes until the answer', async () => {
  const form = { version: 1, groups: [{ id: 'g1', label: 'Condition', fields: ['status'], collapsed: false }] }
  server((r) => {
    if (r.method === 'GET' && r.path.endsWith('/custom-fields')) return { fields: [field] }
    if (r.method === 'GET' && r.path.endsWith('/form')) return form
    if (r.method === 'DELETE' && r.path.endsWith('/form')) return {}
    return r.method === 'GET' ? { fields: [] } : 503
  })
  const saved: unknown[] = []
  const draw = mount(FormPanel, {
    layerId: 'tal_1', layerLabel: 'Hydrants', noun: 'point', accessToken: 't', initial: form, attachmentsEnabled: false,
    onSaved: (c: unknown) => void saved.push(c), onClose: () => {},
  } as never)
  act(named(await settle(draw, 4), 'Reset to default'), 'onClick')
  await settle(draw, 2)
  assert.deepEqual(writes(), [], 'the press writes nothing')
  const asked1 = question(draw())!
  assert.equal(asked1.props.title, 'Reset this layer’s form?')
  assert.equal(
    asked1.props.consequence,
    'Its sections, rules, templates and Talus Field lists are removed for every map and for Talus Field. This can’t be undone.',
  )
  assert.equal(asked1.props.confirmLabel, 'Reset form')
  assert.equal(asked1.props.tone, 'danger')
  act(asked1, 'onCancel')
  await settle(draw, 2)
  assert.deepEqual(writes(), [])
  act(named(draw(), 'Reset to default'), 'onClick')
  act(question(draw()), 'onConfirm')
  await settle(draw, 3)
  assert.deepEqual(writes(), ['DELETE /layers/tal_1/form'])
  assert.deepEqual(saved, [null])
})

test('Visibility says both under their own headings, with one filled button, the map’s', async () => {
  const toMap: unknown[] = []
  const toLayer: unknown[] = []
  const props = {
    layerLabel: 'Hydrants', mapPair: undefined, layerDefault: null, canSetDefault: true, map: null, onClose: () => {},
    onApplyMap: (p: unknown) => void toMap.push(p),
    onSaveDefault: async (p: unknown) => void toLayer.push(p),
  }
  const draw = mount(VisibilityPanel, props as never)
  let d = draw()
  const [mapPart, layerPart] = findAll(d, (n) => n.type === 'section')
  assert.match(textOf(mapPart), /^On this map\s*Kept when you save the map\./)
  assert.match(textOf(layerPart), /^The layer’s default.*Saved when you press Save to layer\./)
  assert.equal(filled(d).length, 1, 'one filled button on the tab')
  assert.equal(filled(mapPart).length, 1, 'and it is the map’s')
  assert.equal(textOf(filled(mapPart)[0]).trim(), 'Apply')
  const save = named(layerPart, SAVE_TO_LAYER)
  assert.ok(save, 'the layer’s half has Save to layer')
  assert.doesNotMatch(String(save.props.className), /btn--primary|btn--ghost/, 'outlined')
  assert.equal(save.props.disabled, true, 'nothing to save until the range is changed')

  act(filled(mapPart)[0], 'onClick')
  assert.deepEqual([toMap.length, toLayer.length], [1, 0], 'Apply goes to the map alone')

  // Change the layer's range, then save it: that goes to the layer alone. The range's own controls are a
  // part of their own, so the change is given to it as that part would give it.
  const range = findAll(layerPart, (n) => typeof n.type === 'function' && 'value' in n.props && 'onChange' in n.props)[0]
  ;(range.props.onChange as (v: unknown) => void)({ min: 10, max: null })
  d = draw()
  act(named(findAll(d, (n) => n.type === 'section')[1], SAVE_TO_LAYER), 'onClick')
  await settle(draw, 2)
  assert.deepEqual([toMap.length, toLayer.length], [1, 1])

  const mapOnly = mount(VisibilityPanel, { ...props, canSetDefault: false } as never)()
  assert.equal(findAll(mapOnly, (n) => n.type === 'section').length, 1, 'someone who cannot change the layer sees the map’s half alone')
  assert.equal(named(mapOnly, SAVE_TO_LAYER), undefined)
})
