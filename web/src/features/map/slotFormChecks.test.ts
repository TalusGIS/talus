/// <reference types="node" />
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import type { CustomField } from '@/lib/api'

process.env.TZ = 'America/New_York'
const { fitsFormat, ruleError, tooLongToKeep } = await import('./slotFormChecks.ts')
const { assembleProps, blocksSave, fieldError, formatLeftToServer, seedValues } = await import('./slotFormValues.ts')

const field = (fieldKey: string, dataType: CustomField['dataType'], constraints: CustomField['constraints'] = null): CustomField =>
  ({ fieldKey, dataType, constraints, defaultValue: null, defaultKind: 'constant' }) as CustomField
const layout = { hidden: new Set<string>(), conditionallyRequired: new Set<string>() }

// The same cases are put to the database in api/tests/test_format_rule.py, which holds `fits` to be its answer.
interface Case { rule: string; value: string; fits: boolean; here: boolean }
const cases = JSON.parse(readFileSync(new URL('./formatCases.json', import.meta.url), 'utf-8')) as Case[]

test('a format rule is judged here only where the answer is the database’s own', () => {
  for (const c of cases) assert.equal(fitsFormat(c.rule, c.value), c.here ? c.fits : null, `${c.rule} on ${c.value}`)
})

test('a value the database takes is never refused here, and one it must judge is not called wrong', () => {
  for (const c of cases) {
    const name = field('name', 'text', { pattern: c.rule })
    assert.equal(ruleError(name, c.value), c.here && !c.fits ? 'Does not match the required format' : null, c.rule)
    assert.equal(formatLeftToServer(name, c.value, undefined), !c.here, c.rule)
  }
})

test('no rule keeps the browser busy, however long the value', () => {
  for (const c of cases) {
    for (const value of [c.value, 'a'.repeat(200) + '!', 'a '.repeat(2000) + '!', '1'.repeat(40) + '.']) {
      const began = performance.now()
      fitsFormat(c.rule, value)
      assert.ok(performance.now() - began < 1000, `${c.rule} on ${value.length} characters`)
    }
  }
})

test('the built-in formats keep their hint', () => {
  const editor = readFileSync(new URL('../catalog/CustomFieldsSection.tsx', import.meta.url), 'utf8')
  const rule = (key: string): string => {
    const found = new RegExp(`key: '${key}'.*pattern: '(.+)' \\}`).exec(editor)
    assert.ok(found, key)
    return `^(?:${found[1].replace(/\\\\/g, '\\')})$`
  }
  const each: [string, string[], string[]][] = [
    ['phone_us', ['555-123-4567'], ['555-1234', '(555) 123-4567']],
    ['zip_us', ['12345', '12345-6789'], ['1234', '12345-67']],
    ['email', ['a.person@gis.example.org', `${'a'.repeat(60)}@example.org`], ['a.person', 'a person@example.org', `${'a'.repeat(60)}@example`]],
    ['url', ['https://example.org/a?b=c'], ['example.org', 'ftp://example.org', 'https://a b']],
  ]
  for (const [key, good, bad] of each) {
    for (const v of good) assert.equal(fitsFormat(rule(key), v), true, `${key}: ${v}`)
    for (const v of bad) assert.equal(fitsFormat(rule(key), v), false, `${key}: ${v}`)
  }
})

