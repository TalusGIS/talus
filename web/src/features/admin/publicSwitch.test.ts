/// <reference types="node" />
// The switch for public sharing can be changed though its answer is lost. The page must then never say that public
// sharing is off when it is on, or may be.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, held, mount, parts, renew, server, settle, textOf, type Asked, type Drawn } from '../../testing/screen.ts'

const { default: SharingView } = await import('./SharingView.tsx')

let on: boolean
/** What becomes of a request for the switch, or of one for the settings: nothing said, it is answered. */
let fate: (r: Asked) => unknown
const policies = { bannerEnabled: false, bannerMessage: null, bannerLevel: 'info', nonadminCanSharePublic: false, nonadminCanTransferOwnership: true }
beforeEach(() => {
  on = false
  fate = () => undefined
  asked.length = 0
  server((r) => {
    const own = fate(r)
    if (typeof own === 'number' && own < 500) return own // refused: nothing is stored
    if (!r.path.includes('/public-sharing')) return own ?? policies
    if (r.method === 'PUT') on = r.body.enabled as boolean
    const now = { enabled: on, source: 'override', publicItemCount: 12 }
    return own instanceof Promise ? own.then((x) => x ?? now) : (own ?? now)
  })
})
const theSwitch = (d: Drawn): Drawn | undefined =>
  findAll(d, (n) => n.type === 'label' && /Offer public access/.test(textOf(n))).flatMap((l) => findAll(l, (n) => n.type === 'input'))[0]
async function flip(draw: () => Drawn, next: boolean): Promise<Drawn> {
  act(theSwitch(await settle(draw)), 'onChange', { target: { checked: next } })
  act(parts(await settle(draw), 'ConfirmDialog')[0], 'onConfirm')
  return settle(draw)
}
const isPut = (r: Asked): boolean => r.method === 'PUT'
const SAYS_OFF = /Off \(the default\)/
const COULD_NOT = /Could not change public sharing/
const NOT_KNOWN = /The server did not answer\. Public sharing may or may not have been changed\. Open this page again to see\./

for (const next of [true, false]) {
  test(`turned ${next ? 'on' : 'off'}, and the answer lost: the page shows what is so`, async () => {
    on = !next
    fate = (r) => (isPut(r) ? 'lost' : undefined)
    const draw = mount(SharingView, {})
    const d = await flip(draw, next)
    assert.equal(on, next)
    assert.equal(theSwitch(d)?.props.checked, next)
    assert.equal(SAYS_OFF.test(textOf(d)), !next)
    assert.doesNotMatch(textOf(d), COULD_NOT)
    assert.equal(parts(d, 'ConfirmDialog').length, 0)
    assert.equal(theSwitch(d)?.props.disabled, false)
  })
}

test('the same when the server stored it and then failed', async () => {
  fate = (r) => (isPut(r) ? 500 : undefined)
  const d = await flip(mount(SharingView, {}), true)
  assert.equal(theSwitch(d)?.props.checked, true)
  assert.doesNotMatch(textOf(d), /status 500/)
})

test('while nobody can say whether it was changed, the page says neither on nor off, and asks again', async () => {
  let away = false
  fate = (r) => {
    if (isPut(r)) away = true
    return away ? 'lost' : undefined
  }
  const draw = mount(SharingView, {})
  let d = await flip(draw, true)
  assert.equal(on, true)
  assert.equal(theSwitch(d), undefined)
  assert.doesNotMatch(textOf(d), SAYS_OFF)
  assert.doesNotMatch(textOf(d), /while public access is off above/)
  assert.match(textOf(d), NOT_KNOWN)
  assert.equal(parts(d, 'ConfirmDialog').length, 0)
  away = false
  fate = () => undefined
  renew()
  d = await settle(draw)
  assert.equal(theSwitch(d)?.props.checked, true)
  assert.doesNotMatch(textOf(d), NOT_KNOWN)
  // and it can be turned off from here
  d = await flip(draw, false)
  assert.equal(on, false)
  assert.match(textOf(d), SAYS_OFF)
})

test('nor does it say off while it looks', async () => {
  const look = held()
  let sent = false
  fate = (r) => {
    if (isPut(r)) {
      sent = true
      return 'lost'
    }
    return sent && r.path.includes('/public-sharing') ? look.answer : undefined
  }
  const draw = mount(SharingView, {})
  let d = await flip(draw, true)
  assert.doesNotMatch(textOf(d), SAYS_OFF)
  assert.equal(theSwitch(d), undefined)
  look.give(null)
  d = await settle(draw)
  assert.equal(theSwitch(d)?.props.checked, true)
  assert.equal(parts(d, 'ConfirmDialog').length, 0, 'the question is not asked a second time')
})

test('a change that never reached the server is said not to have been made', async () => {
  fate = (r) => {
    if (!isPut(r)) return undefined
    r.body.enabled = on // what is stored stays as it is
    return 'lost'
  }
  const d = await flip(mount(SharingView, {}), true)
  assert.equal(theSwitch(d)?.props.checked, false)
  assert.match(textOf(d), COULD_NOT)
})

test('a refusal keeps the switch as it is and gives the server’s words, also when nothing more can be read', async () => {
  let away = false
  fate = (r) => {
    if (away) return 'lost'
    if (!isPut(r)) return undefined
    away = true
    return 403
  }
  const d = await flip(mount(SharingView, {}), true)
  assert.equal(theSwitch(d)?.props.checked, false)
  assert.match(textOf(d), /status 403/)
  assert.doesNotMatch(textOf(d), NOT_KNOWN)
})

test('changed, and only the look at the policies lost: it is not said that it could not be changed', async () => {
  let sent = false
  fate = (r) => {
    if (isPut(r)) sent = true
    return sent && !isPut(r) ? 'lost' : undefined
  }
  const d = await flip(mount(SharingView, {}), true)
  assert.equal(theSwitch(d)?.props.checked, true)
  assert.doesNotMatch(textOf(d), COULD_NOT)
})
