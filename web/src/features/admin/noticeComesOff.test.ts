/// <reference types="node" />
// A notice can be stored though the answer to the save is lost. It must be possible to take it off again from the page.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, mount, server, settle, textOf, type Asked, type Drawn } from '../../testing/screen.ts'

const { default: NoticesView } = await import('./NoticesView.tsx')

let stored: Record<string, unknown>
/** What becomes of a request: nothing said, it is answered; 'lost', though a save was stored; a number, and nothing is stored. */
let fate: (r: Asked) => unknown
beforeEach(() => {
  stored = { bannerEnabled: false, bannerMessage: 'Maintenance', bannerLevel: 'info', nonadminCanSharePublic: false, nonadminCanTransferOwnership: true }
  fate = () => undefined
  asked.length = 0
  server((r) => {
    const own = fate(r)
    if (typeof own === 'number') return own
    if (r.method === 'PUT') stored = { ...stored, ...r.body }
    return own ?? { ...stored }
  })
})
const isPut = (r: Asked): boolean => r.method === 'PUT'
const box = (d: Drawn) => findAll(d, (n) => n.type === 'input' && n.props.type === 'checkbox')[0]
const save = (d: Drawn) => findAll(d, (n) => n.type === 'button' && textOf(n) === 'Save notice')[0]
const show = async (draw: () => Drawn, checked: boolean): Promise<Drawn> => {
  act(box(await settle(draw)), 'onChange', { target: { checked } })
  return settle(draw)
}
const press = async (draw: () => Drawn): Promise<Drawn> => {
  act(save(await settle(draw)), 'onClick')
  return settle(draw)
}

test('put up, and the answer lost: the page knows that it is up, and it can be taken off', async () => {
  const draw = mount(NoticesView, {})
  await show(draw, true)
  fate = (r) => (isPut(r) ? 'lost' : undefined)
  let d = await press(draw)
  assert.equal(stored.bannerEnabled, true)
  assert.match(textOf(d), /Saved\./)
  assert.doesNotMatch(textOf(d), /Save failed/)
  assert.equal(save(d).props.disabled, true)
  fate = () => undefined
  d = await show(draw, false)
  assert.equal(save(d).props.disabled, false)
  await press(draw)
  assert.equal(stored.bannerEnabled, false)
})

test('while nobody can say whether it is up, it can be saved either way', async () => {
  const draw = mount(NoticesView, {})
  await show(draw, true)
  let away = false
  fate = (r) => {
    if (isPut(r)) away = true
    return away ? 'lost' : undefined
  }
  let d = await press(draw)
  assert.equal(stored.bannerEnabled, true)
  assert.match(textOf(d), /Save failed/)
  assert.equal(save(d).props.disabled, false)
  fate = () => undefined
  d = await show(draw, false) // as it was at first, but not as it is stored
  assert.equal(save(d).props.disabled, false)
  d = await press(draw)
  assert.equal(stored.bannerEnabled, false)
  assert.match(textOf(d), /Saved\./)
  assert.equal(save(d).props.disabled, true)
})

test('a save that was refused is not said to be saved, and what was typed stays', async () => {
  const draw = mount(NoticesView, {})
  await show(draw, true)
  fate = (r) => (isPut(r) ? 503 : undefined)
  const d = await press(draw)
  assert.match(textOf(d), /status 503/)
  assert.doesNotMatch(textOf(d), /Saved\./)
  assert.equal(box(d).props.checked, true)
  assert.equal(save(d).props.disabled, false)
})

test('another administrator’s notice is not said to be one’s own', async () => {
  const draw = mount(NoticesView, {})
  await show(draw, true)
  fate = (r) => (isPut(r) ? 503 : undefined)
  Object.assign(stored, { bannerEnabled: true, bannerMessage: 'Back at 6' })
  const d = await press(draw)
  assert.doesNotMatch(textOf(d), /Saved\./)
  assert.equal(findAll(d, (n) => n.type === 'textarea')[0].props.value, 'Maintenance')
  assert.equal(save(d).props.disabled, false)
})
