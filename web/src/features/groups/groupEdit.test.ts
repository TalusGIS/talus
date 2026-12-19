import assert from 'node:assert/strict'
import { test } from 'node:test'

import { groupEdit } from './groupEdit.ts'

const opened = { name: 'Signs Team', summary: 'Crews', protect: false }

test('a save holds only what was changed in the form', () => {
  // Somebody else renamed the group and turned protection on while the form was open: neither is sent back.
  assert.deepEqual(groupEdit(opened, { ...opened, summary: ' Crews and office ' }), { summary: 'Crews and office' })
  assert.deepEqual(groupEdit(opened, { ...opened, name: 'Signs' }), { displayName: 'Signs' })
})

test('protection can be turned on and off, and a summary can be emptied', () => {
  assert.deepEqual(groupEdit(opened, { ...opened, protect: true }), { deleteProtected: true })
  assert.deepEqual(groupEdit({ ...opened, protect: true }, { ...opened, protect: false }), { deleteProtected: false })
  assert.deepEqual(groupEdit(opened, { ...opened, summary: '  ' }), { summary: '' })
})

test('nothing changed is nothing to send', () => {
  assert.equal(groupEdit(opened, { ...opened, name: ' Signs Team ' }), null)
})
