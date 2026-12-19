/// <reference types="node" />
// The sharing policy and the notice are saved through one door by two screens. Neither may put back what another
// administrator has changed of the other since the screen was opened.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, held, mount, parts, renew, server, settle, textOf, type Asked, type Drawn } from '../../testing/screen.ts'

const { default: SharingView } = await import('./SharingView.tsx')
const { default: NoticesView } = await import('./NoticesView.tsx')

/** The stored settings, changed by a save as the server changes them: a policy left out is left as it is. */
let stored: Record<string, unknown>
let fault: number | null
/** What becomes of a request: nothing said, it is answered; 'lost' is an answer that does not come, though a save was stored. */
let fate: (r: Asked) => unknown
beforeEach(() => {
  fate = () => undefined
  stored = { bannerEnabled: true, bannerMessage: 'Server down at 5', bannerLevel: 'warning', nonadminCanSharePublic: true, nonadminCanTransferOwnership: true }
  fault = null
  asked.length = 0
  server((r) => {
    if (r.path.includes('/public-sharing')) return { enabled: r.body.enabled ?? true, source: 'override', publicItemCount: 0 }
    if (fault !== null) return fault
    if (r.method === 'PUT') stored = { ...stored, ...r.body }
    const now = { ...stored }
    const own = fate(r)
    return own instanceof Promise ? own.then(() => now) : (own ?? now)
  })
})
const box = (d: Drawn, label: RegExp) => findAll(findAll(d, (n) => n.type === 'label' && label.test(textOf(n)))[0], (n) => n.type === 'input')[0]
const press = (d: Drawn, label: string) => act(findAll(d, (n) => n.type === 'button' && textOf(n) === label)[0], 'onClick')
const SHARE = /share their layers/
const TRANSFER = /transfer ownership/
const tick = (d: Drawn, label: RegExp, checked: boolean) => act(box(d, label), 'onChange', { target: { checked } })
const save = (d: Drawn) => findAll(d, (n) => n.type === 'button' && /^(Save policy|Saving…)$/.test(textOf(n)))[0]
/** The policies a save sent, without the notice that has to go with them. */
const sent = () => asked.filter((r) => r.method === 'PUT' && r.path === '/org-settings')
  .map((r) => Object.fromEntries(Object.entries(r.body).filter(([k]) => k.startsWith('nonadmin'))))
/** Flip the master switch of the same page, and confirm it. */
async function flip(draw: () => Drawn, on = false): Promise<Drawn> {
  act(box(await settle(draw), /Offer public access/), 'onChange', { target: { checked: on } })
  act(parts(await settle(draw), 'ConfirmDialog')[0], 'onConfirm')
  return settle(draw)
}

test('saving the policy leaves the notice, and the other policy, as they are by then', async () => {
  const draw = mount(SharingView, {})
  act(box(await settle(draw), /transfer ownership/), 'onChange', { target: { checked: false } })
  // meanwhile another administrator takes the notice down and stops public sharing by members
  Object.assign(stored, { bannerEnabled: false, bannerMessage: null, nonadminCanSharePublic: false })
  press(await settle(draw), 'Save policy')
  const d = await settle(draw)
  assert.deepEqual(stored, { bannerEnabled: false, bannerMessage: null, bannerLevel: 'warning', nonadminCanSharePublic: false, nonadminCanTransferOwnership: false })
  assert.equal(box(d, /share their layers/).props.checked, false, 'and the screen shows what is stored')
  assert.match(textOf(d), /Saved\./)
})

test('a new notice survives it too, and each policy can still be turned on and off', async () => {
  const draw = mount(SharingView, {})
  act(box(await settle(draw), /share their layers/), 'onChange', { target: { checked: false } })
  Object.assign(stored, { bannerMessage: 'Back at 6', bannerLevel: 'info' })
  press(await settle(draw), 'Save policy')
  await settle(draw)
  assert.deepEqual(stored, { bannerEnabled: true, bannerMessage: 'Back at 6', bannerLevel: 'info', nonadminCanSharePublic: false, nonadminCanTransferOwnership: true })
  act(box(await settle(draw), /share their layers/), 'onChange', { target: { checked: true } })
  press(await settle(draw), 'Save policy')
  await settle(draw)
  assert.equal(stored.nonadminCanSharePublic, true)
})

test('nothing is saved when the settings cannot be read just before, and what was ticked stays', async () => {
  const draw = mount(SharingView, {})
  act(box(await settle(draw), /transfer ownership/), 'onChange', { target: { checked: false } })
  const before = { ...stored }
  fault = 503
  press(await settle(draw), 'Save policy')
  const d = await settle(draw)
  assert.deepEqual(stored, before)
  assert.ok(!asked.some((r) => r.method === 'PUT'))
  assert.match(textOf(d), /status 503/)
  assert.equal(box(d, /transfer ownership/).props.checked, false)
  fault = null
  press(d, 'Save policy')
  await settle(draw)
  assert.equal(stored.nonadminCanTransferOwnership, false)
})

test('saving the notice leaves the policy as it is by then', async () => {
  const draw = mount(NoticesView, {})
  act(box(await settle(draw), /Show a banner/), 'onChange', { target: { checked: false } })
  Object.assign(stored, { nonadminCanSharePublic: false, nonadminCanTransferOwnership: false })
  renew()
  press(await settle(draw), 'Save notice')
  await settle(draw)
  assert.deepEqual(stored, { bannerEnabled: false, bannerMessage: 'Server down at 5', bannerLevel: 'warning', nonadminCanSharePublic: false, nonadminCanTransferOwnership: false })
})