test('a stored value nobody changed never blocks a save; the same value on a new record does', () => {
  const fields = [
    field('zip', 'text', { pattern: '^(?:\\d{5})$' }),
    field('code', 'text', { maxLength: 3 }),
    field('lanes', 'number', { max: 4 }),
    field('built', 'date', { min: '2000-01-01' }),
    field('seen', 'datetime', { min: '2026-01-01T00:00:00Z' }),
    field('note', 'text'),
  ]
  const props = { zip: 'none', code: 'ABCDE', lanes: 9, built: '1950-06-01', seen: '2020-05-05T10:20:30Z', note: 'old' }
  const values: Record<string, string | boolean> = { ...seedValues(fields, props, false), note: 'new' }
  assert.equal(blocksSave(fields, values, layout, props), false)
  for (const f of fields) assert.equal(fieldError(f, values[f.fieldKey], props), null, f.fieldKey)
  // The api checks the range and length of every value it is sent, so those are not sent at all.
  assert.deepEqual(assembleProps(fields, values, new Set(), props), { note: 'new' })
  // and once changed, or on a new record, each is held to its rule
  for (const [k, v] of Object.entries({ zip: 'nope', code: 'ABCDEF', lanes: '10', built: '1950-06-02', seen: '2020-05-05T10:21' }))
    assert.equal(blocksSave(fields, { ...values, [k]: v }, layout, props), true, k)
  for (const f of fields.slice(0, 5)) assert.notEqual(fieldError(f, values[f.fieldKey], undefined), null, f.fieldKey)
  // an emptied one is sent as empty
  assert.deepEqual(assembleProps(fields, { ...values, lanes: '' }, new Set(), props), { note: 'new', lanes: null })
})

test('an empty or missing stored value is not "unchanged" when the form filled it in', () => {
  const lanes = { ...field('lanes', 'number', { max: 4 }), defaultValue: 9 } as CustomField
  for (const props of [{}, { lanes: null }]) assert.equal(fieldError(lanes, '9', props), 'Must be at most 4')
})

test('a required field that is empty still blocks the save', () => {
  const name = { ...field('name', 'text'), required: true } as CustomField
  assert.equal(blocksSave([name], { name: '' }, layout, { name: '' }), true)
})

test('a length is counted as the database counts it', () => {
  assert.equal(ruleError(field('mark', 'text', { maxLength: 2 }), '🚰🚰'), null)
  assert.equal(ruleError(field('mark', 'text', { maxLength: 2 }), '🚰🚰a'), 'Must be at most 2 characters')
})

test('a whole number too long for a browser is refused in words, with what it would become', () => {
  for (const [typed, becomes] of [
    ['74434321010010013', '74434321010010020'],
    ['74434321010010012', '74434321010010020'],
    ['252801000000011010', '252801000000011000'],
    ['-74434321010010013', '-74434321010010020'],
    ['9007199254740993', '9007199254740992'],
    ['74434321010010013.5', '74434321010010020'],
  ]) assert.equal(tooLongToKeep(typed), `Too long to save exactly: it would become ${becomes}`)
  // what the browser sends as typed is not held up, however long
  for (const typed of ['', '0', '12.5', '9007199254740991', '10000000000000000', '74434321010010020', '1e20', '-1E+30', '0.1234567890123456789'])
    assert.equal(tooLongToKeep(typed), null, typed)
})

test('a number that long: typed it blocks the save, stored and untouched it does not and is not sent', () => {
  const fields = [field('parcel', 'number'), field('note', 'text')]
  const props = JSON.parse('{"parcel": 74434321010010013, "note": "a"}') as Record<string, unknown>
  const opened = seedValues(fields, props, false)
  assert.equal(blocksSave(fields, opened, layout, props), false)
  assert.deepEqual(assembleProps(fields, { ...opened, note: 'b' }, new Set(), props), { note: 'b' })
  assert.equal(blocksSave(fields, { ...opened, parcel: '74434321010010013' }, layout, props), true)
  assert.equal(blocksSave(fields, { parcel: '74434321010010013', note: '' }, layout, undefined), true, 'a new record')
})

// The map itself needs a browser, so this is a check of its source. A value whose format the form leaves to the
// server can be refused at any save, "Overwrite with mine" after a conflict included.
test('a refused overwrite on the map says why, in the server’s words; a fault keeps its code', () => {
  const map = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
  const overwrite = map.slice(map.indexOf('async function resolveConflict('), map.indexOf('function flashOffline('))
  assert.match(overwrite, /err\.status < 500 \? `: \$\{err\.message\}` : ` \(\$\{httpNote\(err\)\}\)`/)
  assert.match(overwrite, /setMapError\(`Save failed\$\{why\}`\)/)
})
