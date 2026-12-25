/// <reference types="node" />
// The shared wizard: one row of buttons in every wizard, and a trail that says where the person is.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'

import { act, findAll, mount, standIn, textOf, type Drawn } from '../testing/screen.ts'

// The keyboard's rules are tested in dialogFocus.test.ts. Here they are stood in for, and the stand-in counts
// how often the wizard asks for the keyboard to be put back into the dialog.
const regained = { times: 0 }
Object.assign(globalThis, { document: { activeElement: null }, __regained: regained })
standIn(
  './dialogFocus',
  'export const regain = () => void globalThis.__regained.times++; export const openerOf = () => null; export const hold = () => () => {}',
)

const { default: Wizard, StepTrail } = await import('./Wizard.tsx')
const { default: Dialog, DialogActions } = await import('./Dialog.tsx')

const STEPS = ['Source', 'File', 'Fields', 'Review']
const went: string[] = []
const open = (step: number, over: Record<string, unknown> = {}) =>
  mount(Wizard, {
    title: 'Import', steps: STEPS, step, finishLabel: 'Import', busyLabel: 'Importing…',
    onBack: () => void went.push('back'), onNext: () => void went.push('next'), onFinish: () => void went.push('finish'),
    onClose: () => void went.push('close'), children: 'this step', ...over,
  } as never)()

/** The buttons the wizard hands to the dialog's footer, in order: [label, classes]. */
const actions = (d: Drawn) =>
  findAll(findAll(d, (n) => (n.type as unknown) === DialogActions)[0], (n) => n.type === 'button').map((b) => [textOf(b), b.props.className])
const press = (d: Drawn, label: string) => act(findAll(d, (n) => n.type === 'button' && textOf(n) === label)[0], 'onClick')

test('the first step has Next and no Back; Next is the one filled button', () => {
  assert.deepEqual(actions(open(0)), [['Next', 'btn btn--primary']])
})

test('a middle step has Back, plain, then Next, filled and last', () => {
  assert.deepEqual(actions(open(2)), [['Back', 'btn'], ['Next', 'btn btn--primary']])
})

test('the last step has no Next: its button is named for what the wizard does, and is filled like Next', () => {
  assert.deepEqual(actions(open(3)), [['Back', 'btn'], ['Import', 'btn btn--primary']])
})

test('Back, Next and the last button each do their one thing', () => {
  went.length = 0
  press(open(1), 'Back')
  press(open(1), 'Next')
  press(open(3), 'Import')
  assert.deepEqual(went, ['back', 'next', 'finish'])
})

test('a step that is not filled in cannot be left forwards, and can be left backwards', () => {
  went.length = 0
  const d = open(1, { canNext: false })
  press(d, 'Next')
  press(d, 'Back')
  assert.deepEqual(went, ['back'])
  press(open(3, { canFinish: false }), 'Import')
  assert.deepEqual(went, ['back'])
})

test('while the work runs the last button says so and nothing can be pressed', () => {
  went.length = 0
  const d = open(3, { busy: true })
  assert.deepEqual(actions(d).map(([label]) => label), ['Back', 'Importing…'])
  press(d, 'Back')
  press(d, 'Importing…')
  assert.deepEqual(went, [])
})

test('Cancel and closing are the dialog’s: the wizard passes on what was typed and whether it is busy', () => {
  const d = open(1, { dirty: true, busy: false })
  const dialog = findAll(d, (n) => (n.type as unknown) === Dialog)[0]
  assert.equal(dialog.props.dirty, true)
  assert.equal(dialog.props.busy, false)
  assert.equal(dialog.props.title, 'Import')
  assert.equal(findAll(d, (n) => n.type === 'button' && textOf(n) === 'Cancel').length, 0, 'the wizard writes no Cancel of its own')
})

test('work that goes on without the dialog turns the row off and still lets the dialog close', () => {
  went.length = 0
  const d = open(3, { busy: true, locked: false })
  press(d, 'Importing…')
  assert.deepEqual(went, [], 'the row is off')
  assert.equal(findAll(d, (n) => (n.type as unknown) === Dialog)[0].props.busy, false, 'the dialog is not held')
  assert.equal(findAll(open(3, { busy: true }), (n) => (n.type as unknown) === Dialog)[0].props.busy, true, 'held, unless said otherwise')
})

test('the trail names every step, ticks the ones done and marks the current one', () => {
  const d = mount(StepTrail, { steps: STEPS, current: 2 })()
  const steps = findAll(d, (n) => n.type === 'li')
  assert.deepEqual(steps.map((s) => s.props.className), ['steps__step is-done', 'steps__step is-done', 'steps__step is-current', 'steps__step'])
  assert.deepEqual(steps.map((s) => s.props['aria-current']), [undefined, undefined, 'step', undefined])
  assert.deepEqual(steps.map((s) => textOf(findAll(s, (n) => n.props.className === 'steps__name')[0])), STEPS)
  // A done step shows a tick in place of its number; the others show their number.
  assert.deepEqual(steps.map((s) => textOf(findAll(s, (n) => n.props.className === 'steps__badge')[0])), ['', '', '3', '4'])
})

test('in a narrow window the trail is one line: the step’s number, how many, and its name', () => {
  const d = mount(StepTrail, { steps: STEPS, current: 1 })()
  assert.equal(textOf(findAll(d, (n) => n.props.className === 'steps__short')[0]), 'Step 2 of 4 · File')
})

test('once the steps are behind the person, every one is ticked and the one line says so', () => {
  const d = mount(StepTrail, { steps: STEPS, current: STEPS.length })()
  const steps = findAll(d, (n) => n.type === 'li')
  assert.deepEqual(steps.map((s) => s.props.className), STEPS.map(() => 'steps__step is-done'))
  assert.deepEqual(steps.map((s) => s.props['aria-current']), STEPS.map(() => undefined))
  assert.equal(textOf(findAll(d, (n) => n.props.className === 'steps__short')[0]), 'All 4 steps done')
})

