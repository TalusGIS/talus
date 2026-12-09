/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { CustomField } from '@/lib/api'

// The zone is set before the modules load, so a wall time below is the same on every machine.
process.env.TZ = 'America/New_York'
const { nowLocalInput } = await import('../../lib/localTime.ts')
const { assembleProps, fillWhereNoOneCan, seed, seedValues, todayISO } = await import('./slotFormValues.ts')

const field = (fieldKey: string, dataType: CustomField['dataType'], over: Partial<CustomField> = {}): CustomField =>
  ({ fieldKey, dataType, defaultValue: null, defaultKind: 'constant', ...over }) as CustomField

const NOW = field('inspected_at', 'datetime', { defaultKind: 'now' })
const TODAY = field('inspected_on', 'date', { defaultKind: 'today' })
const NOTE = field('note', 'text')
const FIELDS = [NOTE, NOW, TODAY]

/** The current minute as the input shows it, read on both sides of `get` in case the minute turns. */
function isNow(get: () => unknown): boolean {
  const before = nowLocalInput()
  const got = get()
  return got === before || got === nowLocalInput()
}

test('a new record: a "now" field opens holding the current time, a "today" field today', () => {
  for (const absent of [undefined, null]) {
    assert.ok(isNow(() => seed(NOW, absent, true)))
    assert.equal(seed(TODAY, absent, true), todayISO())
  }
  const opened = seedValues(FIELDS, undefined, true)
  assert.match(String(opened.inspected_at), /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
  assert.equal(opened.inspected_on, todayISO())
  assert.equal(opened.note, '')
})

test('an existing record: an empty "now" field opens empty, and so does an empty "today" field', () => {
  // The record was made before the field was added (no key), or the value was cleared (null).
  for (const empty of [undefined, null]) {
    assert.equal(seed(NOW, empty, false), '')
    assert.equal(seed(TODAY, empty, false), '')
  }
  assert.deepEqual(seedValues(FIELDS, { note: 'Leaning post' }, false), {
    note: 'Leaning post',
    inspected_at: '',
    inspected_on: '',
  })
  // a record can exist with no props at all: it is still not a new one
  assert.deepEqual(seedValues(FIELDS, undefined, false), { note: '', inspected_at: '', inspected_on: '' })
})

test('an existing record opened and saved untouched is sent no time and no day', () => {
  for (const props of [{ note: 'Leaning post' }, { note: 'Leaning post', inspected_at: null, inspected_on: null }]) {
    const opened = seedValues(FIELDS, props, false)
    assert.deepEqual(assembleProps(FIELDS, opened, new Set(), props), {
      note: 'Leaning post',
      inspected_at: null,
      inspected_on: null,
    })
  }
})

test('a stored value is shown and sent back as it was, on either form', () => {
  const props = { note: 'x', inspected_at: '2026-12-05T14:30:22Z', inspected_on: '2026-12-05' }
  for (const creating of [true, false]) {
    const opened = seedValues(FIELDS, props, creating)
    assert.deepEqual(opened, { note: 'x', inspected_at: '2026-12-05T09:30', inspected_on: '2026-12-05' })
    assert.deepEqual(assembleProps(FIELDS, opened, new Set(), props), props) // the seconds are kept
  }
})

test('a fixed default is filled as before, on either form', () => {
  const fixedTime = field('due_at', 'datetime', { defaultValue: '2026-12-05T14:30:00Z' })
  const fixedDay = field('due_on', 'date', { defaultValue: '2026-12-05' })
  const fixedText = field('status', 'text', { defaultValue: 'open' })
  const lit = field('lit', 'boolean', { defaultValue: true })
  for (const creating of [true, false]) {
    assert.equal(seed(fixedTime, undefined, creating), '2026-12-05T09:30')
    assert.equal(seed(fixedDay, undefined, creating), '2026-12-05')
    assert.equal(seed(fixedText, undefined, creating), 'open')
    assert.equal(seed(lit, undefined, creating), true)
  }
})

// An existing record whose "now" or "today" field is required and read-only: nobody on the form can fill
// it, so it is filled as on a new record rather than leaving a record that can never be saved.
const layoutOf = (readOnly: string[], over: { hidden?: string[]; conditionallyRequired?: string[] } = {}) => ({
  readOnly: new Set(readOnly),
  hidden: new Set(over.hidden ?? []),
  conditionallyRequired: new Set(over.conditionallyRequired ?? []),
})

test('an old record: a required, read-only "now" or "today" field it lacks is filled, so the record can be saved', () => {
  const fields = [NOTE, { ...NOW, required: true }, { ...TODAY, required: true }]
  const opened = seedValues(fields, { note: 'Leaning post' }, false)
  const filled = fillWhereNoOneCan(fields, opened, layoutOf(['inspected_at', 'inspected_on']))
  assert.ok(isNow(() => filled.inspected_at))
  assert.equal(filled.inspected_on, todayISO())
  assert.equal(filled.note, 'Leaning post')
  // conditionally required counts as required
  const cond = fillWhereNoOneCan(FIELDS, seedValues(FIELDS, {}, false), layoutOf(['inspected_on'], { conditionallyRequired: ['inspected_on'] }))
  assert.equal(cond.inspected_on, todayISO())
})

test('an old record: every other empty "now" or "today" field stays empty', () => {
  const req = [NOTE, { ...NOW, required: true }, { ...TODAY, required: true }]
  const cases: [CustomField[], ReturnType<typeof layoutOf>][] = [
    [FIELDS, layoutOf(['inspected_at', 'inspected_on'])], // read-only, not required
    [req, layoutOf([])], // required, a person can fill it
    [req, layoutOf(['inspected_at', 'inspected_on'], { hidden: ['inspected_at', 'inspected_on'] })], // hidden: not sent
  ]
  for (const [fields, layout] of cases) {
    const opened = seedValues(fields, { note: 'x' }, false)
    assert.deepEqual(fillWhereNoOneCan(fields, opened, layout), opened)
  }
  // a value it already holds is never replaced, and a fixed default is never touched
  const held = { inspected_at: '2026-01-02T03:04', inspected_on: '2026-01-02', note: '' }
  const fixed = field('due', 'date', { required: true })
  assert.deepEqual(
    fillWhereNoOneCan([...req, fixed], { ...held, due: '' }, layoutOf(['inspected_at', 'inspected_on', 'due'])),
    { ...held, due: '' },
  )
})
