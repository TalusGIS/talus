/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { REFUSAL_SHOWN, refusalSentence } from './refusal.ts'

test('a rule of ours: the member, then the reason without the library prefix', () => {
  const detail = [
    {
      type: 'value_error',
      loc: ['body', 'username'],
      msg: 'Value error, required; 1–128 characters, no whitespace or control characters',
    },
  ]
  assert.equal(
    refusalSentence(detail),
    'username: required; 1–128 characters, no whitespace or control characters.',
  )
})

test('a missing member says which one', () => {
  assert.equal(
    refusalSentence([{ type: 'missing', loc: ['body', 'name'], msg: 'Field required' }]),
    'name: Field required.',
  )
})

test('a problem with the body as a whole has no name in front', () => {
  const detail = [{ type: 'value_error', loc: ['body'], msg: 'Value error, only https:// destinations are allowed' }]
  assert.equal(refusalSentence(detail), 'Only https:// destinations are allowed.')
})

test('a reason that starts with a member name keeps the name as the API spells it', () => {
  const detail = [{ type: 'value_error', loc: ['body'], msg: 'Value error, smtpHost is not a valid hostname' }]
  assert.equal(refusalSentence(detail), 'smtpHost is not a valid hostname.')
})

test('a member inside a list is named with its position', () => {
  const detail = [{ type: 'string_too_long', loc: ['body', 'rows', 2, 'label'], msg: 'String should have at most 80 characters' }]
  assert.equal(refusalSentence(detail), 'rows.2.label: String should have at most 80 characters.')
})

test('a reason that already ends a sentence is not given a second full stop', () => {
  assert.equal(
    refusalSentence([{ type: 'x', loc: ['query', 'limit'], msg: 'Is that a number?' }]),
    'limit: Is that a number?',
  )
})

test('the first few are spelled out, then how many more', () => {
  const detail = Array.from({ length: REFUSAL_SHOWN + 4 }, (_, i) => ({
    type: 'extra_forbidden',
    loc: ['body', `made_up_${i}`],
    msg: 'Extra inputs are not permitted',
  }))
  assert.equal(
    refusalSentence(detail),
    'made_up_0: Extra inputs are not permitted. made_up_1: Extra inputs are not permitted. ' +
      'made_up_2: Extra inputs are not permitted. And 4 more.',
  )
  assert.equal(refusalSentence(detail.slice(0, REFUSAL_SHOWN))?.includes('more'), false)
})

test('anything that is not a list of problems is left to the caller', () => {
  for (const detail of [
    undefined,
    null,
    'a plain sentence',
    { message: 'a structured refusal' },
    [],
    ['a list of strings'],
    [{ loc: ['body', 'x'] }],
    [{ loc: ['body', 'x'], msg: '   ' }],
    [{ type: 'missing', loc: ['body', 'x'], msg: 'Field required' }, 'and something else'],
  ]) {
    assert.equal(refusalSentence(detail), null, JSON.stringify(detail))
  }
})

test('a problem with no location still gives its reason', () => {
  assert.equal(refusalSentence([{ msg: 'Value error, the two dates are the wrong way round' }]), 'The two dates are the wrong way round.')
})

test('a door’s own list of sentences: each ended, joined, the rest counted', async () => {
  const { plainList } = await import('./refusal.ts')
  assert.equal(plainList(["'a' is not an active field of this layer", 'sum gives a number.']),
    "'a' is not an active field of this layer. sum gives a number.")
  assert.equal(plainList(['x']), 'x.')
  for (const d of [undefined, [], ['ok', 3], [''], 'a string', [{ msg: 'x' }]]) assert.equal(plainList(d), null, JSON.stringify(d))
  const many = plainList(['one', 'two', 'three', 'four', 'five', 'six', 'seven'])
  assert.ok(many?.endsWith('more.'))
})
