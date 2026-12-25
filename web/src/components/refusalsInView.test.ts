/// <reference types="node" />
// A dialog's buttons stand in its footer and its content scrolls. A refusal written in the content can be out of
// view, and then the button goes back to "Create" and nothing says why. DialogError draws it above the footer.
// (Read from the source: which dialogs use it. That it is in view was shown in a browser.)
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

import { findAll, mount, parts, server, settle, standIn, textOf, type Drawn } from '../testing/screen.ts'

standIn('react-dom', 'export const createPortal = (what) => what')
const { default: SlotForm } = await import('../features/map/SlotForm.tsx')

const src = fileURLToPath(new URL('../', import.meta.url))
const read = (file: string): string => readFileSync(src + file, 'utf8')

test('the forms that can be longer than the window say a refusal above the footer', () => {
  const uses: Record<string, number> = {
    'features/admin/UsersView.tsx': 2, // New user, Edit user
    'features/admin/ServiceAccountsView.tsx': 1,
    'features/admin/DatabaseSourcesView.tsx': 2, // the connection, the pull
    'features/admin/WebSourcesSection.tsx': 1,
    'features/admin/GeocodersView.tsx': 1,
    'features/admin/BackupsView.tsx': 2,
    'features/profile/AccessTokens.tsx': 1,
    'features/catalog/UploadRasterDialog.tsx': 1,
    'features/catalog/UploadFieldProjectDialog.tsx': 1,
    'features/catalog/MetadataSection.tsx': 1,
    'features/catalog/CreateViewSection.tsx': 1,
    'features/catalog/SharingPanel.tsx': 1,
    'features/catalog/ManageExternalRefDialog.tsx': 1,
    'features/catalog/ManageFieldProjectDialog.tsx': 1,
    'features/catalog/ManageMapDialog.tsx': 1, // Review sharing
  }
  for (const [file, n] of Object.entries(uses)) assert.equal(read(file).match(/<DialogError>/g)?.length ?? 0, n, file)
})

test('a row form in a dialog says a refusal above the footer; the same form on the map says it above its own buttons', async () => {
  server(() => ({ fields: [] }))
  const form = async (inDialog: boolean): Promise<Drawn> => {
    const draw = mount(SlotForm as never, { mode: 'edit', initial: { props: {} }, busy: false, error: 'Someone else changed this row', fields: [], onSubmit: () => {}, onCancel: () => {}, inDialog } as never) as () => Drawn
    return settle(draw)
  }
  const said = (d: Drawn): string[] => parts(d, 'DialogError').map(textOf).filter(Boolean)
  const inPlace = (d: Drawn): string[] => findAll(d, (n) => n.props.className === 'sign-form__error').map(textOf)
  const dialog = await form(true)
  assert.deepEqual(said(dialog), ['Someone else changed this row'])
  assert.deepEqual(inPlace(dialog), [])
  const map = await form(false)
  assert.deepEqual(said(map), [], 'outside a dialog there is no such place')
  assert.deepEqual(inPlace(map), ['Someone else changed this row'])
})
