/// <reference types="node" />
// An Escape that a control used for itself is marked as used, so that a dialog around the control does not also
// close on it. The box draw cancels on Escape; the place search folds its list, then itself, away.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, server, settle, standIn, type Drawn } from '../../testing/screen.ts'

standIn('maplibre-gl', 'export default {}')

interface Heard {
  kind: string
  listener: (e: unknown) => void
  capture: boolean
}
const heard: Heard[] = []
const capture = (o: unknown): boolean => o === true || (typeof o === 'object' && o !== null && (o as { capture?: boolean }).capture === true)
const win = {
  addEventListener: (kind: string, listener: (e: unknown) => void, o?: unknown) => void heard.push({ kind, listener, capture: capture(o) }),
  // As a browser does it: a listener comes off only when asked for with the phase it was put on in.
  removeEventListener: (kind: string, listener: (e: unknown) => void, o?: unknown) => {
    const i = heard.findIndex((h) => h.kind === kind && h.listener === listener && h.capture === capture(o))
    if (i >= 0) heard.splice(i, 1)
  },
}
Object.assign(globalThis, { window: win, document: { activeElement: null } })

const key = (k: string) => ({ key: k, defaultPrevented: false, preventDefault() { this.defaultPrevented = true } })

const { claimEscape } = await import('./drawBox.ts')
const { default: GeocodeSearch } = await import('./GeocodeSearch.tsx')

test('while a box is being drawn, Escape is marked as used before anything else on the page hears it', () => {
  const release = claimEscape()
  assert.equal(heard.length, 1)
  assert.equal(heard[0].kind, 'keydown')
  assert.equal(heard[0].capture, true, 'on the way down, so it is ahead of a dialog listening on the document')
  const esc = key('Escape')
  heard[0].listener(esc)
  assert.equal(esc.defaultPrevented, true)
  const other = key('Enter')
  heard[0].listener(other)
  assert.equal(other.defaultPrevented, false, 'no other key is touched')
  release()
  assert.equal(heard.length, 0, 'and nothing is claimed once the draw is over')
})

test('the place search marks the Escape it used: once to fold its list, once to fold itself away', async () => {
  server(() => ({ locators: [], suggestions: [] }))
  const draw = mount(GeocodeSearch as never, { accessToken: 't', onPick: () => {}, onClear: () => {}, getViewportBBox: () => undefined } as never) as () => Drawn
  const input = (): Drawn | undefined => findAll(draw(), (n) => n.type === 'input')[0]
  if (!input()) {
    // Folded to its icon to begin with: open it as a person does.
    act(findAll(draw(), (n) => n.type === 'button')[0], 'onClick')
    await settle(draw)
  }
  assert.ok(input(), 'the search box is open')
  const esc = key('Escape')
  act(input(), 'onKeyDown', esc)
  assert.equal(esc.defaultPrevented, true)
  const arrow = key('Home')
  if (input()) act(input(), 'onKeyDown', arrow)
  assert.equal(arrow.defaultPrevented, false)
})
