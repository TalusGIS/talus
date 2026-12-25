/// <reference types="node" />
// Admin ▸ Geocoders: adding and editing happen in the shared dialog, not in the page; the type is said in
// words; Enabled is a switch that takes effect at once; and the caution about who can see the addresses is in
// view, not folded.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, asked, findAll, mount, parts, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: GeocodersView } = await import('./GeocodersView.tsx')

const geocoder = (id: string, over: Record<string, unknown> = {}) => ({
  id, name: `Locator ${id}`, type: 'nominatim', url: 'https://geocode.example.org', outSR: 4326, extent: null, order: 0, enabled: true,
  layerId: null, addressFields: null, localityFields: [], hasToken: false, tokenHint: null, tokenUnavailable: false, ...over,
})
const LIST = [
  geocoder('a'),
  geocoder('b', { type: 'internal', url: null, layerId: 'tal_00000001', addressFields: ['address'], enabled: false }),
]
function serve(): void {
  asked.length = 0
  server((r) => {
    if (r.path === '/geocoders' && r.method === 'GET') return LIST
    if (r.path.startsWith('/geocoders/') && r.method === 'PUT') return geocoder('a', r.body)
    return [] // the layers that may be searched, and a layer's fields: none here
  })
}
const rows = (d: Drawn): Drawn[] => findAll(d, (n) => n.type === 'tr').slice(1)
const cells = (row: Drawn): string[] => findAll(row, (n) => n.type === 'td').map((c) => textOf(c).trim())
const button = (d: unknown, said: string): Drawn => findAll(d, (n) => n.type === 'button' && textOf(n).trim() === said)[0]
const head = (d: Drawn): Drawn => parts(d, 'AdminHead')[0]

test('the type is said in the form’s own words, not by its stored name', async () => {
  serve()
  const d = await settle(mount(GeocodersView, {}))
  assert.deepEqual(rows(d).map((r) => cells(r)[2]), ['Nominatim (OSS)', 'Your address layer (this portal)'])
})

test('nothing of the form is in the page; Add opens it in the shared dialog, and the page keeps its Add button', async () => {
  serve()
  const draw = mount(GeocodersView, {})
  const d = await settle(draw)
  assert.equal(parts(d, 'Dialog').length, 0)
  act(button(head(d).props.actions, 'Add geocoder'), 'onClick')
  const [dialog] = parts(draw(), 'Dialog')
  assert.equal(dialog.props.title, 'Add geocoder')
  assert.equal(dialog.props.dirty, false)
  const name = (): Drawn => findAll(parts(draw(), 'Dialog')[0], (n) => n.type === 'input')[0]
  act(name(), 'onChange', { target: { value: 'County' } })
  assert.equal(parts(draw(), 'Dialog')[0].props.dirty, true, 'closing with something typed asks first')
  act(name(), 'onChange', { target: { value: '' } })
  assert.equal(dialog.props.size, 'md')
  assert.ok(button(head(draw()).props.actions, 'Add geocoder'), 'the head does not lose its button while the dialog is open')
  const actions = parts(dialog, 'DialogActions')[0]
  assert.deepEqual(findAll(actions, (n) => n.type === 'button').map((b) => textOf(b).trim()), ['Test', 'Add geocoder'])
  act(dialog, 'onClose')
  assert.equal(parts(draw(), 'Dialog').length, 0)
})

test('Edit opens the same dialog on that geocoder, named', async () => {
  serve()
  const draw = mount(GeocodersView, {})
  act(button(rows(await settle(draw))[1], 'Edit'), 'onClick')
  const [dialog] = parts(await settle(draw), 'Dialog')
  assert.equal(textOf(dialog.props.title), 'Edit “Locator b”')
  assert.equal(textOf(button(parts(dialog, 'DialogActions')[0], 'Save changes')), 'Save changes')
  // an address layer's form: who will see the addresses is said in view, and only the how-to is folded
  const [caution] = parts(dialog, 'Callout')
  assert.equal(caution.props.tone, 'warning')
  assert.match(textOf(caution), /every signed-in member will be able to search and see these addresses/)
  for (const fold of parts(dialog, 'Fold')) assert.doesNotMatch(textOf(fold), /every signed-in member/)
})

