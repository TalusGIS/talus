/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { leftOutSentence } from './importLeftOut.ts'

const BINARY = 'binary data, which Talus has no field type for'

test('nothing is said when no column was left out', () => {
  assert.equal(leftOutSentence([]), null)
})

test('one column is named with its reason', () => {
  assert.equal(
    leftOutSentence([{ name: 'photo', reason: BINARY }]),
    `Not imported: photo (${BINARY}). The rows are imported without that column.`,
  )
})

test('columns that share a reason are named together', () => {
  assert.equal(
    leftOutSentence([
      { name: 'photo', reason: BINARY },
      { name: 'scan', reason: BINARY },
      { name: 'shape2', reason: 'a second shape' },
    ]),
    `Not imported: photo, scan (${BINARY}); shape2 (a second shape). The rows are imported without those columns.`,
  )
})

test('a long run of names is cut and the rest counted', () => {
  const many = Array.from({ length: 13 }, (_, i) => ({ name: `p${i}`, reason: BINARY }))
  assert.equal(
    leftOutSentence(many),
    `Not imported: p0, p1, p2, p3, p4, p5, p6, p7, p8, p9 and 3 more (${BINARY}). The rows are imported without those columns.`,
  )
})
