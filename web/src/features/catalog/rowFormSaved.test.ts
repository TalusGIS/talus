/// <reference types="node" />
// The row form asks before closing on something typed. Once the row is saved nothing typed is unsaved, also when
// the form stays open to say that an attachment could not be uploaded: closing then must not ask to "discard"
// what was saved.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { asked, mount, parts, server, settle, standIn, type Drawn } from '../../testing/screen.ts'

standIn('react-dom', 'export const createPortal = (what) => what')
Object.assign(globalThis, { document: { body: {}, activeElement: null } })
const { default: RowFormDialog } = await import('./RowFormDialog.tsx')

test('a row saved whose attachment could not be uploaded: the form stays to say so, and closing asks nothing', async () => {
  server((r) => (r.method === 'POST' && r.path.endsWith('/attachments') ? 413 : r.method === 'POST' ? { id: 'f1' } : {}))
  const done: string[] = []
  const draw = mount(RowFormDialog as never, {
    layer: { id: 'tal_1', displayName: 'Hydrants', geomType: 'none', attachmentsEnabled: true }, editing: null, accessToken: 't',
    onClose: () => void done.push('closed'), onSaved: () => void done.push('saved'),
  } as never) as () => Drawn
  const form = (): Drawn => parts(draw(), 'SlotForm')[0]
  const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
  assert.equal(dialog().props.dirty, false)
  ;(form().props.onDirty as () => void)()
  assert.equal(dialog().props.dirty, true, 'something was typed')
  asked.length = 0
  ;(form().props.onSubmit as (a: unknown, files: File[]) => void)({ notes: null, props: { material: 'PVC' } }, [new File(['x'], 'photo.heic')])
  await settle(draw)
  assert.deepEqual(done, ['saved'], 'the row is saved and the form is still open')
  assert.match(String(form().props.error), /^Saved\. Couldn't upload: photo\.heic/)
  assert.equal(dialog().props.dirty, false, 'nothing typed is unsaved now')
})
