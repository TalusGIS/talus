/// <reference types="node" />
// Data sources, in Admin and in the Catalog: each list is a card with its act in the card's head; a form opened
// by a button opens in the shared dialog; what an approved inside host allows is said in view.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, renew, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: ListCard } = await import('../../components/ListCard.tsx')
const { default: Fold } = await import('../../components/Fold.tsx')
const { default: DatabaseSourcesView } = await import('./DatabaseSourcesView.tsx')
const { default: WebSourcesSection, ApprovedHosts, WebSourcesSwitch } = await import('./WebSourcesSection.tsx')

const CONNECTION = {
  id: 'c1', name: 'Work orders', dialect: 'postgresql', dialectAvailable: true, host: 'db01.example.org', port: 5432, database: 'works',
  username: 'talus_ro', hasPassword: true, passwordUnavailable: false, tlsMode: 'verify-full', hasCaBundle: false, timezone: 'UTC',
  ownerId: 'ana', ownerName: 'Ana', lastTestedAt: null, lastTestOk: null, lastTestError: null,
}
let settings = { available: true, enabled: true, insideHostsAllowed: true }
function serve(): void {
  server((r) => {
    if (r.path === '/sql-connections/dialects') return [{ name: 'postgresql', available: true }]
    if (r.path.startsWith('/sql-connections') && r.path.endsWith('/catalog')) return []
    if (r.path.startsWith('/sql-connections')) return [CONNECTION]
    if (r.path.startsWith('/sql-pulls')) return []
    if (r.path === '/web-sources') return { enabled: true, sources: [] }
    if (r.path === '/admin/web-sources') return []
    if (r.path === '/admin/web-sources/settings') return settings
    if (r.path === '/admin/web-source-hosts') return []
    return 404
  })
}
const button = (d: unknown, said: string): Drawn => findAll(d, (n) => n.type === 'button' && textOf(n).trim() === said)[0]
const cards = (d: Drawn): Drawn[] => parts(d, 'ListCard')

// ---- the card ----------------------------------------------------------------------------------------------

test('a list’s card names the list, keeps one line in view with the rest folded, and holds its act in its head', () => {
  const d = mount(ListCard, { title: 'Pulls', line: 'Tables copied from a connection.', more: 'The long explanation.', action: 'an act', children: 'the list' } as never)()
  assert.equal(d.props['aria-label'], 'Pulls')
  assert.equal(textOf(findAll(d, (n) => n.type === 'h2')[0]), 'Pulls')
  const [fold] = findAll(d, (n) => n.type === Fold)
  assert.equal(fold.props.lead, 'Tables copied from a connection.')
  assert.equal(textOf(fold), 'The long explanation.')
  const head = findAll(d, (n) => n.type === 'header')[0]
  assert.match(textOf(head), /an act$/)
  assert.doesNotMatch(textOf(head), /the list/)
  const plain = mount(ListCard, { title: 'Pulls', line: 'One line.' } as never)()
  assert.equal(findAll(plain, (n) => n.type === Fold).length, 0, 'nothing to fold, no fold')
  assert.equal(findAll(plain, (n) => String(n.props.className) === 'list-card__action').length, 0, 'no act, no place kept for one')
})

// ---- the page ----------------------------------------------------------------------------------------------

test('a publisher’s Data sources: connections with Add in the card’s head, then pulls, then web addresses', async () => {
  renew(['talus-publisher'])
  serve()
  const d = await settle(mount(DatabaseSourcesView, { scope: 'mine', embedded: true }))
  assert.deepEqual(cards(d).map((c) => c.props.title), ['Database connections', 'Pulls'])
  assert.equal(parts(d, 'WebSourcesSection')[0].props.scope, 'mine')
  assert.ok(button(cards(d)[0].props.action, 'Add connection'))
  assert.equal(parts(d, 'AdminHead').length, 0, 'inside the Catalog it has no page head of its own')
  assert.equal(parts(d, 'Dialog').length, 0, 'no form in the page')
  assert.deepEqual(findAll(cards(d)[0], (n) => n.type === 'button').map((b) => textOf(b).trim()), ['New pull', 'Test', 'Edit', 'Remove'])
  assert.ok(findAll(d, (n) => n.type === 'table').every((t) => t.props.className === 'data-table'), 'the shared table')
})

