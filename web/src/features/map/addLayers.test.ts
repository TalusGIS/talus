/// <reference types="node" />
// The map's Add layers dialog: one row under the title says where a layer comes from, the body is that
// source alone, and a picker row ends in "Add" until it has been pressed and "Added" after.
// Nothing is asked of a server here: the one source that would ask (a web address) is given a made-up answer.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, mount, settle, standIn, textOf, type Drawn } from '../../testing/screen.ts'

// Reading a web address is a request to somebody else's server; here it answers at once with a made-up layer.
standIn(
  '@/features/map/addFromUrl',
  `export const EXT_KIND_LABEL = { geojson: 'GeoJSON' }
   export const EXT_PALETTE = ['#336699', '#993366']
   export const newExternalId = () => 'ext_1'
   export const probeExternalUrl = async (url) => ({ externalKind: 'geojson', url, title: 'Stream gauges', geometryType: 'point', featureCount: 12, where: null, extent4326: null })`,
)

const { default: AddLayersPanel } = await import('./AddLayersPanel.tsx')
const { default: Dialog } = await import('../../components/Dialog.tsx')
const { default: FilePicker } = await import('../../components/FilePicker.tsx')
const { default: Callout } = await import('../../components/Callout.tsx')

const layer = (id: string, label: string, added = false) => ({ id, label, color: '#336699', favorite: false, added, owner: true, sharedWithMe: false, geomType: 'point' })
const said: string[] = []
const all = {
  layers: [layer('l1', 'Hydrants'), layer('l2', 'Valves', true)],
  tables: [layer('t1', 'Inspections')],
  onAdd: (id: string) => void said.push(`layer ${id}`),
  onAddTable: (id: string) => void said.push(`table ${id}`),
  onClose: () => void said.push('close'),
  onPickFile: (f: { name: string }) => void said.push(`file ${f.name}`),
  canAddFromFile: true,
  onAddExternal: (spec: { title: string }) => void said.push(`external ${spec.title}`),
  onSketch: () => void said.push('sketch'),
}
beforeEach(() => {
  said.length = 0
  asked.length = 0
})

const open = (over: Record<string, unknown> = {}) => mount(AddLayersPanel, { ...all, ...over } as never)
const dialog = (d: Drawn): Drawn => findAll(d, (n) => (n.type as unknown) === Dialog)[0] ?? d
const sources = (d: Drawn): Drawn[] => {
  const row = dialog(d).props.subhead as Drawn | undefined
  return row ? findAll(row, (n) => n.type === 'button') : []
}
const pressed = (d: Drawn): string[] => sources(d).filter((b) => b.props['aria-pressed'] === true).map((b) => textOf(b))
const go = (draw: () => Drawn, name: string): Drawn => {
  act(sources(draw()).find((b) => textOf(b) === name), 'onClick')
  return draw()
}
const rows = (d: Drawn): Drawn[] => findAll(d, (n) => n.type === 'button' && String(n.props.className).includes('add-layers__item'))
const end = (row: Drawn): Drawn => findAll(row, (n) => String(n.props.className).includes('add-layers__state'))[0]
const named = (d: Drawn, name: string): Drawn | undefined => findAll(d, (n) => n.type === 'button').find((b) => textOf(b).trim() === name)

test('one row under the title names the four sources, the Catalog first and chosen', () => {
  const d = open()()
  assert.equal(dialog(d).props.title, 'Add layers')
  assert.deepEqual(sources(d).map((b) => textOf(b)), ['Catalog', 'File', 'Web address', 'Sketch'])
  assert.deepEqual(pressed(d), ['Catalog'])
  assert.equal((dialog(d).props.subhead as Drawn).props['aria-label'], 'Where the layer comes from')
  assert.equal(findAll(d, (n) => n.type === 'input' && n.props.type === 'search').length, 1, 'the Catalog source is its search and its list')
})

test('a source the map has not wired is not offered, and with the Catalog alone there is no row', () => {
  const some = open({ onPickFile: undefined, onSketch: undefined })()
  assert.deepEqual(sources(some).map((b) => textOf(b)), ['Catalog', 'Web address'])
  const alone = open({ onPickFile: undefined, onSketch: undefined, onAddExternal: undefined })()
  assert.equal(dialog(alone).props.subhead, undefined)
  assert.equal(rows(alone).length, 3, 'and the Catalog is what shows')
})

