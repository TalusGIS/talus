/// <reference types="node" />
// The choice cards (a wizard's first question) and the file picker's box.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, textOf, type Drawn } from '../testing/screen.ts'

const { default: ChoiceCards } = await import('./ChoiceCards.tsx')
const { default: FilePicker } = await import('./FilePicker.tsx')

const classed = (d: unknown, name: string): Drawn[] => findAll(d, (n) => String(n.props.className ?? '').split(' ').includes(name))

// ---- the choice cards --------------------------------------------------------------------------------

const KINDS = [
  { value: 'blank', title: 'Blank layer', detail: 'Points, lines or polygons.' },
  { value: 'table', title: 'Table', detail: 'Rows with no geometry.' },
  { value: 'tasks', title: 'Task layer' },
]

test('the cards are one group of radio buttons: one name, one of them checked', () => {
  const d = mount(ChoiceCards, { label: 'Kind of layer', name: 'kind', choices: KINDS, value: 'table', onChange: () => {} } as never)()
  assert.equal(d.props.role, 'radiogroup')
  assert.equal(d.props['aria-label'], 'Kind of layer')
  const radios = findAll(d, (n) => n.type === 'input')
  assert.deepEqual(radios.map((r) => [r.props.type, r.props.name, r.props.checked]), [['radio', 'kind', false], ['radio', 'kind', true], ['radio', 'kind', false]])
  // Each radio sits inside its card's label, so the whole card chooses it and its words name it.
  const cards = findAll(d, (n) => n.type === 'label')
  assert.deepEqual(cards.map((c) => c.props.className), ['choice', 'choice is-on', 'choice'])
  assert.deepEqual(cards.map((c) => textOf(classed(c, 'choice__title')[0])), ['Blank layer', 'Table', 'Task layer'])
  assert.deepEqual(cards.map((c) => classed(c, 'choice__detail').length), [1, 1, 0])
})

test('choosing a card tells the caller which; a card that is off cannot be chosen', () => {
  const chosen: string[] = []
  const choices = [...KINDS.slice(0, 2), { ...KINDS[2], disabled: true }]
  const d = mount(ChoiceCards, { label: 'Kind', name: 'kind', choices, value: 'blank', onChange: (v: string) => void chosen.push(v) } as never)()
  const radios = findAll(d, (n) => n.type === 'input')
  act(radios[1], 'onChange')
  act(radios[2], 'onChange')
  assert.deepEqual(chosen, ['table'])
  assert.deepEqual(findAll(d, (n) => n.type === 'label').map((c) => c.props.className), ['choice is-on', 'choice', 'choice is-off'])
})

// ---- the file picker ---------------------------------------------------------------------------------

const picked = (files: { name: string; size: number }[]) => ({ target: { files } })
const button = (d: Drawn) => findAll(d, (n) => n.type === 'button')[0]

test('before a file is chosen the box says so, with the kinds of file it takes', () => {
  const d = mount(FilePicker, { onChange: () => {}, hint: 'GeoPackage, up to 2 GB' } as never)()
  assert.match(String(d.props.className), /\bfile-pick--empty\b/)
  assert.equal(textOf(classed(d, 'file-pick__what')[0]), 'No file chosenGeoPackage, up to 2 GB')
  assert.equal(textOf(button(d)), 'Choose file')
})

test('a chosen file shows its name and size, and the button offers another', () => {
  const seen: unknown[] = []
  const draw = mount(FilePicker, { onChange: (e: unknown) => void seen.push(e), hint: 'GeoPackage, up to 2 GB', ariaLabel: 'raster file' } as never)
  assert.equal(button(draw()).props['aria-label'], 'Choose file: raster file')
  const event = picked([{ name: 'roads.gpkg', size: 2 * 1024 * 1024 }])
  act(findAll(draw(), (n) => n.type === 'input')[0], 'onChange', event)
  const d = draw()
  assert.doesNotMatch(String(d.props.className), /\bfile-pick--empty\b/)
  assert.equal(textOf(classed(d, 'file-pick__name')[0]), 'roads.gpkg')
  assert.equal(textOf(classed(d, 'file-pick__hint')[0]), '2.0 MB', 'the size takes the place of the kinds it takes')
  assert.equal(textOf(button(d)), 'Choose another')
  assert.equal(button(d).props['aria-label'], 'Choose another: raster file')
  assert.deepEqual(seen, [event], 'the caller is handed the input’s own event')
})

test('closing the browser’s picker without choosing keeps the last choice in the box', () => {
  const draw = mount(FilePicker, { onChange: () => {} } as never)
  const input = (d: Drawn) => findAll(d, (n) => n.type === 'input')[0]
  act(input(draw()), 'onChange', picked([{ name: 'a.csv', size: 10 }]))
  act(input(draw()), 'onChange', picked([]))
  assert.equal(textOf(classed(draw(), 'file-pick__name')[0]), 'a.csv')
})

test('a caller that keeps the file itself decides what the box shows, also on a picker drawn afresh', () => {
  const held = mount(FilePicker, { onChange: () => {}, file: { name: 'kept.zip', size: 3 * 1024 * 1024 } } as never)()
  assert.equal(textOf(classed(held, 'file-pick__name')[0]), 'kept.zip')
  assert.equal(textOf(classed(held, 'file-pick__hint')[0]), '3.0 MB')
  assert.equal(textOf(button(held)), 'Choose another')
  const none = mount(FilePicker, { onChange: () => {}, file: null } as never)
  act(findAll(none(), (n) => n.type === 'input')[0], 'onChange', picked([{ name: 'ignored.csv', size: 1 }]))
  assert.match(String(none().props.className), /\bfile-pick--empty\b/, 'the caller said it holds none')
})
