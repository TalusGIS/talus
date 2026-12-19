import assert from 'node:assert/strict'
import { test } from 'node:test'

import { lastAnswerStands } from './lastAnswer.ts'

const refusal = (status: number) => Object.assign(new Error('no'), { status })

test('a lost read leaves the figure up; a new question or a refusal does not', () => {
  assert.equal(lastAnswerStands(new TypeError('Failed to fetch'), 'q', 'q'), true)
  assert.equal(lastAnswerStands(refusal(503), 'q', 'q'), true)
  assert.equal(lastAnswerStands(new TypeError('Failed to fetch'), 'other filters', 'q'), false)
  assert.equal(lastAnswerStands(new TypeError('Failed to fetch'), 'q', null), false, 'nothing was ever answered')
  for (const status of [403, 404]) assert.equal(lastAnswerStands(refusal(status), 'q', 'q'), false)
})

test('a sign-in that has run out, or too much asked at once, takes nothing away; a new question still does', () => {
  for (const status of [401, 429]) {
    assert.equal(lastAnswerStands(refusal(status), 'q', 'q'), true)
    assert.equal(lastAnswerStands(refusal(status), 'other filters', 'q'), false)
    assert.equal(lastAnswerStands(refusal(status), 'q', null), false)
  }
})
