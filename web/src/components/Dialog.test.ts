/// <reference types="node" />
// The shared dialog: what closes it, what does not, and that typed input is not thrown away unasked.
// The keyboard's own rules (focus in, kept in, back; which dialog hears Escape) are in dialogFocus.test.ts;
// here the dialog is handed a stand-in for them that keeps what the dialog asked it to do on Escape.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, findAll, mount, standIn, textOf, type Drawn } from '../testing/screen.ts'

type Held = { escape: () => void; first: () => unknown; opener: unknown }
const held: Held[] = []
const page = { activeElement: null as unknown }
Object.assign(globalThis, { document: page, __held: held })
standIn(
  './dialogFocus',
  'export const openerOf = (doc) => doc.activeElement; export const hold = (_doc, parts, onEscape, opener) => { globalThis.__held.push({ escape: onEscape, first: () => parts().first, opener }); return () => {} }',
)

const { default: Dialog } = await import('./Dialog.tsx')
const { default: CloseButton } = await import('./CloseButton.tsx')

let closed: number
beforeEach(() => {
  closed = 0
  held.length = 0
})
const open = (over: Record<string, unknown> = {}) =>
  mount(Dialog, { title: 'Upload raster', onClose: () => void closed++, children: 'the form', ...over } as never)

const button = (d: Drawn, label: string) => findAll(d, (n) => n.type === 'button' && textOf(n) === label)[0]
const closeButton = (d: Drawn) => findAll(d, (n) => (n.type as unknown) === CloseButton)[0]
/** The question drawn over the dialog, if it is being asked. */
const question = (d: Drawn) => findAll(d, (n) => (n.type as unknown) === Dialog)[0]

test('Escape, the close button and Cancel each close a dialog in which nothing was typed', () => {
  for (const how of ['escape', 'close', 'cancel']) {
    closed = 0
    held.length = 0
    const draw = open()
    const d = draw()
    if (how === 'escape') held[0].escape()
    else if (how === 'close') act(closeButton(d), 'onClick')
    else act(button(d, 'Cancel'), 'onClick')
    assert.equal(closed, 1, how)
    assert.equal(question(draw()), undefined, `${how}: nothing to ask`)
  }
})

test('a click beside the dialog does nothing: the backdrop has no click handler, and a press on it closes nothing', () => {
  const draw = open({ dirty: true })
  const backdrop = findAll(draw(), (n) => n.props.className === 'modal__backdrop')[0]
  assert.ok(backdrop, 'the backdrop is drawn')
  const handlers = Object.keys(backdrop.props).filter((k) => /^on[A-Z]/.test(k))
  assert.deepEqual(handlers, ['onMouseDown'], 'only the press, which is kept from the page behind')
  let kept = 0
  act(backdrop, 'onMouseDown', { stopPropagation: () => void kept++ })
  assert.equal(kept, 1)
  assert.equal(closed, 0)
  assert.equal(question(draw()), undefined, 'and nothing is asked')
})

test('when something was typed, Escape, the close button and Cancel ask first, and close nothing', () => {
  for (const how of ['escape', 'close', 'cancel']) {
    closed = 0
    held.length = 0
    const draw = open({ dirty: true })
    const d = draw()
    if (how === 'escape') held[0].escape()
    else if (how === 'close') act(closeButton(d), 'onClick')
    else act(button(d, 'Cancel'), 'onClick')
    assert.equal(closed, 0, `${how}: not closed yet`)
    const q = question(draw())
    assert.ok(q, `${how}: the question is asked`)
    assert.equal(q.props.title, 'Discard what you entered?')
    assert.equal(q.props.role, 'alertdialog')
    assert.equal(q.props.cancelLabel, 'Keep editing')
  }
})

test('"Keep editing" takes the question away and leaves the dialog open with what was typed', () => {
  const draw = open({ dirty: true })
  act(button(draw(), 'Cancel'), 'onClick')
  ;(question(draw()).props.onClose as () => void)() // Keep editing, Escape and the question's own close button
  assert.equal(question(draw()), undefined)
  assert.equal(closed, 0)
  assert.match(textOf(draw()), /the form/)
})

test('"Discard" closes the dialog', () => {
  const draw = open({ dirty: true })
  draw()
  held[0].escape()
  const d = draw()
  const discard = findAll(question(d), (n) => n.type === 'button' && textOf(n) === 'Discard')[0]
  assert.match(String(discard.props.className), /\bbtn--primary\b/)
  act(discard, 'onClick')
  assert.equal(closed, 1)
  assert.equal(question(draw()), undefined)
})

