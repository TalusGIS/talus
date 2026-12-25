/// <reference types="node" />
// Manage asks before something typed in a section is left. A section can have several forms open at once (Fields
// has five), so what is unsaved is counted form by form: saving or putting away one form must not hide what is
// typed in another, nor leave the frame asking about a form that is no longer there. And a button inside a
// section that moves to another section goes through the same question as the list of sections does.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, textOf, type Drawn } from '../../testing/screen.ts'

const { default: ManageFrame } = await import('./ManageFrame.tsx')
const { SECTIONS } = await import('./manageSections.ts').then((m) => ({ SECTIONS: m.sectionsFor({ metadata: true, fields: true, opendata: true } as never) }))

type Watch = { touch: (form: string) => void; settle: (form: string) => void; go: ((id: string) => void) | null }
function frame(over: Record<string, unknown> = {}) {
  const went: string[] = []
  const draw = mount(ManageFrame as never, { title: 'Manage', sections: SECTIONS, active: 'fields', onChange: (id: string) => void went.push(id), onClose: () => {}, children: 'the section', ...over } as never) as () => Drawn
  const watch = (): Watch => findAll(draw(), (n) => typeof (n.props.value as Watch | undefined)?.touch === 'function')[0].props.value as Watch
  const unsaved = (): boolean => parts(draw(), 'Dialog')[0].props.dirty === true
  const asking = (): boolean => parts(draw(), 'Dialog').some((d) => d.props.title === 'Discard what you entered?')
  return { draw, watch, unsaved, asking, went }
}

test('each form is counted by itself: saving one leaves the other asked about, and a form put away is not', () => {
  const f = frame()
  assert.equal(f.unsaved(), false)
  f.watch().touch('add a field')
  f.watch().touch('rules')
  assert.equal(f.unsaved(), true)
  f.watch().settle('add a field') // that form was saved
  assert.equal(f.unsaved(), true, 'what is typed in the other form is still unsaved')
  f.watch().settle('rules') // that form was put away
  assert.equal(f.unsaved(), false, 'nothing is left to ask about')
  f.watch().settle('never touched') // settling what was never touched is no fault
})

test('a button in a section that leads to another section asks as the list of sections does', () => {
  const f = frame({ active: 'metadata' })
  f.watch().go!('opendata')
  assert.deepEqual(f.went, ['opendata'], 'with nothing unsaved it goes')
  f.watch().touch('metadata')
  f.watch().go!('opendata')
  assert.deepEqual(f.went, ['opendata'], 'with something typed it does not go')
  assert.equal(f.asking(), true)
  act(findAll(f.draw(), (n) => n.type === 'button' && textOf(n) === 'Discard')[0], 'onClick')
  assert.deepEqual(f.went, ['opendata', 'opendata'])
  assert.equal(f.unsaved(), false, 'and nothing is still counted as unsaved')
})

// A save already on its way can answer while the frame is asking whether to leave the section for another. Then
// nothing in the section is unsaved, and the question would say what is no longer so: it goes, and the person
// is where they were, on the section that now says it was saved.
test('the question about leaving a section goes when what it asks about is saved meanwhile, and nothing moves by itself', () => {
  const went: string[] = []
  const props = { title: 'Manage', sections: SECTIONS, active: 'metadata', onChange: (id: string) => void went.push(id), onClose: () => {}, children: 'the section', dirty: true }
  const draw = mount(ManageFrame as never, props as never) as () => Drawn
  const asking = (): boolean => parts(draw(), 'Dialog').some((d) => d.props.title === 'Discard what you entered?')
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === SECTIONS.find((x) => x.id === 'opendata')!.label)[0], 'onClick')
  assert.equal(asking(), true)
  props.dirty = false // the save answered
  draw()
  assert.equal(asking(), false)
  assert.deepEqual(went, [], 'no section was opened for the person')
  props.dirty = true
  draw()
  assert.equal(asking(), false, 'and the old question does not come back by itself')
})

// The owner of a save that is still to be sent must know that a question is on screen, whichever of the two it is:
// the dialog asks about closing, the frame about leaving the section.
test('the owner is told while the question about leaving a section is on screen, and when it goes', () => {
  const told: boolean[] = []
  const f = frame({ onAsking: (now: boolean) => void told.push(now) })
  assert.equal(typeof parts(f.draw(), 'Dialog')[0].props.onAsking, 'function', 'the dialog tells it of its own question')
  assert.deepEqual(told, [], 'nothing is asked, nothing is told')
  f.watch().touch('rules')
  f.watch().go!('opendata')
  f.draw()
  assert.deepEqual(told, [true])
  ;(parts(f.draw(), 'Dialog').find((d) => d.props.title === 'Discard what you entered?')!.props.onClose as () => void)() // Keep editing
  f.draw()
  assert.deepEqual(told, [true, false])
})
