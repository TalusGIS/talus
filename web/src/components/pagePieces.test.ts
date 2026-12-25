/// <reference types="node" />
// The page's shared pieces: the head, the empty list, the callout and the fold.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, textOf, type Drawn } from '../testing/screen.ts'

const { default: Callout } = await import('./Callout.tsx')
const { default: EmptyState } = await import('./EmptyState.tsx')
const { default: Fold } = await import('./Fold.tsx')
const { default: PageHeader } = await import('./PageHeader.tsx')

const classed = (d: unknown, name: string): Drawn[] => findAll(d, (n) => String(n.props.className ?? '').split(' ').includes(name))

// ---- the fold ----------------------------------------------------------------------------------------

test('folded text starts out of sight, with its one line and the toggle in view', () => {
  const d = mount(Fold, { lead: 'Pulls copy tables from your databases.', children: 'The long explanation.' } as never)()
  const toggle = findAll(d, (n) => n.type === 'button')[0]
  assert.equal(textOf(toggle), 'How this works')
  assert.equal(toggle.props['aria-expanded'], false)
  const body = classed(d, 'fold__body')[0]
  assert.equal(body.props.hidden, true)
  assert.equal(toggle.props['aria-controls'], body.props.id, 'the toggle names what it opens')
  assert.match(textOf(classed(d, 'fold__line')[0]), /^Pulls copy tables from your databases\. How this works$/)
})

test('the toggle opens the rest, and closes it again', () => {
  const draw = mount(Fold, { lead: 'One line.', children: 'The long explanation.' } as never)
  const toggle = (d: Drawn) => findAll(d, (n) => n.type === 'button')[0]
  act(toggle(draw()), 'onClick')
  let d = draw()
  assert.equal(toggle(d).props['aria-expanded'], true)
  assert.equal(classed(d, 'fold__body')[0].props.hidden, false)
  assert.equal(textOf(classed(d, 'fold__body')[0]), 'The long explanation.')
  act(toggle(d), 'onClick')
  d = draw()
  assert.equal(classed(d, 'fold__body')[0].props.hidden, true)
})

test('the folded text is on the page while folded: nothing is cut, only put away', () => {
  const d = mount(Fold, { children: 'Kept.' } as never)()
  assert.equal(textOf(classed(d, 'fold__body')[0]), 'Kept.')
})

// ---- the callout -------------------------------------------------------------------------------------

test('a callout carries its tone as a class and as an icon, and its title only when given one', () => {
  for (const tone of ['info', 'success', 'warning', 'danger', 'neutral'] as const) {
    const d = mount(Callout, { tone, children: 'Backups are kept on this host.' } as never)()
    assert.match(String((d as Drawn).props.className), new RegExp(`^callout callout--${tone}$`))
    const icon = classed(d, 'callout__icon')[0]
    assert.ok(icon, `${tone}: an icon`)
    assert.equal(icon.props['aria-hidden'], 'true', 'the icon repeats the tone; it is not read out')
    assert.equal(classed(d, 'callout__headline').length, 0)
    assert.equal(textOf(classed(d, 'callout__text')[0]), 'Backups are kept on this host.')
  }
  const titled = mount(Callout, { tone: 'warning', title: 'Not a disaster-recovery copy', children: 'Body.' } as never)()
  assert.equal(textOf(classed(titled, 'callout__headline')[0]), 'Not a disaster-recovery copy')
})

test('a callout says what it is to a screen reader only when told: news, a fault, or a named question', () => {
  assert.equal((mount(Callout, { children: 'x' } as never)() as Drawn).props.role, undefined)
  assert.equal((mount(Callout, { role: 'alert', children: 'x' } as never)() as Drawn).props.role, 'alert')
  const q = mount(Callout, { role: 'region', ariaLabel: 'Release notices', children: 'x' } as never)() as Drawn
  assert.equal(q.props.role, 'region')
  assert.equal(q.props['aria-label'], 'Release notices')
})

// ---- the empty list ----------------------------------------------------------------------------------

test('an empty list shows one line; a second line and an action only when given', () => {
  const bare = mount(EmptyState, { title: 'No domains yet.' } as never)()
  assert.equal(textOf(bare), 'No domains yet.')
  assert.equal(classed(bare, 'empty-state__detail').length, 0)
  assert.equal(classed(bare, 'empty-state__action').length, 0)

  const full = mount(EmptyState, { title: 'No connections yet', detail: 'A connection lets Talus pull a copy of a table.', action: 'the button' } as never)()
  assert.equal(textOf(classed(full, 'empty-state__title')[0]), 'No connections yet')
  assert.equal(textOf(classed(full, 'empty-state__detail')[0]), 'A connection lets Talus pull a copy of a table.')
  assert.equal(textOf(classed(full, 'empty-state__action')[0]), 'the button')
})

test('an action that is not offered to this person leaves no empty row for it', () => {
  const d = mount(EmptyState, { title: 'No groups yet.', action: false } as never)()
  assert.equal(classed(d, 'empty-state__action').length, 0)
})

// ---- the page head -----------------------------------------------------------------------------------

test('a page head has one h1, its label above it, and its actions beside it', () => {
  const d = mount(PageHeader, { eyebrow: 'Sharing', title: 'Groups', intro: 'One line.', actions: 'the buttons' } as never)()
  assert.deepEqual(findAll(d, (n) => n.type === 'h1').map(textOf), ['Groups'])
  assert.equal(textOf(classed(d, 'eyebrow')[0]), 'Sharing')
  assert.equal(textOf(classed(d, 'mp-head__actions')[0]), 'the buttons')
  assert.equal(textOf(classed(d, 'mp-intro')[0]), 'One line.')
})

test('a page with no actions for this person, no label or no introduction draws none', () => {
  const d = mount(PageHeader, { title: 'Catalog', actions: false } as never)()
  assert.equal(classed(d, 'mp-head__actions').length, 0)
  assert.equal(classed(d, 'eyebrow').length, 0)
  assert.equal(classed(d, 'mp-intro').length, 0)
})

test('the rest of an introduction is folded behind the line that stays', () => {
  const d = mount(PageHeader, { title: 'Data sources', intro: 'One line.', more: 'The long explanation.' } as never)()
  const fold = findAll(d, (n) => (n.type as unknown) === Fold)[0]
  assert.ok(fold, 'the fold is used')
  assert.equal(fold.props.lead, 'One line.')
  assert.equal(textOf(fold), 'The long explanation.')
})
