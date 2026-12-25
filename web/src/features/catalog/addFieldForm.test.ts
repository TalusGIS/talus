/// <reference types="node" />
// The add-a-field form, in New layer and in a layer's Manage dialog: a refusal is seen and read out. The form is
// taller than either dialog, and the message is at its end. The server is made up; nothing is sent anywhere.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, hasKeyboard, leaveKeyboard, mount, renew, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { AddFieldForm } = await import('./CustomFieldsSection.tsx')
const { ApiError } = await import('../../lib/api/index.ts')

type Handle = { submit: () => Promise<unknown>; isDirty: () => boolean; toMessage: () => void }
const handle: { current: Handle | null } = { current: null }
/** The names of pick lists the made-up server has already. */
const taken = new Set<string>()

beforeEach(() => {
  asked.length = 0
  handle.current = null
  taken.clear()
  renew(['talus-publisher'])
  server((r) => (r.method === 'POST' && r.path === '/custom-domains' ? (taken.has(String(r.body.name)) ? 409 : { id: 'dom' }) : []))
})

function open(onSubmit: (field: unknown) => Promise<void> | void = () => {}) {
  const { render } = AddFieldForm as unknown as { render: (props: object, ref: object) => unknown }
  return mount((props: object) => render(props, handle), {
    domains: [], accessToken: 't', busy: false, submitLabel: 'Add field', nextSortOrder: 10, onDomainsChanged: () => {}, onSubmit,
  })
}
const box = (d: Drawn, placeholder: string) => findAll(d, (n) => n.props.placeholder === placeholder)[0]
const fill = (draw: () => Drawn, placeholder: string, value: string) => act(box(draw(), placeholder), 'onChange', { target: { value } })
const add = (d: Drawn) => findAll(d, (n) => n.type === 'button' && textOf(n) === 'Add field')[0]
const alerts = (d: Drawn) => findAll(d, (n) => n.props.role === 'alert')

/** A text field named and given an alias. */
function named(draw: () => Drawn): void {
  fill(draw, 'ie. pipe_material', 'condition')
  fill(draw, 'ie. Pipe Material', 'Condition')
}
/** The same with a pick list made for it. */
function withNewList(draw: () => Drawn, name: string): void {
  named(draw)
  act(findAll(draw(), (n) => n.type === 'select')[1], 'onChange', { target: { value: 'picklist' } })
  act(findAll(draw(), (n) => n.type === 'input' && n.props.type === 'radio')[1], 'onChange')
  fill(draw, 'Domain name (e.g. Condition)', name)
  fill(draw, 'code', 'G')
  fill(draw, 'label', 'Good')
}

test('a new pick list whose name is taken: the reason is announced, with the keyboard on it', async () => {
  taken.add('Condition')
  const added: unknown[] = []
  const draw = open((f) => void added.push(f))
  withNewList(draw, 'Condition')
  act(add(draw()), 'onClick')
  let d = await settle(draw)
  assert.deepEqual(added, [], 'no field is added')
  assert.equal(alerts(d).length, 1)
  assert.match(textOf(alerts(d)[0]), /status 409/)
  assert.equal(hasKeyboard(alerts(d)[0]), true, 'the keyboard on it is what brings it into view')
  assert.equal(alerts(d)[0].props.tabIndex, -1, 'and it is no stop for Tab')

  // The same again, from somewhere else in the form.
  leaveKeyboard()
  act(add(draw()), 'onClick')
  assert.equal(hasKeyboard(alerts(await settle(draw))[0]), true)

  // Another name goes through, and nothing is left of the refusal.
  fill(draw, 'Domain name (e.g. Condition)', 'Pipe condition')
  act(add(draw()), 'onClick')
  d = await settle(draw)
  assert.equal(added.length, 1)
  assert.equal(alerts(d).length, 0)
})

test('whoever submitted the form out of sight can go to its message later; with none there, nothing moves', async () => {
  taken.add('Condition')
  const draw = open()
  withNewList(draw, 'Condition')
  draw()
  handle.current?.toMessage()
  assert.equal(alerts(draw()).length, 0)
  assert.equal(await handle.current?.submit(), null)
  await settle(draw)
  leaveKeyboard() // as when the form was hidden, and nothing in it could take the keyboard
  assert.equal(hasKeyboard(alerts(draw())[0]), false)
  handle.current?.toMessage()
  assert.equal(hasKeyboard(alerts(draw())[0]), true)
})

test('in Manage, where the field itself is sent, its refusal is announced in the same way', async () => {
  const draw = open(async () => {
    throw new ApiError(400, "fieldKey 'condition' is reserved.")
  })
  named(draw)
  act(add(draw()), 'onClick')
  const d = await settle(draw)
  assert.match(textOf(alerts(d)[0]), /is reserved/)
  assert.equal(hasKeyboard(alerts(d)[0]), true)
  assert.equal(box(d, 'ie. pipe_material').props.value, 'condition', 'what was typed stays')
})
