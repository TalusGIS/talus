/// <reference types="node" />
// The row's menu: shut until its button is pressed, closed by choosing an act, by Escape and by a press anywhere
// else. Choosing an act gives the keyboard to the button, which is still in view when the list is not.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, hasKeyboard, leaveKeyboard, mount, standIn, textOf, type Drawn } from '../testing/screen.ts'

const heard: Record<string, (e: unknown) => void> = {}
const page = {
  activeElement: null as unknown,
  addEventListener: (kind: string, f: (e: unknown) => void) => void (heard[kind] = f),
  removeEventListener: (kind: string) => void delete heard[kind],
}
Object.assign(globalThis, { document: page, window: { innerHeight: 800 } })
// The page's own part (which acts there are, where the list fits, where a press landed) is stood in: no act
// to move between, room below, and a press is inside only when the test says so.
standIn(
  './menuDom',
  'export const actsOf = () => []; export const opensUp = () => false; export const heldAct = () => -1; export const isInside = (_root, target) => target?.inside === true',
)

const { default: Menu, MenuItem, MenuRule } = await import('./Menu.tsx')

const chosen: string[] = []
const drawn = (props: Record<string, unknown> = {}) =>
  mount(Menu, {
    label: 'More actions for Ana',
    children: [
      MenuItem({ onSelect: () => void chosen.push('transfer'), children: 'Transfer…' }),
      MenuRule(),
      MenuItem({ onSelect: () => void chosen.push('disable'), danger: true, children: 'Disable' }),
    ],
    ...props,
  } as never)
const button = (d: Drawn): Drawn => findAll(d, (n) => n.type === 'button' && n.props['aria-haspopup'] === 'menu')[0]
const list = (d: Drawn): Drawn => findAll(d, (n) => n.props.role === 'menu')[0]
const acts = (d: Drawn): Drawn[] => findAll(d, (n) => n.props.role === 'menuitem')

test('it is shut to begin with, says in words what its three dots are for, and keeps its acts on the page', () => {
  const d = drawn()()
  assert.equal(button(d).props['aria-label'], 'More actions for Ana')
  assert.equal(button(d).props['aria-expanded'], false)
  assert.equal(list(d).props.hidden, true)
  assert.deepEqual(acts(d).map(textOf), ['Transfer…', 'Disable'])
  assert.equal(findAll(d, (n) => n.props.role === 'separator').length, 1)
  assert.match(String(acts(d)[1].props.className), /menu__item--danger/)
})

test('the button opens it and shuts it; while it is open a press anywhere else shuts it', () => {
  const draw = drawn()
  act(button(draw()), 'onClick')
  assert.equal(list(draw()).props.hidden, false)
  assert.equal(button(draw()).props['aria-expanded'], true)
  assert.ok(heard.mousedown, 'listening for a press elsewhere only while open')
  heard.mousedown({ target: { inside: true } })
  assert.equal(list(draw()).props.hidden, false, 'a press inside it is its own')
  heard.mousedown({ target: {} })
  assert.equal(list(draw()).props.hidden, true)
  assert.equal(heard.mousedown, undefined)
  act(button(draw()), 'onClick')
  act(button(draw()), 'onClick')
  assert.equal(list(draw()).props.hidden, true)
})

test('choosing an act does it and shuts the menu', () => {
  chosen.length = 0
  const draw = drawn()
  act(button(draw()), 'onClick')
  const [transfer] = acts(draw())
  act(transfer, 'onClick')
  act(list(draw()), 'onClick', { target: { closest: (sel: string) => (sel === '[role="menuitem"]' ? {} : null) } })
  assert.deepEqual(chosen, ['transfer'])
  assert.equal(list(draw()).props.hidden, true)
})

// A dialog notes what had the keyboard when it opened and gives it back there. The act that was chosen is in
// the list, which is hidden by then and cannot take the keyboard; the button can.
test('choosing an act puts the keyboard on the button, so a dialog the act opens gives it back there', () => {
  const draw = drawn()
  act(button(draw()), 'onClick')
  assert.equal(hasKeyboard(button(draw())), false)
  act(list(draw()), 'onClick', { target: { closest: (sel: string) => (sel === '[role="menuitem"]' ? {} : null) } })
  assert.equal(hasKeyboard(button(draw())), true)
  act(button(draw()), 'onClick')
  leaveKeyboard()
  act(list(draw()), 'onClick', { target: { closest: () => null } })
  assert.equal(hasKeyboard(button(draw())), false, 'a press between two acts chooses nothing and moves nothing')
})

test('a press on the list that is not on an act leaves it open', () => {
  const draw = drawn()
  act(button(draw()), 'onClick')
  act(list(draw()), 'onClick', { target: { closest: () => null } })
  assert.equal(list(draw()).props.hidden, false)
})

test('Escape shuts it without reaching a dialog around it; Tab shuts it and lets the keyboard go on', () => {
  const draw = drawn()
  act(button(draw()), 'onClick')
  let stopped = 0
  act(list(draw()), 'onKeyDown', { key: 'Escape', stopPropagation: () => void stopped++, preventDefault: () => {} })
  assert.equal(list(draw()).props.hidden, true)
  assert.equal(stopped, 1)
  assert.equal(hasKeyboard(button(draw())), true, 'the keyboard is back on the button')
  act(button(draw()), 'onClick')
  let prevented = 0
  act(list(draw()), 'onKeyDown', { key: 'Tab', stopPropagation: () => {}, preventDefault: () => void prevented++ })
  assert.equal(list(draw()).props.hidden, true)
  assert.equal(prevented, 0, 'Tab is left to move on')
})

// Choosing an act puts the keyboard on the button, and the act is often what turns the menu off while it works.
// A button with the `disabled` attribute cannot hold the keyboard; one that only says it is off can.
test('a menu that is turned off cannot be opened, says so, and can still hold the keyboard', () => {
  const draw = drawn({ disabled: true })
  assert.equal(button(draw()).props['aria-disabled'], true)
  assert.equal(button(draw()).props.disabled, undefined, 'not the attribute, which would drop the keyboard')
  assert.match(String(button(draw()).props.className), /is-disabled/, 'drawn as a button that is off')
  act(button(draw()), 'onClick')
  assert.equal(list(draw()).props.hidden, true)
  assert.equal(button(drawn()()).props['aria-disabled'], undefined)
})