test('Enabled is a switch that says how it stands, and changing it is saved at once', async () => {
  serve()
  const draw = mount(GeocodersView, {})
  const d = await settle(draw)
  const switches = rows(d).map((r) => findAll(r, (n) => n.type === 'input' && n.props.type === 'checkbox')[0])
  assert.deepEqual(switches.map((s) => s.props.checked), [true, false])
  assert.equal(switches[0].props['aria-label'], 'Locator a is offered in the map’s search')
  act(switches[0], 'onChange')
  await settle(draw)
  const put = asked.find((r) => r.method === 'PUT')
  assert.equal(put?.path, '/geocoders/a')
  assert.equal(put?.body.enabled, false)
  assert.equal(put?.body.name, 'Locator a', 'the rest of it is sent as it was')
})

// ---- the form's own Test ------------------------------------------------------------------------------------

/** A server whose answer to Test is held until the test lets it go. */
function serveWithTest(): { answer: (r: unknown) => void } {
  let give: (r: unknown) => void = () => {}
  asked.length = 0
  server((r) => {
    if (r.path === '/geocoders' && r.method === 'GET') return LIST
    if (r.path === '/geocoders/test') return new Promise((ok) => { give = ok })
    return []
  })
  return { answer: (r) => give(r) }
}
const said = (dialog: Drawn): string => textOf(parts(dialog, 'DialogActions')[0]).replace(/\s+/g, ' ')

test('a Test’s result belongs to the opening of the form it was run in: the next form opened shows none', async () => {
  const held = serveWithTest()
  const draw = mount(GeocodersView, {})
  act(button(rows(await settle(draw))[0], 'Edit'), 'onClick')
  act(button(parts(await settle(draw), 'Dialog')[0], 'Test'), 'onClick')
  held.answer({ ok: true, sampleCount: 3 })
  assert.match(said(parts(await settle(draw), 'Dialog')[0]), /3 results/)
  act(parts(draw(), 'Dialog')[0], 'onClose')
  act(button(head(draw()).props.actions, 'Add geocoder'), 'onClick')
  assert.doesNotMatch(said(parts(await settle(draw), 'Dialog')[0]), /result|Testing|No response/, 'a form nobody has tested says nothing of a test')
})

test('a Test still running when its form is closed does not report into the next one', async () => {
  const held = serveWithTest()
  const draw = mount(GeocodersView, {})
  act(button(rows(await settle(draw))[0], 'Edit'), 'onClick')
  act(button(parts(await settle(draw), 'Dialog')[0], 'Test'), 'onClick')
  assert.match(said(parts(await settle(draw), 'Dialog')[0]), /Testing…/)
  act(parts(draw(), 'Dialog')[0], 'onClose')
  act(button(rows(draw())[1], 'Edit'), 'onClick')
  held.answer({ ok: true, sampleCount: 3 }) // the first geocoder's answer, arriving late
  assert.doesNotMatch(said(parts(await settle(draw), 'Dialog')[0]), /result|Testing|No response/)
})

test('why a save was refused is said in the dialog’s fixed line above its buttons, not at the foot of the form', async () => {
  asked.length = 0
  server((r) => {
    if (r.path === '/geocoders' && r.method === 'GET') return LIST
    if (r.method === 'PUT') return 409
    return []
  })
  const draw = mount(GeocodersView, {})
  act(button(rows(await settle(draw))[0], 'Edit'), 'onClick')
  act(button(parts(await settle(draw), 'Dialog')[0], 'Save changes'), 'onClick')
  const dialog = parts(await settle(draw), 'Dialog')[0]
  const refusal = parts(dialog, 'DialogError')[0]
  assert.ok(refusal && textOf(refusal).trim() !== '', 'the refusal is in the fixed line')
  assert.equal(findAll(dialog, (n) => n.props.className === 'sign-form__error').length, 0)
})

// Half of this form's changes are made with buttons, which no field's change announces.
test('a stored token cleared with its button is something to lose, and taken back it is not', async () => {
  server((r) => (r.path === '/geocoders' && r.method === 'GET' ? [geocoder('a', { type: 'arcgis', hasToken: true, tokenHint: '1234' })] : []))
  const draw = mount(GeocodersView, {})
  act(button(rows(await settle(draw))[0], 'Edit'), 'onClick')
  const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
  assert.equal(dialog().props.dirty, false)
  act(button(dialog(), 'Clear'), 'onClick')
  assert.equal(dialog().props.dirty, true)
  act(button(dialog(), 'Undo'), 'onClick')
  assert.equal(dialog().props.dirty, false, 'taken back')
  act(button(dialog(), 'Replace'), 'onClick')
  assert.equal(dialog().props.dirty, false, 'the box for a new token is shown; nothing is in it')
  act(findAll(dialog(), (n) => n.type === 'input' && n.props.type === 'password')[0], 'onChange', { target: { value: 'new' } })
  assert.equal(dialog().props.dirty, true)
})