test('Add connection and Edit open the form in the shared dialog, which asks before closing on something typed', async () => {
  renew(['talus-publisher'])
  serve()
  const draw = mount(DatabaseSourcesView, { scope: 'mine', embedded: true })
  act(button(cards(await settle(draw))[0].props.action, 'Add connection'), 'onClick')
  let [dialog] = parts(draw(), 'Dialog')
  assert.equal(dialog.props.title, 'Add connection')
  assert.equal(dialog.props.dirty, 'auto')
  assert.deepEqual(findAll(parts(dialog, 'DialogActions')[0], (n) => n.type === 'button').map((b) => textOf(b).trim()), ['Add connection'])
  act(dialog, 'onClose')
  assert.equal(parts(draw(), 'Dialog').length, 0)
  act(button(cards(draw())[0], 'Edit'), 'onClick')
  ;[dialog] = parts(draw(), 'Dialog')
  assert.equal(textOf(dialog.props.title), 'Edit “Work orders”')
})

// The page's own line for an error is on the page, which is under the dialog and its dimming layer while a
// dialog is open. What a dialog's button was refused is said in that dialog.
/** What a dialog says of a refusal: its own fixed line above its buttons, or, in a short question, a line in it. */
const saidIn = (dialog: Drawn): string[] =>
  [...parts(dialog, 'DialogError'), ...findAll(dialog, (n) => n.props.role === 'alert')].map((n) => textOf(n)).filter((said) => said !== '')
const onThePage = (d: Drawn): string[] => findAll(d, (n) => n.props.className === 'sa__error').map((n) => textOf(n))

test('a connection the server will not save: the reason is said in the dialog, and is gone the next time it opens', async () => {
  renew(['talus-publisher'])
  serve()
  const answer = globalThis.fetch
  globalThis.fetch = (async (address: string | URL, init: RequestInit = {}) =>
    (init.method ?? 'GET') === 'POST' && String(address).endsWith('/sql-connections')
      ? new Response(JSON.stringify({ detail: 'a connection with that name already exists' }), { status: 409 })
      : answer(address, init)) as typeof fetch
  try {
    const draw = mount(DatabaseSourcesView, { scope: 'mine', embedded: true })
    act(button(cards(await settle(draw))[0].props.action, 'Add connection'), 'onClick')
    const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
    assert.deepEqual(saidIn(dialog()), [])
    act(button(dialog(), 'Add connection'), 'onClick')
    await settle(draw)
    assert.deepEqual(saidIn(dialog()), ['a connection with that name already exists'])
    assert.deepEqual(onThePage(draw()), [], 'not on the page behind the dialog, where it is left after Cancel')
    act(dialog(), 'onClose')
    act(button(cards(draw())[0].props.action, 'Add connection'), 'onClick')
    assert.deepEqual(saidIn(dialog()), [], 'a new form starts with nothing said')
    // The page's own check of the port is said in the same place.
    const port = findAll(dialog(), (n) => n.type === 'input' && n.props.inputMode === 'numeric')[0]
    act(port, 'onChange', { target: { value: '70000' } })
    act(button(dialog(), 'Add connection'), 'onClick')
    assert.deepEqual(saidIn(dialog()), ['Port must be a whole number between 1 and 65535.'])
  } finally {
    globalThis.fetch = answer
  }
})

test('a connection the server will not remove: the question stays, and says why', async () => {
  renew(['talus-publisher'])
  serve()
  const answer = globalThis.fetch
  globalThis.fetch = (async (address: string | URL, init: RequestInit = {}) =>
    init.method === 'DELETE' ? new Response(JSON.stringify({ detail: 'a pull from this connection is running' }), { status: 409 }) : answer(address, init)) as typeof fetch
  try {
    const draw = mount(DatabaseSourcesView, { scope: 'mine', embedded: true })
    act(button(cards(await settle(draw))[0], 'Remove'), 'onClick')
    const question = (): Drawn => parts(draw(), 'ConfirmDialog')[0]
    assert.equal(question().props.title, 'Remove this connection?')
    assert.deepEqual(saidIn(question()), [])
    act(question(), 'onConfirm')
    await settle(draw)
    assert.deepEqual(saidIn(question()), ['a pull from this connection is running'])
    assert.deepEqual(onThePage(draw()), [])
    act(question(), 'onCancel')
    act(button(cards(draw())[0], 'Remove'), 'onClick')
    assert.deepEqual(saidIn(question()), [], 'asked again, it starts with nothing said')
  } finally {
    globalThis.fetch = answer
  }
})

