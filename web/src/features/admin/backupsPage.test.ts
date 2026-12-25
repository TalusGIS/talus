/// <reference types="node" />
// Admin ▸ Backups & recovery: what is in effect is said first, the two warnings stay in view, the forms open in
// the shared dialog, and the history shows the newest few with the job's own line behind each row.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

Object.assign(globalThis, { window: { clearInterval: () => {}, setInterval: () => 1, setTimeout: () => 1, clearTimeout: () => {} } })

const { default: BackupsView } = await import('./BackupsView.tsx')

const row = (id: number, over: Record<string, unknown> = {}) => ({
  id, createdAt: `2026-01-${String(id).padStart(2, '0')}T08:00:00Z`, kind: 'scheduled', status: 'ok', dbObjectKey: `db/${id}.dump`, dbSizeBytes: 5_000_000,
  dbSha256: null, keycloakSizeBytes: 1000, openfgaSizeBytes: 1000, envInBackup: false, mediaObjectsCopied: 2, mediaBytesCopied: 4096,
  target: 'file:///storage/backups', pgVersion: '16', detail: `backup ${id}: the job's own line`, encrypted: false, ...over,
})
const config = (over: Record<string, unknown> = {}) => ({
  enabled: true, intervalSeconds: 86400, retentionDays: 30, retentionMinKeep: 7, ageRecipients: [], target: 'file:///storage/backups',
  offHost: false, destination: { source: 'env', target: 'file:///storage/backups', bucket: 'backups', endpoint: null, accessKey: null, secretKeySet: false },
  objectBuckets: ['media'], encryptionEnabled: false, encryptionRecipients: 0, includesKeycloak: true, includesOpenfga: true,
  includeEnv: false, includeEnvEffective: false, includeEnvFileReadable: true,
  overridden: { intervalSeconds: false, retentionDays: false, retentionMinKeep: false, scheduledEnabled: false, ageRecipients: false, includeEnv: false },
  envDefaults: { intervalSeconds: 86400, retentionDays: 30, retentionMinKeep: 7, scheduledEnabled: true, ageRecipients: [], includeEnv: false, destinationTarget: 'file:///storage/backups' },
  ...over,
})
// newest first, as the server sends them: 14 backups, numbered 14 down to 1
const many = (over: Record<number, Record<string, unknown>> = {}) => Array.from({ length: 14 }, (_, i) => row(14 - i, over[14 - i]))
const serve = (cfg: Record<string, unknown> = {}, backups = many()): void =>
  server((r) => (r.path === '/admin/backups' ? { config: config(cfg), backups } : 404))

const tiles = (d: Drawn): Record<string, string> =>
  Object.fromEntries(
    findAll(d, (n) => n.props.className === 'stat-tile').map((t) => [
      textOf(findAll(t, (n) => n.props.className === 'stat-tile__label')[0]),
      textOf(findAll(t, (n) => String(n.props.className).startsWith('stat-tile__value') || String(n.props.className).startsWith('backups__tile-note'))),
    ]),
  )
const history = (d: Drawn): Drawn => parts(d, 'ListCard').find((c) => c.props.title === 'Backups')!
const lines = (d: Drawn): Drawn[] => findAll(history(d), (n) => n.type === 'tr' && n.props.className !== 'backups__detail').slice(1)
const warnings = (d: unknown): string[] => parts(d, 'Callout').filter((c) => c.props.tone === 'warning').map((c) => String(c.props.title))
const button = (d: unknown, said: string): Drawn => findAll(d, (n) => n.type === 'button' && textOf(n).trim() === said)[0]

test('what is in effect is said in tiles: the last good backup, the schedule, how long they are kept, encryption', async () => {
  serve({}, many({ 14: { status: 'error', dbObjectKey: null } }))
  const d = await settle(mount(BackupsView, {}))
  const t = tiles(d)
  assert.deepEqual(Object.keys(t), ['Last good backup', 'Schedule', 'Kept for', 'Encryption'])
  assert.match(t['Last good backup'], /The newest run failed$/, 'the newest failed, and the tile says so beside the last that worked')
  assert.match(t['Kept for'], /^30 daysnever fewer than 7$/)
  assert.equal(t['Encryption'], 'Off')
  serve({ enabled: false, encryptionEnabled: true, encryptionRecipients: 2 })
  const paused = tiles(await settle(mount(BackupsView, {})))
  assert.match(paused['Schedule'], /^PausedScheduled backups are off$/)
  assert.equal(paused['Encryption'], 'On2 recipients')
})

