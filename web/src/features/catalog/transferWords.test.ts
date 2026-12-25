/// <reference types="node" />
// What the transfer question promises. For most kinds an administrator can open the item's Manage afterwards and
// transfer it back, and the question says so. A dashboard and a story are shared and transferred from their
// owner's row only, so for them the question must not promise a way back that no screen offers.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, renew, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: TransferOwnershipSection } = await import('./TransferOwnershipSection.tsx')

async function asked(roles: string[], over: Record<string, unknown>): Promise<{ hint: string; consequence: string }> {
  renew(roles)
  server(() => ({ users: [{ id: 'bo', display_name: 'Bo' }] }))
  const draw = mount(TransferOwnershipSection as never, { itemType: 'dashboard', itemId: 'd1', itemNoun: 'dashboard', currentOwnerId: 'ana', accessToken: 't', onTransferred: () => {}, ...over } as never) as () => Drawn
  await settle(draw)
  const hint = textOf(findAll(draw(), (n) => n.props.className === 'share-dialog__hint')[0])
  act(findAll(draw(), (n) => n.type === 'input')[0], 'onChange', { target: { value: 'bo' } })
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Bo')[0], 'onClick')
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Transfer')[0], 'onClick')
  return { hint, consequence: String(parts(draw(), 'ConfirmDialog')[0].props.consequence) }
}

test('where an administrator can transfer it back, the question says so', async () => {
  const admin = await asked(['talus-admin'], { itemNoun: 'map', itemType: 'web_map' })
  assert.match(admin.hint, /You still manage it as an administrator\./)
  assert.equal(admin.consequence, 'Bo becomes the owner. As an administrator you still manage it, and can transfer it back.')
  const owner = await asked(['talus-publisher'], { itemNoun: 'map', itemType: 'web_map' })
  assert.match(owner.hint, /An administrator can always transfer it back\./)
  assert.equal(owner.consequence, 'Bo becomes the owner and you’ll no longer manage this map. An administrator still can, and can transfer it back.')
})

test('where only the new owner can share it or transfer it again, the question promises no way back', async () => {
  const admin = await asked(['talus-admin'], { newOwnerOnly: true })
  assert.doesNotMatch(admin.hint + admin.consequence, /transfer it back|still manage/)
  assert.equal(admin.consequence, 'Bo becomes the owner. Sharing it and transferring it again are then Bo’s to do.')
  const owner = await asked(['talus-publisher'], { newOwnerOnly: true })
  assert.doesNotMatch(owner.hint + owner.consequence, /transfer it back|An administrator/)
  assert.equal(owner.consequence, 'Bo becomes the owner and you’ll no longer manage this dashboard.')
  const more = await asked(['talus-admin'], { newOwnerOnly: true, alsoSay: (name: string) => `To change it, ${name} must be able to see the maps it uses.` })
  assert.match(more.consequence, /are then Bo’s to do\. To change it, Bo must be able to see the maps it uses\.$/)
  renew(['talus-admin', 'talus-publisher', 'talus-data-editor'])
})