// A save already on its way can answer while the question is on screen (a dialog that can be closed while
// it waits on a slow service). Then nothing typed is unsaved any more, and a question that still said
// "has not been saved" would be untrue: it goes, and the dialog stays, to show that it was saved.
test('the question goes when what it asks about is saved meanwhile; the dialog stays, and nothing closes by itself', () => {
  const props = { title: 'Details', onClose: () => void closed++, children: 'the form', dirty: true }
  const draw = mount(Dialog, props as never)
  draw()
  held[0].escape()
  assert.ok(question(draw()), 'asked, while something was unsaved')
  props.dirty = false // the save answered
  draw()
  assert.equal(question(draw()), undefined, 'nothing is left to ask about')
  assert.equal(closed, 0, 'the dialog is not closed for the person')
  props.dirty = true // something is typed again later
  draw()
  assert.equal(question(draw()), undefined, 'and the old question does not come back by itself')
  held[0].escape()
  assert.ok(question(draw()), 'it is asked again when closing is asked again')
})

test('while a request runs, nothing closes the dialog', () => {
  const draw = open({ busy: true })
  const d = draw()
  held[0].escape()
  assert.equal(closeButton(d).props.disabled, true)
  assert.equal(button(d, 'Cancel').props.disabled, true)
  ;(closeButton(d).props.onClick as () => void)() // even if the click got through
  assert.equal(closed, 0)
})

test('Cancel is the quiet button at the left of the footer; a dialog with nothing to cancel has none', () => {
  const d = open()()
  const foot = findAll(d, (n) => n.props.className === 'modal__foot')[0]
  const kids = findAll(foot.props.children, (n) => typeof n.type === 'string').map((n) => n.props.className)
  assert.deepEqual(kids, ['btn btn--ghost', 'modal__foot-lead', 'modal__foot-space', 'modal__foot-actions'])
  assert.equal(button(open({ cancelLabel: null })(), 'Cancel'), undefined)
  assert.equal(textOf(button(open({ cancelLabel: 'Close' })(), 'Close')), 'Close')
})

test('a question that guards an action starts with the keyboard on Cancel; a form does not', () => {
  open({ role: 'alertdialog' })()
  assert.ok(held[0].first(), 'Cancel is named as the place to start')
  held.length = 0
  open()()
  assert.equal(held[0].first(), null)
})

test('the dialog is named by its title, and says it is modal', () => {
  const d = open({ size: 'lg' })()
  const dialog = findAll(d, (n) => n.props.role === 'dialog')[0]
  const title = findAll(d, (n) => n.type === 'h2')[0]
  assert.equal(dialog.props['aria-modal'], 'true')
  assert.equal(dialog.props['aria-labelledby'], title.props.id)
  assert.match(String(dialog.props.className), /\bmodal--lg\b/)
  assert.equal(textOf(title), 'Upload raster')
})

test('a dialog that shows something once has no close button, and Escape does nothing', () => {
  const draw = open({ closable: false, cancelLabel: null })
  const d = draw()
  assert.equal(closeButton(d), undefined)
  assert.equal(button(d, 'Cancel'), undefined)
  held[0].escape()
  assert.equal(closed, 0)
})

test('a dialog told to work it out asks only once a field in it has been changed', () => {
  const draw = open({ dirty: 'auto' })
  act(button(draw(), 'Cancel'), 'onClick')
  assert.equal(closed, 1, 'nothing changed: it closes')

  closed = 0
  const again = open({ dirty: 'auto' })
  const body = findAll(again(), (n) => n.props.className === 'modal__body')[0]
  act(body, 'onChange') // what a field does when it is typed in
  act(button(again(), 'Cancel'), 'onClick')
  assert.equal(closed, 0)
  assert.ok(question(again()), 'the question is asked')
})

test('the dialog notes what had the keyboard before it was drawn, to give it back', () => {
  const opener = { name: 'the New user button' }
  page.activeElement = opener
  const draw = open()
  draw()
  assert.equal(held[0].opener, opener, 'handed on as it was when the dialog was first drawn')
  page.activeElement = { name: 'a field inside' }
  draw() // a later drawing does not change its mind
  assert.equal(held.length, 1)
  page.activeElement = null
})

// A long form scrolls inside the dialog while its button stays in the footer. Why the button did not do its work
// is drawn in a place of its own between the two, so it is in view whatever part of the form is.
test('the place for a refusal is between the content, which scrolls, and the buttons', () => {
  const d = open()()
  const shell = findAll(d, (n) => String(n.props.className ?? '').includes('modal--shell'))[0]
  const order = (shell.props.children as Drawn[]).flat().filter((c) => c && typeof c === 'object').map((c) => String(c.props.className))
  assert.deepEqual(order.slice(-3), ['modal__body', 'modal__alerts', 'modal__foot'])
})

// A dialog's owner may have a save that is not sent yet. Sent while "Discard what you entered?" is on screen, it
// would make the question untrue, so the owner is told when the question comes and when it goes.
test('the owner is told while the question is on screen: when it comes, and when it is answered', () => {
  const told: boolean[] = []
  const draw = mount(Dialog, { title: 'Details', onClose: () => {}, children: 'the form', dirty: true, onAsking: (now: boolean) => void told.push(now) } as never)
  draw()
  assert.deepEqual(told, [])
  held[0].escape()
  draw()
  assert.deepEqual(told, [true])
  ;(question(draw())!.props.onClose as () => void)() // "Keep editing"
  draw()
  assert.deepEqual(told, [true, false])
})