// ---- what a wizard may ask for beyond Back and Next --------------------------------------------------

test('the second click of a double-click presses nothing: not Next, not Back, not the last button', () => {
  // The last button is drawn where Next was. A double-click on Next must not also do the work.
  went.length = 0
  const twice = { detail: 2 }
  act(findAll(open(1), (n) => n.type === 'button' && textOf(n) === 'Next')[0], 'onClick', twice)
  act(findAll(open(1), (n) => n.type === 'button' && textOf(n) === 'Back')[0], 'onClick', twice)
  act(findAll(open(3), (n) => n.type === 'button' && textOf(n) === 'Import')[0], 'onClick', twice)
  assert.deepEqual(went, [])
  // The first click counts, and so does the keyboard, whose press is never a double-click.
  act(findAll(open(1), (n) => n.type === 'button' && textOf(n) === 'Next')[0], 'onClick', { detail: 1 })
  act(findAll(open(3), (n) => n.type === 'button' && textOf(n) === 'Import')[0], 'onClick', { detail: 0 })
  assert.deepEqual(went, ['next', 'finish'])
})

test('a step can name its forward button for what pressing it does', () => {
  went.length = 0
  const d = open(1, { nextLabel: 'Continue: ask these servers' })
  assert.deepEqual(actions(d), [['Back', 'btn'], ['Continue: ask these servers', 'btn btn--primary']])
  press(d, 'Continue: ask these servers')
  assert.deepEqual(went, ['next'])
})

test('where the wizard can finish early, the last button is offered plain, before the filled Next', () => {
  went.length = 0
  const d = open(1, { early: true })
  assert.deepEqual(actions(d), [['Back', 'btn'], ['Import', 'btn'], ['Next', 'btn btn--primary']])
  press(d, 'Import')
  assert.deepEqual(went, ['finish'])
  // It obeys the same rule as on the last step, where it is the only forward button and is filled.
  press(open(1, { early: true, canFinish: false }), 'Import')
  assert.deepEqual(went, ['finish'])
  assert.deepEqual(actions(open(3, { early: true })), [['Back', 'btn'], ['Import', 'btn btn--primary']])
})

test('a step’s own buttons come first, before Back', () => {
  const d = open(2, { extra: createElement('button', { type: 'button', className: 'btn' }, 'Save the report') })
  assert.deepEqual(actions(d).map(([label]) => label), ['Save the report', 'Back', 'Next'])
})

test('once the work has started, the caller’s buttons take the row and the quiet button can be renamed', () => {
  const d = open(STEPS.length, {
    cancelLabel: 'Close',
    actions: createElement('button', { type: 'button', className: 'btn btn--primary' }, 'Open the layer'),
  })
  assert.deepEqual(actions(d), [['Open the layer', 'btn btn--primary']])
  assert.equal(findAll(d, (n) => (n.type as unknown) === Dialog)[0].props.cancelLabel, 'Close')
  const subhead = findAll(d, (n) => (n.type as unknown) === Dialog)[0].props.subhead as { props: { steps: string[]; current: number } }
  const trail = mount(StepTrail, subhead.props)()
  assert.equal(findAll(trail, (n) => n.type === 'li' && n.props.className === 'steps__step is-done').length, STEPS.length)
})

// Next and the last step's button are two buttons: pressing Next by keyboard on the step before the last takes
// the pressed button off the page, and the keyboard with it. The same when Back leaves on the first step, and
// when the caller's buttons take the row.
test('each time the step changes, and when the steps are over, the wizard asks for the keyboard to be put back in the dialog', () => {
  const now: Record<string, unknown> = { step: 2 }
  const draw = mount((p: object) => Wizard({ ...p, ...now } as never), {
    title: 'Import', steps: STEPS, finishLabel: 'Import', onBack: () => {}, onNext: () => {}, onFinish: () => {}, onClose: () => {},
  } as never)
  draw()
  const atOpening = regained.times
  draw()
  assert.equal(regained.times, atOpening, 'not on a drawing that changes no step')
  now.step = 3
  draw()
  assert.equal(regained.times, atOpening + 1, 'onto the last step')
  now.step = 2
  draw()
  assert.equal(regained.times, atOpening + 2, 'and back')
  now.step = 4
  now.actions = createElement('button', null, 'Open the layer')
  draw()
  assert.equal(regained.times, atOpening + 3, 'the steps are over')
  draw()
  assert.equal(regained.times, atOpening + 3)
})

// Once the work has started, the caller's buttons stand where the last button stood. If the work answers between
// the two clicks of a double-click, the second click would land on one of them ("Cancel import"). The whole row
// takes no second click, whichever button is under it.
test('the row of buttons takes no second click of a double-click, the caller’s own buttons included', () => {
  const d = open(4, { actions: createElement('button', { type: 'button' }, 'Cancel import') })
  const [row] = findAll(findAll(d, (n) => (n.type as unknown) === DialogActions)[0], (n) => typeof n.props.onClickCapture === 'function')
  assert.ok(row, 'the buttons are inside something that hears a click before they do')
  assert.equal(textOf(row), 'Cancel import')
  const click = (detail: number) => {
    const e = { detail, stopped: 0, stopPropagation() { this.stopped++ }, preventDefault() {} }
    ;(row.props.onClickCapture as (e: unknown) => void)(e)
    return e.stopped
  }
  assert.equal(click(1), 0, 'a click reaches its button')
  assert.equal(click(2), 1, 'the second of a double-click does not')
  assert.equal(click(0), 0, 'a press from the keyboard always counts')
})
