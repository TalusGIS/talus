/// <reference types="node" />
// The row's menu, the page's part: which acts can be chosen, and when the list opens upward.
import assert from 'node:assert/strict'
import { test } from 'node:test'

const { actsOf, opensUp } = await import('./menuDom.ts')

const box = (top: number, bottom: number) => ({ getBoundingClientRect: () => ({ top, bottom }) }) as unknown as HTMLElement
const tall = (offsetHeight: number) => ({ offsetHeight }) as unknown as HTMLElement

test('the list opens downward while it fits, and upward only when it does not and there is room above', () => {
  Object.assign(globalThis, { window: { innerHeight: 800 } })
  assert.equal(opensUp(box(300, 330), tall(160)), false, 'fits below')
  assert.equal(opensUp(box(700, 730), tall(160)), true, 'would run past the bottom')
  assert.equal(opensUp(box(100, 730), tall(160)), false, 'no room above either: stay below, where the page can scroll')
  assert.equal(opensUp(null, tall(160)), false)
})

test('only the acts that can be chosen are counted, and a list that is not there has none', () => {
  let asked = ''
  const list = { querySelectorAll: (sel: string) => ((asked = sel), ['a', 'b']) } as unknown as HTMLElement
  assert.deepEqual(actsOf(list), ['a', 'b'])
  assert.equal(asked, '[role="menuitem"]:not(:disabled)')
  assert.deepEqual(actsOf(null), [])
})
