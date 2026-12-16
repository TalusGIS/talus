/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { afterNextDraw, type DrawnMap } from './tileAddress.ts'

function standIn() {
  const listeners: Array<() => void> = []
  let repaints = 0
  const map: DrawnMap = {
    once: (_type, listener) => listeners.push(listener),
    triggerRepaint: () => { repaints += 1 },
  }
  return { map, draw: () => listeners.splice(0).forEach((l) => l()), repaints: () => repaints }
}

test('a new tile address waits for the next draw, and that draw is asked for', () => {
  const { map, draw, repaints } = standIn()
  const set: string[] = []
  afterNextDraw(map, () => set.push('tiles'))
  assert.deepEqual(set, [], 'not while the source may be paused')
  assert.equal(repaints(), 1)
  draw()
  assert.deepEqual(set, ['tiles'])
  draw()
  assert.deepEqual(set, ['tiles'], 'once only')
})
