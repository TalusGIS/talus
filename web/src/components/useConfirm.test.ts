/// <reference types="node" />
// The question before something is deleted, asked from a row of a list. What the rule does with the rows is in
// dialogFocus.test.ts; here, that the question notes its row when it is asked and acts once it has closed.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { findAll, mount, settle, type Drawn } from '../testing/screen.ts'

const page = { activeElement: null as unknown, body: {} }
Object.assign(globalThis, { document: page })

const { default: useConfirm } = await import('./useConfirm.tsx')
const { default: ConfirmDialog } = await import('./ConfirmDialog.tsx')

/** Two rows, each with one button; the first row's button asks the question. */
function twoRows() {
  const took: string[] = []
  const control = (name: string) => ({ focus: () => void took.push(name) })
  const part = (controls: unknown[]) => ({ isConnected: true, parentElement: null, nextElementSibling: null as unknown, previousElementSibling: null, contains: () => false, querySelectorAll: () => controls, focus: () => {} })
  const second = part([control('the next row')])
  const first = part([])
  first.nextElementSibling = second
  const asker = { ...control('delete'), closest: () => first }
  return { first, asker, took }
}

let ask: ReturnType<typeof useConfirm>['confirm']
const Host = (): unknown => {
  const { confirm, confirmDialog } = useConfirm()
  ask = confirm
  return confirmDialog
}
const question = (d: Drawn | null) => findAll(d, (n) => (n.type as unknown) === ConfirmDialog)[0]

test('after a confirmed delete has removed the row, the keyboard is on the row beside it', async () => {
  const { first, asker, took } = twoRows()
  const draw = mount(Host, {})
  draw()
  page.activeElement = asker
  ask({ title: 'Delete “Hydrants”?', confirmLabel: 'Delete layer', onConfirm: async () => { first.isConnected = false } })
  page.activeElement = { focus: () => {} } // the dialog's own Cancel
  ;(question(draw()).props.onConfirm as () => void)()
  assert.deepEqual(took, [], 'nothing moves while the question is up')
  page.activeElement = page.body // the dialog is gone, and so is what opened it
  assert.equal(question(await settle(draw)), undefined)
  assert.deepEqual(took, ['the next row'])
})

test('after Cancel, or a delete that was refused, nothing is moved', async () => {
  for (const how of ['onCancel', 'onConfirm']) {
    const { asker, took } = twoRows()
    const draw = mount(Host, {})
    draw()
    page.activeElement = asker
    ask({ title: 'Delete “Hydrants”?', confirmLabel: 'Delete layer', onConfirm: async () => {} }) // the row stays
    ;(question(draw()).props[how] as () => void)()
    page.activeElement = page.body
    assert.equal(question(await settle(draw)), undefined, how)
    assert.deepEqual(took, [], how)
  }
})