test('choosing a source shows that source alone, and choosing one does nothing else', () => {
  const draw = open()
  for (const name of ['File', 'Web address', 'Sketch']) {
    const d = go(draw, name)
    assert.deepEqual(pressed(d), [name])
    assert.equal(rows(d).length, 0, `${name}: the catalog's list is not under it`)
    assert.equal(findAll(d, (n) => n.type === 'input' && n.props.type === 'search').length, 0)
  }
  assert.deepEqual(said, [], 'no file asked for, no sketch started, nothing added')
  assert.equal(rows(go(draw, 'Catalog')).length, 3)
})

test('a picker row ends in Add, is added by pressing the row, and reads Added once it is on the map', () => {
  const d = open()()
  const [hydrants, valves, inspections] = rows(d)
  assert.equal(textOf(end(hydrants)).trim(), 'Add')
  assert.match(String(end(hydrants).props.className), /\bbtn\b.*\bbtn--xs\b/, 'a small outlined button to look at')
  assert.doesNotMatch(String(end(hydrants).props.className), /btn--primary/)
  assert.equal(textOf(end(valves)).trim(), 'Added')
  assert.doesNotMatch(String(end(valves).props.className), /\bbtn\b/, 'what cannot be pressed does not look like a button')
  assert.doesNotMatch(textOf(valves), /✓/, 'the tick is an icon')
  assert.equal(valves.props.disabled, true)
  act(hydrants, 'onClick')
  act(valves, 'onClick')
  act(inspections, 'onClick')
  assert.deepEqual(said, ['layer l1', 'table t1'])
})

test('File says what a file becomes and what it takes, and hands the chosen file on', () => {
  const draw = open()
  const d = go(draw, 'File')
  assert.match(textOf(d), /A file becomes a new layer in the catalog/)
  const [picker] = findAll(d, (n) => (n.type as unknown) === FilePicker)
  assert.equal(picker.props.disabled, false)
  assert.match(String(picker.props.hint), /zipped Shapefile or a GeoPackage up to \d+ MiB, a GeoJSON file, or a CSV/)
  const target = { files: [{ name: 'gauges.geojson' }], value: 'x' }
  ;(picker.props.onChange as (e: unknown) => void)({ target })
  assert.deepEqual(said, ['file gauges.geojson'])
  assert.equal(target.value, '', 'so that choosing the same file again is noticed')
})

test('someone who cannot make a layer is told why File is off, in words on the page', () => {
  const d = go(open({ canAddFromFile: false }), 'File')
  assert.equal(findAll(d, (n) => (n.type as unknown) === FilePicker)[0].props.disabled, true)
  assert.match(textOf(findAll(d, (n) => (n.type as unknown) === Callout)[0]), /needs the publisher role/)
  assert.equal(findAll(go(open(), 'File'), (n) => (n.type as unknown) === Callout).length, 0, 'a publisher is told nothing of it')
})

test('a file that was refused is said on File, with the way forward; the dialog still opens on the Catalog', () => {
  const draw = open({ fileError: 'This file is 80 MiB.', fileErrorOffersImport: true })
  assert.deepEqual(pressed(draw()), ['Catalog'], 'an old refusal does not take the dialog over')
  assert.doesNotMatch(textOf(draw()), /80 MiB/)
  const d = go(draw, 'File')
  assert.match(textOf(d), /This file is 80 MiB\./)
  assert.match(textOf(d), /Open Import in the Catalog/)
  const reading = go(open({ fileBusy: true }), 'File')
  assert.match(textOf(reading), /Reading file…/)
  assert.equal(findAll(reading, (n) => (n.type as unknown) === FilePicker)[0].props.disabled, true)
})

