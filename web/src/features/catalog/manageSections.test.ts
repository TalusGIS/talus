/// <reference types="node" />
// Manage's list of sections: which an item has, their one order, where the rules fall, and the frame
// that draws them.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, textOf, type Drawn } from '../../testing/screen.ts'

const { openOn, sectionsFor, startsGroup } = await import('./manageSections.ts')
const { default: ManageFrame } = await import('./ManageFrame.tsx')

const ids = (s: { id: string }[]): string => s.map((x) => x.id).join(' ')

test('a layer with everything lists its sections in the one order', () => {
  const all = sectionsFor({ opendata: true, metadata: true, fields: true, relates: true, views: true, usein: true })
  assert.equal(ids(all), 'sharing opendata metadata fields relates views usein settings')
})

test('Sharing and Settings are there whatever else is', () => {
  assert.equal(ids(sectionsFor({})), 'sharing settings')
  assert.equal(ids(sectionsFor({ sharing: false, settings: false, metadata: true })), 'sharing metadata settings')
})

test('a section an item does not have is not listed', () => {
  // a table: no Relates; a view: no Fields and no Views
  assert.equal(ids(sectionsFor({ opendata: true, metadata: true, fields: true, views: true, usein: true })), 'sharing opendata metadata fields views usein settings')
  assert.equal(ids(sectionsFor({ opendata: true, metadata: true, usein: true })), 'sharing opendata metadata usein settings')
  // a field project
  assert.equal(ids(sectionsFor({ details: true, file: true })), 'sharing details file settings')
})

test('a rule is drawn where the group changes, and never above the first section', () => {
  const layer = sectionsFor({ opendata: true, metadata: true, fields: true, relates: true, views: true, usein: true })
  const ruled = layer.filter((_, i) => startsGroup(layer, i)).map((s) => s.id)
  assert.deepEqual(ruled, ['metadata', 'usein', 'settings'])
  const map = sectionsFor({ metadata: true })
  assert.deepEqual(map.filter((_, i) => startsGroup(map, i)).map((s) => s.id), ['metadata', 'settings'])
})

test('Manage opens on the section asked for only if the item has it', () => {
  const view = sectionsFor({ opendata: true, metadata: true, usein: true })
  assert.equal(openOn(view, 'metadata'), 'metadata')
  assert.equal(openOn(view, 'fields'), 'sharing')
  assert.equal(openOn(view, undefined), 'sharing')
})

const classed = (d: unknown, name: string): Drawn[] => findAll(d, (n) => String(n.props.className ?? '').split(' ').includes(name))

test('the frame lists the sections, marks the open one, and says which was asked for', () => {
  const sections = sectionsFor({ opendata: true, metadata: true, usein: true })
  const asked: string[] = []
  const drawn = mount(ManageFrame, {
    title: 'Manage “Hydrants”',
    sections,
    active: 'metadata',
    onChange: (id: string) => void asked.push(id),
    onClose: () => {},
    children: 'the section',
  } as never)()
  const links = classed(drawn, 'manage__link')
  assert.deepEqual(links.map((l) => textOf(l)), ['Sharing', 'Open Data', 'Metadata', 'Use in…', 'Settings'])
  assert.deepEqual(links.map((l) => l.props['aria-current']), [undefined, undefined, 'true', undefined, undefined])
  assert.deepEqual(links.map((l) => String(l.props.className).includes('manage__link--rule')), [false, false, true, true, true])
  act(links[3], 'onClick')
  assert.deepEqual(asked, ['usein'])
  // the same list as a select, for a narrow window
  const pick = findAll(classed(drawn, 'manage__pick')[0], (n) => n.type === 'select')[0]
  assert.equal(pick.props.value, 'metadata')
  act(pick, 'onChange', { target: { value: 'settings' } })
  assert.deepEqual(asked, ['usein', 'settings'])
  assert.equal(classed(drawn, 'manage__panel')[0].props['aria-label'], 'Metadata')
})

test('with something unsaved, opening another section asks first; Discard loses it and goes, Keep editing stays', () => {
  const sections = sectionsFor({ metadata: true })
  const said: string[] = []
  const draw = mount(ManageFrame, {
    title: 'Manage “Roads”', sections, active: 'sharing', dirty: true,
    onChange: (id: string) => void said.push(`open ${id}`), onDiscard: () => void said.push('discard'), onClose: () => {},
  } as never)
  const link = (name: string) => classed(draw(), 'manage__link').find((l) => textOf(l) === name)
  const question = () => findAll(draw(), (n) => n.props.title === 'Discard what you entered?')[0]
  act(link('Sharing'), 'onClick')
  assert.equal(question(), undefined, 'the open section is not a way out')
  act(link('Metadata'), 'onClick')
  assert.deepEqual(said, [], 'not yet')
  assert.match(textOf(question()), /in Sharing has not been saved/)
  ;(question().props.onClose as () => void)() // Keep editing
  assert.equal(question(), undefined)
  assert.deepEqual(said, [])
  act(link('Settings'), 'onClick')
  act(findAll(question(), (n) => n.type === 'button' && textOf(n) === 'Discard')[0], 'onClick')
  assert.deepEqual(said, ['discard', 'open settings'])
  assert.equal(question(), undefined)
})

test('a section’s own form tells the frame when it holds something, and when it no longer does', () => {
  const sections = sectionsFor({ metadata: true })
  const said: string[] = []
  const draw = mount(ManageFrame, { title: 'Manage “Roads”', sections, active: 'metadata', onChange: (id: string) => void said.push(id), onClose: () => {} } as never)
  const told = () => findAll(draw(), (n) => typeof (n.props.value as { touch?: unknown } | undefined)?.touch === 'function')[0].props.value as { touch: () => void; settle: () => void }
  const dialog = () => findAll(draw(), (n) => n.props.className === 'manage')[0]
  assert.equal(dialog().props.dirty, false)
  told().touch()
  assert.equal(dialog().props.dirty, true, 'closing asks')
  act(classed(draw(), 'manage__link')[0], 'onClick')
  assert.deepEqual(said, [], 'and so does leaving the section')
  told().settle()
  assert.equal(dialog().props.dirty, false)
})
