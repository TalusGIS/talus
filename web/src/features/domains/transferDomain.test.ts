/// <reference types="node" />
// A domain is handed to another member from its own card: by an administrator, and by its owner where the
// organization allows it. If the new owner has one of the same name the server renames it, and that is said
// before the page is read again, because reading it again can take the card's actions away.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, asked, findAll, mount, parts, renew, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: DomainsView } = await import('./DomainsView.tsx')

const domain = (id: string, canEdit: boolean) =>
  ({ id, name: `List ${id}`, description: null, ownerId: 'me', ownerName: 'Ana', valueCount: 0, boundFieldCount: 0, canEdit })
const button = (d: unknown, said: string) => findAll(d, (n) => n.type === 'button' && textOf(n) === said)[0]
const read = (d: unknown) => textOf(d).replace(/\s+/g, ' ')

function serve(allowed: boolean, answer: unknown = { renamedTo: null, blockedReport: null }): void {
  server((r) => {
    if (r.path === '/custom-domains') return { domains: [domain('a', true), domain('b', false)] }
    if (r.path === '/org-settings') return { nonadminCanTransferOwnership: allowed }
    if (r.path === '/me/transfer-targets') return { users: [{ id: 'me', display_name: 'Ana' }, { id: 's', display_name: 'Sam' }] }
    if (r.path.endsWith('/transfer')) return answer
    return { values: [], usage: [], bindings: [] }
  })
}
const may = (d: Drawn) => parts(d, 'DomainCard').map((c) => c.props.mayTransfer)

test('an owner is offered it where the organization allows it; an administrator always, with nothing asked', async () => {
  renew(['talus-publisher'])
  serve(true)
  assert.deepEqual(may(await settle(mount(DomainsView, {}))), [true, false], 'not on somebody else’s')
  serve(false)
  assert.deepEqual(may(await settle(mount(DomainsView, {}))), [false, false])
  renew(['talus-admin'])
  asked.length = 0
  assert.equal(may(await settle(mount(DomainsView, {})))[0], true)
  assert.equal(asked.some((r) => r.path === '/org-settings'), false)
})

/** The card of the first domain, opened, with its transfer dialog asked for. */
async function cardWithDialog(onChanged: () => void) {
  renew(['talus-admin'])
  const card = parts(await settle(mount(DomainsView, {})), 'DomainCard')[0]
  const draw = mount(card.type as never, { ...card.props, onChanged } as never) as () => Drawn
  act(findAll(draw(), (n) => n.type === 'button')[0], 'onClick')
  act(button(await settle(draw), 'Transfer ownership…'), 'onClick')
  return { draw, open: parts(draw(), 'TransferDomainDialog')[0] }
}

// Only the card is drawn here, so what is drawn again is the card as it stands.
test('the card takes its dialog away when the dialog says to close, and hands on what the dialog says changed', async () => {
  serve(true)
  let again = 0
  const { draw, open } = await cardWithDialog(() => { again++ })
  assert.equal(parts(draw(), 'TransferDomainDialog').length, 1, 'drawn again, it is still there')
  ;(open.props.onChanged as () => void)()
  assert.equal(again, 1, 'the page hears it')
  assert.equal(parts(draw(), 'TransferDomainDialog').length, 1, 'a change alone does not close it')
  ;(open.props.onClose as () => void)()
  assert.equal(parts(draw(), 'TransferDomainDialog').length, 0)
})

/**
 * The transfer dialog of the first domain's card, by itself, after the server answered `answer`: what it
 * says, and what it told the card. One part is drawn at a time here, and drawing a second starts the
 * first from nothing, so the card is not drawn again to see whether its dialog went (it would be drawn
 * closed whatever happened). What is counted is the dialog telling the card to close it and to read the
 * page again; that the card then does so is the test above.
 */
async function transferring(answer: unknown) {
  serve(true, answer)
  const { open } = await cardWithDialog(() => {})
  let again = 0
  let closed = 0
  const dialog = mount(open.type as never, { ...open.props, onChanged: () => { again++ }, onClose: () => { closed++ } } as never) as () => Drawn
  const section = parts(dialog(), 'TransferOwnershipSection')[0]
  assert.deepEqual([section.props.itemType, section.props.itemId, section.props.currentOwnerId], ['picklist', 'a', 'me'])
  act(section, 'onTransferred', answer)
  return { dialog, closed: () => closed, again: () => again }
}

test('handed over with nothing to add, the dialog closes and the page is read again', async () => {
  const t = await transferring({ renamedTo: null, blockedReport: null })
  assert.equal(t.again(), 1)
  assert.equal(t.closed(), 1, 'the dialog told the card to close it')
})

test('a new name is said first, and the page is read again when that has been read', async () => {
  const t = await transferring({ renamedTo: 'List a (2)', blockedReport: null })
  assert.match(read(t.dialog()), /The new owner already has a domain called “List a”, so this one is now “List a \(2\)”\./)
  assert.equal(t.again(), 0)
  assert.equal(t.closed(), 0, 'it stays until the new name has been read')
  act(button(t.dialog(), 'Done'), 'onClick')
  assert.equal(t.again(), 1)
  assert.equal(t.closed(), 1)
})
