/// <reference types="node" />
// Manage draws every section in one part that scrolls, and that part stays on the page from one section to the
// next. A section opened after a long scroll down another must open at its top, not part-way down.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { findAll, mount, standIn, type Drawn } from '../../testing/screen.ts'

standIn('react-dom', 'export const createPortal = (what) => what')
Object.assign(globalThis, { document: { body: {}, activeElement: null } })
const { default: ManageFrame } = await import('./ManageFrame.tsx')

test('opening another section puts the part that scrolls back at its top', () => {
  const props = {
    title: 'Manage', active: 'fields', onChange: () => {}, onClose: () => {},
    sections: [{ id: 'fields', label: 'Fields' }, { id: 'settings', label: 'Settings' }],
  }
  const draw = mount(ManageFrame as never, props as never) as () => Drawn
  const panel = (d: Drawn) => (findAll(d, (n) => n.props.className === 'manage__panel')[0].props.ref as { current: { scrollTop: number } }).current
  draw()
  panel(draw()).scrollTop = 1200 // the person scrolled far down Fields
  draw()
  assert.equal(panel(draw()).scrollTop, 1200, 'drawing the same section again moves nothing')
  props.active = 'settings'
  draw()
  assert.equal(panel(draw()).scrollTop, 0)
})