// A stored password is cleared with a button, and a press is no field's change.
test('a stored password cleared with its button counts as something entered', async () => {
  renew(['talus-publisher'])
  serve()
  const draw = mount(DatabaseSourcesView, { scope: 'mine', embedded: true })
  act(button(cards(await settle(draw))[0], 'Edit'), 'onClick')
  const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
  assert.equal(dialog().props.dirty, 'auto')
  act(button(dialog(), 'Clear'), 'onClick')
  assert.equal(dialog().props.dirty, true)
})

test('New pull opens its steps in the shared dialog, with the steps named above them', async () => {
  renew(['talus-publisher'])
  serve()
  const draw = mount(DatabaseSourcesView, { scope: 'mine', embedded: true })
  act(button(cards(await settle(draw))[0], 'New pull'), 'onClick')
  const [dialog] = parts(await settle(draw), 'Dialog')
  assert.equal(textOf(dialog.props.title), 'New pull from “Work orders”')
  assert.equal(dialog.props.size, 'lg')
  const trail = dialog.props.subhead as Drawn
  assert.deepEqual(trail.props.steps, ['Table or view', 'Columns and schedule'])
  assert.equal(trail.props.current, 0)
  assert.equal(dialog.props.dirty, false, 'nothing chosen yet, nothing to lose')
})

test('an administrator’s Data sources has the page head and no Add: connections are each publisher’s own', async () => {
  renew(['talus-admin', 'talus-publisher'])
  serve()
  const d = await settle(mount(DatabaseSourcesView, { scope: 'admin' }))
  assert.equal(parts(d, 'AdminHead')[0].props.page, 'database-sources')
  assert.equal(cards(d)[0].props.action, false)
  assert.deepEqual(findAll(cards(d)[0], (n) => n.type === 'button').map((b) => textOf(b).trim()), ['Remove'])
  assert.equal(parts(d, 'WebSourcesSection')[0].props.scope, 'admin')
})

// ---- web addresses ---------------------------------------------------------------------------------------

test('web addresses: the administrator has the switch as the card’s first row and the approved hosts under it; a publisher has neither', async () => {
  serve()
  const admin = await settle(mount(WebSourcesSection, { scope: 'admin' }))
  assert.equal(cards(admin)[0].props.title, 'Web addresses')
  assert.equal(parts(cards(admin)[0], 'WebSourcesSwitch').length, 1)
  assert.equal(parts(admin, 'ApprovedHosts').length, 1)
  const mine = await settle(mount(WebSourcesSection, { scope: 'mine' }))
  assert.equal(parts(mine, 'WebSourcesSwitch').length + parts(mine, 'ApprovedHosts').length, 0)
})

test('the switch says how it stands; switching off asks first and switching on does not', async () => {
  settings = { available: true, enabled: true, insideHostsAllowed: true }
  serve()
  const draw = mount(WebSourcesSwitch, { token: 't' })
  const row = () => parts(draw(), 'SettingRow')[0]
  await settle(draw)
  assert.equal(row().props.checked, true)
  ;(row().props.onChange as (on: boolean) => void)(false)
  assert.equal(parts(draw(), 'ConfirmDialog')[0].props.title, 'Switch web addresses off?')
  settings = { available: false, enabled: false, insideHostsAllowed: true }
  const off = await settle(mount(WebSourcesSwitch, { token: 't' }))
  assert.equal(parts(off, 'SettingRow').length, 0, 'not offered on this deployment: no switch to press')
  assert.match(textOf(off), /Nothing here can be switched on until that is changed/)
})

test('what approving a host allows is in view on the page and again in the dialog that approves one', async () => {
  settings = { available: true, enabled: true, insideHostsAllowed: true }
  serve()
  const draw = mount(ApprovedHosts, { token: 't' })
  const d = await settle(draw)
  const card = cards(d)[0]
  const warns = (root: unknown): Drawn[] => parts(root, 'Callout').filter((c) => c.props.tone === 'warning')
  assert.match(textOf(warns(card.props.children)[0]), /Approve only a server whose data any publisher may copy/)
  assert.doesNotMatch(textOf(card.props.more), /Approve only/, 'not in the folded part')
  act(button(card.props.action, 'Approve a host'), 'onClick')
  const [dialog] = parts(draw(), 'Dialog')
  assert.equal(dialog.props.title, 'Approve a host')
  assert.equal(warns(dialog).length, 1)
  const approve = button(parts(dialog, 'DialogActions')[0], 'Approve')
  assert.equal(approve.props.disabled, true, 'nothing to approve until a host is named')
  settings = { available: true, enabled: true, insideHostsAllowed: false }
  const none = await settle(mount(ApprovedHosts, { token: 't' }))
  assert.equal(cards(none)[0].props.action, false, 'this deployment never reads inside addresses: nothing to approve')
})

