/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { NumberRangesResponse } from '@/lib/api'

import {
  describeNumbers,
  keptSelectors,
  notANumberNote,
  nothingToDivide,
  readFailed,
  readNumberBox,
} from './rangeEditorModel.ts'

const res = (r: Partial<NumberRangesResponse>): NumberRangesResponse => ({
  layer_id: 'tal_0000abcd',
  field: 'year_built',
  min: 0,
  max: 2025,
  count: 40,
  blank: 0,
  below: 0,
  first: 0,
  edges: [],
  ...r,
})

// --- the start box --------------------------------------------------------------------------

test('text that is not a number keeps the start there was, in either box', () => {
  // a number box hands over '' for "1,950", "1e" or "-", and says the input is bad
  assert.deepEqual(readNumberBox('', true, true, 1800), { kind: 'not-a-number' })
  assert.deepEqual(readNumberBox('', true, true, null), { kind: 'not-a-number' })
  assert.deepEqual(readNumberBox('', true, false, 1950), { kind: 'not-a-number' })
  assert.deepEqual(readNumberBox('1e999', false, true, 5), { kind: 'not-a-number' })
})

test('an empty start box still means no start; an empty range box is put back', () => {
  assert.deepEqual(readNumberBox('', false, true, 1800), { kind: 'commit', value: null })
  assert.deepEqual(readNumberBox('  ', false, true, null), { kind: 'same' })
  assert.deepEqual(readNumberBox('', false, false, 1950), { kind: 'put-back' })
})

test('a number is taken as typed', () => {
  assert.deepEqual(readNumberBox(' 1950 ', false, true, 1800), { kind: 'commit', value: 1950 })
  assert.deepEqual(readNumberBox('-2.5', false, false, 0), { kind: 'commit', value: -2.5 })
  assert.deepEqual(readNumberBox('1800', false, true, 1800), { kind: 'same' })
})

test('the note beside the box says the start was kept', () => {
  assert.equal(notANumberNote(1800), 'That was not a number, so the lowest range still starts at 1800.')
  assert.equal(notANumberNote(null), 'That was not a number, so the lowest range still has no start.')
})

// --- what the numbers turned out to be ------------------------------------------------------

test('with a start, the note names the first number at or above it', () => {
  assert.equal(
    describeNumbers(res({ below: 30, first: 1874 }), 1),
    'The numbers run from 0 to 2025; the lowest at or above your start is 1874. Records in the last color: 30 below 1.',
  )
})

test('with no start, or none below it, the note is as before', () => {
  assert.equal(describeNumbers(res({}), null), 'The numbers run from 0 to 2025.')
  assert.equal(describeNumbers(res({ min: 1874, first: 1874, blank: 3 }), 1), 'The numbers run from 1874 to 2025. Records in the last color: 3 with no number.')
  assert.equal(describeNumbers(res({ min: null, max: null, first: null, count: 0, blank: 4 }), null), 'No record has a number in this field.')
})

// --- when there is nothing to divide --------------------------------------------------------

test('every record holds one number', () => {
  const one = res({ min: 3, max: 3, first: 3, count: 10 })
  assert.equal(nothingToDivide(one, null, 'groups'), 'These records all have the same number, so there is nothing to divide.')
  assert.equal(nothingToDivide(one, 1, 'steps'), 'These records all have the same number, so there is nothing to divide.')
})

test('every record at or above the start holds one number, those below it differ', () => {
  const r = res({ min: 0, max: 1950, first: 1950, count: 10, below: 6 })
  assert.equal(nothingToDivide(r, 1, 'groups'), 'Every record at or above 1 holds the same number, 1950, so there is nothing to divide.')
})

test('the numbers are too far apart for equal steps', () => {
  const r = res({ min: -1e308, max: 1e308, first: -1e308, count: 3 })
  assert.equal(
    nothingToDivide(r, null, 'steps'),
    'The numbers run too far apart to divide into equal steps. Equal-sized groups can divide them.',
  )
})