test('the two warnings are in view, not folded: backups on the same host, and no .env file in them', async () => {
  serve()
  const d = await settle(mount(BackupsView, {}))
  assert.deepEqual(warnings(d), ['Backups are stored on the same host as your live data', 'These backups do not include your .env file'])
  for (const fold of parts(d, 'Fold')) assert.doesNotMatch(textOf(fold), /same host|do not include/)
  serve({ offHost: true, includeEnv: true, includeEnvEffective: true, encryptionEnabled: true, encryptionRecipients: 1 })
  assert.deepEqual(warnings(await settle(mount(BackupsView, {}))), [], 'neither is said where it is not so')
})

test('the history shows the newest ten, and all of them when asked', async () => {
  serve()
  const draw = mount(BackupsView, {})
  const d = await settle(draw)
  assert.deepEqual(lines(d).map((r) => textOf(findAll(r, (n) => n.type === 'td')[1])), ['14', '13', '12', '11', '10', '9', '8', '7', '6', '5'])
  act(button(history(d), 'Show all 14 backups'), 'onClick')
  assert.equal(lines(draw()).length, 14)
  assert.ok(button(history(draw()), 'Show the newest 10'))
  serve({}, many().slice(0, 3))
  const few = await settle(mount(BackupsView, {}))
  assert.equal(findAll(history(few), (n) => n.type === 'button' && /^Show/.test(textOf(n))).length, 0, 'nothing more to show, no button')
})