// ---- older: answers that arrive late, and a message taken away by a read nobody asked for ------------------

test('the pull wizard shows the catalog of the connection it was opened on, not one that answered late', async () => {
  renew(['talus-publisher'])
  const second = { ...CONNECTION, id: 'c2', name: 'Assets', database: 'assets' }
  const held: Record<string, (tables: unknown) => void> = {}
  server((r) => {
    if (r.path === '/sql-connections/dialects') return [{ name: 'postgresql', available: true }]
    if (r.path.endsWith('/catalog')) return new Promise((ok) => { held[r.path.split('/')[2]] = ok })
    if (r.path.startsWith('/sql-connections')) return [CONNECTION, second]
    if (r.path.startsWith('/sql-pulls')) return []
    if (r.path === '/web-sources') return { enabled: true, sources: [] }
    return 404
  })
  const table = (name: string) => [{ schema: 'public', name, kind: 'table', keyColumns: ['id'] }]
  const draw = mount(DatabaseSourcesView, { scope: 'mine', embedded: true })
  const newPull = (d: Drawn, n: number): Drawn => findAll(cards(d)[0], (x) => x.type === 'button' && textOf(x).trim() === 'New pull')[n]
  act(newPull(await settle(draw), 0), 'onClick') // the first connection, whose server is slow
  await settle(draw)
  act(parts(draw(), 'Dialog')[0], 'onClose')
  act(newPull(draw(), 1), 'onClick') // the second
  await settle(draw)
  held.c2(table('assets_table'))
  await settle(draw)
  held.c1(table('work_orders_table')) // the first one's answer, arriving after its wizard was closed
  const dialog = parts(await settle(draw), 'Dialog')[0]
  assert.equal(textOf(dialog.props.title), 'New pull from “Assets”')
  assert.match(textOf(dialog), /public\.assets_table/)
  assert.doesNotMatch(textOf(dialog), /work_orders_table/)
})

test('the list’s own re-read while a refresh runs does not take away what the page just said went wrong', async () => {
  renew(['talus-publisher'])
  const run = { id: 'r1', status: 'running', startedAt: '2026-01-01T00:00:00Z', finishedAt: null, rowsRead: 0, rowsWritten: 0, error: null }
  const pull = { id: 'p1', ownerId: 'ana', connectionId: 'c1', connectionName: 'Work orders', targetLayerId: 'tal_00000001', targetName: 'Orders', schema: 'public', table: 'orders', columns: [], keyColumn: 'id', geometry: null, targetGeomType: 'none', schedule: { kind: 'manual' }, nextRunAt: null, staleSince: null, lastSuccessAt: null, lastError: null, createdAt: null, lastRun: run }
  server((r) => {
    if (r.path === '/sql-connections/dialects') return [{ name: 'postgresql', available: true }]
    if (r.method === 'POST' && r.path.endsWith('/cancel')) return 409
    if (r.path.startsWith('/sql-connections')) return [CONNECTION]
    if (r.path.startsWith('/sql-pulls')) return [pull]
    if (r.path === '/web-sources') return { enabled: true, sources: [] }
    return 404
  })
  // The page reads its lists again two seconds after a draw in which a refresh is running: the wait is the test's.
  const poll: { again?: () => void } = {}
  Object.assign(globalThis, { window: { setTimeout: (f: () => void) => { poll.again = f; return 1 }, clearTimeout: () => {} } })
  try {
    const draw = mount(DatabaseSourcesView, { scope: 'mine', embedded: true })
    const stop = findAll(await settle(draw), (n) => n.type === 'button' && /^(Cancel|Stop)/.test(textOf(n).trim()))[0]
    assert.ok(stop, 'a running refresh can be stopped')
    act(stop, 'onClick')
    const said = (d: Drawn): string => findAll(d, (n) => n.props.role === 'alert').map(textOf).join(' ')
    assert.notEqual(said(await settle(draw)), '', 'the refusal is said on the page')
    const before = said(draw())
    assert.ok(poll.again, 'the page asked to read its lists again')
    poll.again()
    assert.equal(said(await settle(draw)), before, 'and it is still said after that read')
  } finally {
    delete (globalThis as { window?: unknown }).window
  }
})