test('flipping the master switch does not turn an untouched box into a change', async () => {
  const draw = mount(SharingView, {})
  await settle(draw)
  stored.nonadminCanSharePublic = false // another administrator stops members sharing publicly
  const d = await flip(draw)
  assert.equal(save(d).props.disabled, true, 'nothing was changed here, so there is nothing to save')
  assert.equal(box(d, SHARE).props.checked, false, 'and the box shows what is stored')
  tick(d, TRANSFER, false)
  press(await settle(draw), 'Save policy')
  await settle(draw)
  assert.deepEqual(sent(), [{ nonadminCanTransferOwnership: false }])
  assert.equal(stored.nonadminCanSharePublic, false)
})

test('a first read that answers after the switch has read the settings again changes nothing', async () => {
  const slow = held()
  let first = true
  fate = (r) => {
    if (r.path !== '/org-settings' || !first) return undefined
    first = false
    return slow.answer // what was stored when it was asked
  }
  const draw = mount(SharingView, {})
  await settle(draw)
  stored.nonadminCanSharePublic = false
  await flip(draw)
  slow.give(null)
  const d = await settle(draw)
  assert.equal(box(d, SHARE).props.checked, false)
  assert.equal(save(d).props.disabled, true)
})

test('a change of one’s own that is not saved yet survives the master switch', async () => {
  const draw = mount(SharingView, {})
  tick(await settle(draw), SHARE, false)
  const d = await flip(draw)
  assert.equal(box(d, SHARE).props.checked, false)
  assert.equal(save(d).props.disabled, false)
  press(d, 'Save policy')
  await settle(draw)
  assert.deepEqual(sent(), [{ nonadminCanSharePublic: false }])
})

test('boxes first read by way of the master switch show what is stored, also after a renewal', async () => {
  Object.assign(stored, { nonadminCanSharePublic: true, nonadminCanTransferOwnership: false }) // neither as it is by default
  fault = 503
  const draw = mount(SharingView, {})
  await settle(draw)
  fault = null
  const d = await flip(draw)
  assert.equal(box(d, SHARE).props.checked, true)
  assert.equal(box(d, TRANSFER).props.checked, false)
  assert.equal(save(d).props.disabled, true)
  assert.doesNotMatch(textOf(d), /status 503/)
  tick(d, SHARE, false)
  await settle(draw)
  renew()
  assert.equal(box(await settle(draw), SHARE).props.checked, false, 'a renewal does not undo it')
})

test('a save that was stored, though its answer was lost, is known to be stored', async () => {
  stored.nonadminCanSharePublic = false
  const draw = mount(SharingView, {})
  tick(await settle(draw), SHARE, true)
  fate = (r) => (r.method === 'PUT' ? 'lost' : undefined)
  press(await settle(draw), 'Save policy')
  let d = await settle(draw)
  assert.equal(stored.nonadminCanSharePublic, true)
  assert.match(textOf(d), /Saved\./)
  assert.doesNotMatch(textOf(d), /Save failed/)
  fate = () => undefined
  tick(d, SHARE, false) // turned off again: that is a change
  d = await settle(draw)
  assert.equal(save(d).props.disabled, false)
  press(d, 'Save policy')
  await settle(draw)
  assert.equal(stored.nonadminCanSharePublic, false)
})

test('while nobody can say what is stored, the box can be saved either way', async () => {
  stored.nonadminCanSharePublic = false
  const draw = mount(SharingView, {})
  tick(await settle(draw), SHARE, true)
  // the save is stored, and neither its answer nor the look at what is stored comes back
  fate = (r) => (r.method === 'PUT' || stored.nonadminCanSharePublic === true ? 'lost' : undefined)
  press(await settle(draw), 'Save policy')
  let d = await settle(draw)
  assert.match(textOf(d), /Save failed/)
  assert.equal(save(d).props.disabled, false)
  fate = () => undefined
  tick(d, SHARE, false)
  d = await settle(draw)
  assert.equal(box(d, SHARE).props.checked, false)
  assert.equal(save(d).props.disabled, false, 'off again, as it was at first, but not as it is stored')
  // the other policy is not in doubt: put back, it is no change
  tick(d, TRANSFER, false)
  tick(await settle(draw), TRANSFER, true)
  press(await settle(draw), 'Save policy')
  await settle(draw)
  assert.deepEqual(sent().at(-1), { nonadminCanSharePublic: false })
  assert.equal(stored.nonadminCanSharePublic, false)
})

test('the switch and the policy are not changed at the same time, nor a box while either is', async () => {
  const draw = mount(SharingView, {})
  await settle(draw)
  const out = held()
  fate = () => out.answer
  act(box(draw(), /Offer public access/), 'onChange', { target: { checked: false } })
  tick(await settle(draw), TRANSFER, false)
  act(parts(await settle(draw), 'ConfirmDialog')[0], 'onConfirm')
  let d = await settle(draw)
  for (const what of [box(d, SHARE), box(d, TRANSFER), save(d)]) assert.equal(what.props.disabled, true)
  out.give(null)
  d = await settle(draw)
  const saving = held()
  fate = () => saving.answer
  press(d, 'Save policy')
  d = await settle(draw)
  for (const what of [box(d, SHARE), box(d, TRANSFER), save(d), box(d, /Offer public access/)]) assert.equal(what.props.disabled, true)
  saving.give(null)
  d = await settle(draw)
  for (const what of [box(d, SHARE), box(d, /Offer public access/)]) assert.equal(what.props.disabled, false)
  assert.deepEqual(sent(), [{ nonadminCanTransferOwnership: false }])
})