// A file is read for a while, and a person goes on to add other layers meanwhile. That it is being read, and
// that it was refused, is said above whichever source is showing, with the way to the reason.
test('a file being read, or refused, is said on the other sources too, until the refusal has been seen', () => {
  const reading = open({ fileBusy: true })
  assert.deepEqual(pressed(reading()), ['Catalog'])
  assert.match(textOf(reading()), /Reading the file…/)
  // The map keeps the refusal, and whether it has been read, for as long as the map is open.
  const map: Record<string, unknown> = { fileError: 'This file is 80 MiB.', fileErrorOffersImport: true, fileErrorSeen: false, onFileErrorSeen: () => void (map.fileErrorSeen = true) }
  const draw = mount(AddLayersPanel, Object.assign(map, { ...all, ...map }) as never)
  assert.match(textOf(draw()), /The file was not added\./)
  assert.doesNotMatch(textOf(draw()), /80 MiB/, 'the reason itself is on File')
  act(named(draw(), 'See why'), 'onClick')
  assert.deepEqual(pressed(draw()), ['File'])
  assert.match(textOf(draw()), /This file is 80 MiB\./)
  assert.doesNotMatch(textOf(draw()), /The file was not added\./, 'not said twice')
  const back = go(draw, 'Catalog')
  assert.doesNotMatch(textOf(back), /The file was not added\./, 'seen once, it is not brought up again')
  const again = mount(AddLayersPanel, map as never)
  assert.doesNotMatch(textOf(again()), /The file was not added\./, 'nor when the dialog is opened again')
  // Another file, refused in the same words while another source is showing.
  Object.assign(map, { fileError: null, fileBusy: true, fileErrorSeen: false })
  assert.match(textOf(again()), /Reading the file…/)
  Object.assign(map, { fileError: 'This file is 80 MiB.', fileBusy: false })
  assert.match(textOf(again()), /The file was not added\./, 'the same words are news about another file')
  assert.doesNotMatch(textOf(open()()), /Reading the file…|The file was not added/)
})

test('saving a web address to the catalog says whose it is: its owner’s alone until it is shared', async () => {
  const draw = open({ canSaveToCatalog: true, onSaveReference: async () => {} })
  const d = go(draw, 'Web address')
  act(findAll(d, (n) => n.type === 'input' && n.props['aria-label'] === 'Web address')[0], 'onChange', { target: { value: 'https://data.example.org/gauges.geojson' } })
  act(named(draw(), 'Check'), 'onClick')
  const said = textOf(await settle(draw, 3))
  assert.match(said, /Also save it to the catalog as a reference\. It is yours alone until you share it/)
  assert.doesNotMatch(said, /as a shared reference/, 'it is not shared by being saved')
})

test('Web address: checked, then added to the map, and the dialog says it is there', async () => {
  const draw = open()
  let d = go(draw, 'Web address')
  assert.match(textOf(d), /stays on its own server/)
  const field = (x: Drawn): Drawn => findAll(x, (n) => n.type === 'input' && n.props['aria-label'] === 'Web address')[0]
  assert.equal(named(d, 'Check')?.props.disabled, true, 'nothing to check yet')
  act(field(d), 'onChange', { target: { value: 'https://data.example.org/gauges.geojson' } })
  act(named(draw(), 'Check'), 'onClick')
  d = await settle(draw, 3)
  assert.match(textOf(d), /GeoJSON/)
  act(named(d, 'Add to map'), 'onClick')
  d = await settle(draw, 3)
  assert.deepEqual(said, ['external Stream gauges'])
  assert.deepEqual(pressed(d), ['Web address'], 'still on its source')
  const [news] = findAll(d, (n) => (n.type as unknown) === Callout)
  assert.equal(news.props.role, 'status')
  assert.equal(textOf(news).replace(/\s+/g, ' ').trim(), '“Stream gauges” is on the map.')
  assert.equal(field(d).props.value, '', 'ready for another')
  assert.deepEqual(asked, [], 'nothing was asked of the portal’s own server')
})

test('Sketch says what a sketch is, and only its own button starts one', () => {
  const draw = open()
  const d = go(draw, 'Sketch')
  assert.match(textOf(d), /saved with the map and\s+are not a layer in the catalog/)
  assert.deepEqual(said, [])
  act(named(d, 'Start sketching'), 'onClick')
  assert.deepEqual(said, ['sketch'])
})

test('Done is the dialog’s one way out, and it is not a filled button', () => {
  const d = open()()
  assert.equal(dialog(d).props.cancelLabel, null)
  const done = named(d, 'Done')
  assert.doesNotMatch(String(done?.props.className), /btn--primary/)
  act(done, 'onClick')
  assert.deepEqual(said, ['close'])
})
