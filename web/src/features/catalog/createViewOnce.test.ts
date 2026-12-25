/// <reference types="node" />
// Once a view is made, "Create view" gives way to "Create another view", and comes back when that is pressed.
// The two stand at opposite ends of the footer, but a footer can be too short to keep them apart (a narrow
// window), and then the second press of a double-click on "Create another view" lands on "Create view" as it
// comes back, and makes a near-copy of the view. So "Create view" takes no second click of a double-click,
// wherever it stands. A press from the keyboard is never one, and always counts.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, asked, findAll, mount, server, settle, standIn, textOf, type Drawn } from '../../testing/screen.ts'

standIn('react-dom', 'export const createPortal = (what) => what')
standIn('react-colorful', 'export const HexColorInput = () => null; export const HexColorPicker = () => null')
// The section is drawn by itself, outside Manage's frame: what it asks of the frame is stood in for.
standIn('./ManageFrame', 'export const useUnsaved = () => ({ touch() {}, settle() {}, go: null }); export const FormWatch = ({ children }) => children')
const { default: CreateViewSection } = await import('./CreateViewSection.tsx')

const button = (d: Drawn, said: string): Drawn => findAll(d, (n) => n.type === 'button' && textOf(n) === said)[0]
const made = (): number => asked.filter((r) => r.method === 'POST' && r.path === '/layer-views').length

test('the second click of a double-click that began on "Create another view" does not make a second view', async () => {
  asked.length = 0
  server((r) => {
    if (r.method === 'POST' && r.path === '/layer-views') return { layer_id: 'vw_1', display_name: 'Hydrants (view)' }
    if (r.path.endsWith('/columns')) return { columns: [{ name: 'status', type: 'text', auto: false }] }
    return []
  })
  const draw = mount(CreateViewSection as never, { source: { id: 'tal_a', displayName: 'Hydrants' }, accessToken: 't', onCreated: () => {} } as never) as () => Drawn
  await settle(draw)
  act(button(draw(), 'Create view'), 'onClick', { detail: 1 })
  await settle(draw)
  assert.equal(made(), 1, 'a single press makes the view')
  // A double-click on "Create another view": its first click brings "Create view" back, and where the two
  // share any of the footer the second click is "Create view"'s.
  act(button(draw(), 'Create another view'), 'onClick', { detail: 1 })
  act(button(draw(), 'Create view'), 'onClick', { detail: 2 })
  await settle(draw)
  assert.equal(made(), 1, 'the second click made nothing')
  act(button(draw(), 'Create view'), 'onClick', { detail: 0 })
  await settle(draw)
  assert.equal(made(), 2, 'a press from the keyboard (no click count) still counts')
})
