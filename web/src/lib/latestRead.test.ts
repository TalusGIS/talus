import assert from 'node:assert/strict'
import { test } from 'node:test'

import { LatestRead } from './latestRead.ts'

test('only the read begun last counts, in whatever order the answers come', () => {
  const reads = new LatestRead()
  const first = reads.begin()
  const second = reads.begin()
  assert.equal(second(), true, 'the newest answers first')
  assert.equal(first(), false, 'the older one is dropped, good or failed')
  const third = reads.begin()
  const fourth = reads.begin()
  assert.equal(third(), false, 'an older answer that comes first is dropped too')
  assert.equal(fourth(), true)
})

test('it says whether the answer that counts is still awaited', () => {
  const reads = new LatestRead()
  assert.equal(reads.waiting, false, 'nothing was asked')
  const first = reads.begin()
  assert.equal(reads.waiting, true)
  const second = reads.begin()
  first()
  assert.equal(reads.waiting, true, 'an answer that does not count ends nothing')
  second()
  assert.equal(reads.waiting, false)
})
