/// <reference types="node" />
// A section of Manage that saves tells the frame which form was saved. The answer can come late, when the person
// is already typing in another section: a save that named no form, or another's, would clear what is typed there
// from the count, and closing would lose it unasked.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, server, settle, standIn, textOf, type Drawn } from '../../testing/screen.ts'

standIn('react-dom', 'export const createPortal = (what) => what')
standIn('react-colorful', 'export const HexColorInput = () => null; export const HexColorPicker = () => null')
// The frame is stood in for: it notes the names it is given.
standIn('./ManageFrame', `
  export const settled = globalThis.settled = []
  export const useUnsaved = () => ({ touch() {}, settle: (form) => settled.push(form), go: null })
  export const FormWatch = ({ children }) => children
  export const Saved = () => null`)
const settled = (globalThis as unknown as { settled: unknown[] })
const { default: MetadataSection } = await import('./MetadataSection.tsx')
const { default: CreateViewSection } = await import('./CreateViewSection.tsx')

const press = (d: Drawn, said: string): void => act(findAll(d, (n) => n.type === 'button' && textOf(n) === said)[0], 'onClick', { detail: 1 })
const watched = (d: Drawn): unknown => parts(d, 'FormWatch')[0].props.name

test('Metadata settles its own form and no other; opened again, the form is another', async () => {
  const META = { doc: { title: 'Hydrants', keywords: [] }, complete: false, missing: [] }
  server((r) => (r.path.endsWith('/metadata') ? META : {}))
  const open = () => mount(MetadataSection as never, { itemType: 'layer', itemId: 'tal_a', accessToken: 't' } as never) as () => Drawn
  const draw = open()
  await settle(draw)
  const name = watched(draw())
  assert.equal(typeof name, 'string')
  settled.settled.length = 0
  press(draw(), 'Save metadata')
  await settle(draw)
  assert.deepEqual(settled.settled, [name])
  const again = open()
  assert.notEqual(watched(await settle(again)), name, 'a late answer to the first does not settle what is typed in the second')
})

test('Create view settles its own form and no other', async () => {
  server((r) => (r.method === 'POST' && r.path === '/layer-views' ? { layer_id: 'vw_1', display_name: 'Hydrants (view)' } : r.path.endsWith('/columns') ? { columns: [{ name: 'status', type: 'text', auto: false }] } : []))
  const draw = mount(CreateViewSection as never, { source: { id: 'tal_a', displayName: 'Hydrants' }, accessToken: 't', onCreated: () => {} } as never) as () => Drawn
  await settle(draw)
  const name = watched(draw())
  assert.equal(typeof name, 'string')
  settled.settled.length = 0
  press(draw(), 'Create view')
  await settle(draw)
  assert.deepEqual(settled.settled, [name])
})
