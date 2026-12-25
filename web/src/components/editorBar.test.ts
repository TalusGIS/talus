/// <reference types="node" />
// The bar across the top of an editor: the way back, the title as a field, a mark while something is not saved,
// the editor's own tools, and its buttons at the right. Drawn with no browser and no server.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, textOf, type Drawn } from '../testing/screen.ts'

const { default: EditorBar, EditorError } = await import('./EditorBar.tsx')

const typed: string[] = []
const bar = (over: Record<string, unknown> = {}): Drawn =>
  mount(EditorBar, {
    back: { to: '/catalog?tab=dashboards', label: 'Dashboards' },
    title: 'Hydrant inspections',
    onTitle: (t: string) => void typed.push(t),
    titleLabel: 'Dashboard title',
    unsaved: false,
    ...over,
  } as never)()
const cls = (d: Drawn, name: string): Drawn[] => findAll(d, (n) => String(n.props.className ?? '').split(' ').includes(name))

test('the way back is first, names the list, and goes to it', () => {
  const d = bar()
  const first = (d.props.children as Drawn[])[0]
  assert.equal(first.props.to, '/catalog?tab=dashboards')
  assert.equal(textOf(first).trim(), 'Dashboards')
  assert.match(String(first.props.className), /editor-bar__back/)
})

test('the title is a field that says what it is, and a change is passed on', () => {
  const d = bar()
  const [field] = findAll(d, (n) => n.type === 'input')
  assert.equal(field.props.value, 'Hydrant inspections')
  assert.equal(field.props['aria-label'], 'Dashboard title')
  assert.equal(field.props.placeholder, 'Dashboard title', 'an empty field says what goes in it')
  assert.equal(findAll(bar({ placeholder: 'Untitled' }), (n) => n.type === 'input')[0].props.placeholder, 'Untitled')
  act(field, 'onChange', { target: { value: 'Hydrants' } })
  assert.deepEqual(typed, ['Hydrants'])
})

test('the mark is drawn only while something is not saved', () => {
  assert.equal(cls(bar(), 'map-header__chip').length, 0)
  const marks = cls(bar({ unsaved: true }), 'map-header__chip')
  assert.equal(marks.length, 1)
  assert.equal(textOf(marks[0]), 'Unsaved')
})

test('it wears the map bar’s styles, with tools after the title and the editor’s buttons last', () => {
  const d = bar({ tools: 'TOOLS', children: 'SAVE' })
  assert.match(String(d.props.className), /\bmap-header\b/, 'one look for every editor’s bar')
  const groups = cls(d, 'map-header__actions')
  assert.deepEqual(groups.map((g) => textOf(g)), ['TOOLS', 'SAVE'])
  const order = (d.props.children as Drawn[]).flat(3).filter((c) => c && typeof c === 'object')
  assert.equal(order[order.length - 1], groups[1], 'the editor’s buttons are the right-hand end')
  assert.equal(cls(bar({ children: 'SAVE' }), 'map-header__actions').length, 1, 'no tools, no empty group')
})

// Save is in the bar, which does not scroll; the page under it does. Why a save failed is said straight under
// the bar, in a line of its own that an editor draws between the bar and its page.
test('why a save failed is a line of its own that says it aloud, and is not there when there is nothing to say', () => {
  const line = mount(EditorError, { children: 'timezone must be an IANA zone name' } as never)()
  assert.equal(line.props.role, 'alert')
  assert.equal(line.props.className, 'editor__error')
  assert.equal(textOf(line), 'timezone must be an IANA zone name')
  assert.equal(mount(EditorError, { children: null } as never)(), null)
  assert.equal(mount(EditorError, { children: '' } as never)(), null)
})