test('numbers that can start no range', () => {
  const r = res({ min: 1, max: 5e300, first: 1, count: 2 })
  assert.equal(nothingToDivide(r, null, 'groups'), 'These numbers cannot be divided: a range must start above -1e300 and below 1e300.')
})

test('no record at or above the start, and no record with a number', () => {
  assert.equal(nothingToDivide(res({ min: 1, max: 2, first: null, count: 2, below: 2 }), 50, 'groups'), 'No record is at or above 50.')
  assert.equal(nothingToDivide(res({ min: null, max: null, first: null, count: 0, blank: 3 }), null, 'groups'), null)
})

// --- when reading fails ---------------------------------------------------------------------

test("the server's reason is shown", () => {
  assert.equal(
    readFailed({ status: 422, message: "field 'notes' does not hold numbers" }),
    "Could not read the numbers: field 'notes' does not hold numbers (HTTP 422).",
  )
  assert.equal(
    readFailed({ status: 422, message: 'start: a range must start above -1e300 and below 1e300.' }),
    'Could not read the numbers: start: a range must start above -1e300 and below 1e300 (HTTP 422).',
  )
})

test('a server fault keeps its error code, for the Helper', () => {
  // the client's stand-in for a fault with no reason carries the request's code
  assert.equal(
    readFailed({ status: 500, message: 'Request failed with status 500 (error code 1a2b3c4d)' }),
    'Could not read the numbers (HTTP 500, error code 1a2b3c4d).',
  )
})

test('with no reason to show, the status alone', () => {
  assert.equal(readFailed({ status: 502, message: 'Request failed with status 502' }), 'Could not read the numbers (HTTP 502).')
  assert.equal(readFailed({ status: 500, message: '' }), 'Could not read the numbers (HTTP 500).')
  assert.equal(readFailed(null), 'Could not read the numbers.')
})

// --- the selectors follow the ranges on screen ----------------------------------------------

test('Typed edges picked while a read is out: the count is that of the ranges shown', () => {
  // five ranges shown, the count changed to 7, Typed edges picked before the answer
  assert.deepEqual(keptSelectors({ grouping: 'groups', count: 7 }, { grouping: 'groups', count: 5 }, 5, 'typed'), {
    grouping: 'typed',
    count: 5,
  })
})

test('the count is always that of the ranges shown, when fewer came than were asked', () => {
  // seven asked, four came back ("4 ranges, not 7"); a later read fails, or an edge is typed
  assert.deepEqual(keptSelectors({ grouping: 'steps', count: 3 }, { grouping: 'groups', count: 7 }, 4, 'failed'), {
    grouping: 'groups',
    count: 4,
  })
  assert.deepEqual(keptSelectors({ grouping: 'groups', count: 7 }, { grouping: 'groups', count: 7 }, 4, 'typed'), {
    grouping: 'typed',
    count: 4,
  })
})

test('a failed read puts both selectors back to what made the ranges shown', () => {
  assert.deepEqual(keptSelectors({ grouping: 'steps', count: 7 }, { grouping: 'groups', count: 5 }, 5, 'failed'), {
    grouping: 'groups',
    count: 5,
  })
  assert.deepEqual(keptSelectors({ grouping: 'groups', count: 3 }, { grouping: 'typed', count: 4 }, 4, 'failed'), {
    grouping: 'typed',
    count: 4,
  })
})

test('with no ranges on screen, the selectors stay as asked', () => {
  assert.deepEqual(keptSelectors({ grouping: 'steps', count: 7 }, { grouping: 'groups', count: 5 }, 0, 'failed'), {
    grouping: 'steps',
    count: 7,
  })
  assert.deepEqual(keptSelectors({ grouping: 'steps', count: 7 }, { grouping: 'groups', count: 5 }, 0, 'typed'), {
    grouping: 'typed',
    count: 7,
  })
})