test('the job’s own line is behind the row: out of sight until the row is opened, and only for that row', async () => {
  serve()
  const draw = mount(BackupsView, {})
  const d = await settle(draw)
  assert.doesNotMatch(textOf(history(d)), /the job's own line/)
  const more = findAll(lines(d)[1], (n) => n.type === 'button' && n.props['aria-label'] === 'More about backup 13')[0]
  assert.equal(more.props['aria-expanded'], false)
  act(more, 'onClick')
  const detail = findAll(history(draw()), (n) => n.type === 'tr' && n.props.className === 'backups__detail')
  assert.equal(detail.length, 1)
  assert.equal(detail[0].props.id, more.props['aria-controls'])
  assert.match(textOf(detail[0]), /backup 13: the job's own line/)
  assert.match(textOf(detail[0]), /file:\/\/\/storage\/backups/)
})

test('a backup that failed offers no download; one that worked does', async () => {
  serve({}, many({ 14: { status: 'error', dbObjectKey: null } }))
  const d = await settle(mount(BackupsView, {}))
  assert.equal(findAll(lines(d)[0], (n) => n.type === 'button' && textOf(n) === 'Download').length, 0)
  assert.equal(findAll(lines(d)[1], (n) => n.type === 'button' && textOf(n) === 'Download').length, 1)
})

test('Edit settings and Change destination open in the shared dialog; nothing of either form is in the page', async () => {
  serve()
  const draw = mount(BackupsView, {})
  const d = await settle(draw)
  assert.equal(parts(d, 'Dialog').length, 0)
  act(button(d, 'Edit settings'), 'onClick')
  let [dialog] = parts(draw(), 'Dialog')
  assert.equal(dialog.props.title, 'Backup settings')
  assert.equal(dialog.props.dirty, 'auto')
  const [lead, main] = parts(dialog, 'DialogActions')
  assert.equal(lead.props.lead, true)
  assert.equal(textOf(lead).trim(), 'Use deployment defaults')
  assert.equal(textOf(main).trim(), 'Save settings')
  act(dialog, 'onClose')
  act(button(draw(), 'Change destination'), 'onClick')
  ;[dialog] = parts(draw(), 'Dialog')
  assert.equal(dialog.props.title, 'Backup destination')
  const acts = findAll(parts(dialog, 'DialogActions')[0], (n) => n.type === 'button')
  assert.deepEqual(acts.map((b) => textOf(b).trim()), ['Test connection', 'Save destination'])
  assert.ok(acts.every((b) => b.props.disabled === true), 'nothing to test or save until an address and a key are given')
})

// Both forms were forms on the page, under the page's line for an error. In a dialog that line is behind the
// dialog, Enter no longer saved, and the browser no longer checked the address typed for the destination.
/** What a dialog says of a refusal: its own fixed line above its buttons, or, in a short question, a line in it. */
const saidIn = (dialog: Drawn): string[] =>
  [...parts(dialog, 'DialogError'), ...findAll(dialog, (n) => n.props.role === 'alert')].map((n) => textOf(n)).filter((said) => said !== '')
const onThePage = (d: Drawn): string[] => findAll(d, (n) => n.props.className === 'sa__error').map((n) => textOf(n))
async function refusing<T>(detail: string, run: () => Promise<T>): Promise<T> {
  const answer = globalThis.fetch
  globalThis.fetch = (async (address: string | URL, init: RequestInit = {}) =>
    (init.method ?? 'GET') === 'GET' ? answer(address, init) : new Response(JSON.stringify({ detail }), { status: 422 })) as typeof fetch
  try {
    return await run()
  } finally {
    globalThis.fetch = answer
  }
}
/** The form a dialog's filled button sends, found as a browser finds it: by the button's `form`. */
const formOf = (dialog: Drawn): { form: Drawn; send: Drawn } => {
  const send = findAll(parts(dialog, 'DialogActions'), (n) => n.type === 'button' && n.props.type === 'submit')[0]
  return { send, form: findAll(dialog, (n) => n.type === 'form' && n.props.id === send?.props.form)[0] }
}

test('settings the server will not save: the reason is said in the dialog; Enter saves, as the button does', async () => {
  serve()
  const draw = mount(BackupsView, {})
  act(button(await settle(draw), 'Edit settings'), 'onClick')
  const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
  const { form, send } = formOf(dialog())
  assert.equal(textOf(send).trim(), 'Save settings')
  assert.ok(form, 'the fields are in a form, which Enter in a field sends')
  await refusing('retention must be at least one day', async () => {
    let held = 0
    act(form, 'onSubmit', { preventDefault: () => void held++ })
    await settle(draw)
    assert.equal(held, 1, 'the page is not reloaded by the browser sending the form')
  })
  assert.deepEqual(saidIn(dialog()), ['retention must be at least one day'])
  assert.deepEqual(onThePage(draw()), [])
  act(dialog(), 'onClose')
  act(button(draw(), 'Edit settings'), 'onClick')
  assert.deepEqual(saidIn(dialog()), [], 'opened again, nothing is said')
})

test('a destination the server will not save: said in the dialog; the address is in a form, so the browser checks it', async () => {
  serve()
  const draw = mount(BackupsView, {})
  act(button(await settle(draw), 'Change destination'), 'onClick')
  const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
  // One field at a time, each from the drawing the last change made.
  const fields = (): Drawn[] => findAll(dialog(), (n) => n.type === 'input')
  for (let i = 0; i < fields().length; i++)
    act(fields()[i], 'onChange', { target: { value: fields()[i].props.type === 'url' ? 'https://store.example.org' : 'filled-in' } })
  const { form, send } = formOf(dialog())
  assert.equal(textOf(send).trim(), 'Save destination')
  assert.equal(send.props.disabled, false)
  assert.equal(findAll(form, (n) => n.type === 'input' && n.props.type === 'url').length, 1, 'the address field is inside the form that is sent')
  assert.equal(findAll(parts(dialog(), 'DialogActions'), (n) => n.type === 'button' && textOf(n).trim() === 'Test connection')[0].props.type, 'button', 'testing is not sending')
  await refusing('set an encryption recipient before sending backups off the host', async () => {
    act(form, 'onSubmit', { preventDefault: () => {} })
    await settle(draw)
  })
  assert.deepEqual(saidIn(dialog()), ['set an encryption recipient before sending backups off the host'])
  assert.deepEqual(onThePage(draw()), [])
})

test('Recovery names the runbook in view, and says there is no one-click restore', async () => {
  serve()
  const d = await settle(mount(BackupsView, {}))
  const recovery = parts(d, 'ListCard').find((c) => c.props.title === 'Recovery')!
  assert.match(textOf(recovery.props.line), /docs\/dr-restore-runbook\.md.*no one-click restore/)
})

// "Use deployment defaults" changes every setting at one press, and a press is no field's change.
test('settings changed with the Use deployment defaults button count as something entered', async () => {
  serve()
  const draw = mount(BackupsView, {})
  act(button(await settle(draw), 'Edit settings'), 'onClick')
  const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
  assert.equal(dialog().props.dirty, 'auto')
  act(button(parts(dialog(), 'DialogActions')[0], 'Use deployment defaults'), 'onClick')
  assert.equal(dialog().props.dirty, true)
  act(dialog(), 'onClose')
  act(button(draw(), 'Edit settings'), 'onClick')
  assert.equal(dialog().props.dirty, 'auto', 'opened again, nothing is entered')
})
