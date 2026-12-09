/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { isZoneName, needsTimeZone, zoneAwaited, zoneOptions, zoneQuestion } from './importTimeZone.ts'

test('the bulk refusal that asks for a zone is recognised, others are not', () => {
  assert.equal(needsTimeZone("the file's times have no time zone — choose the zone they are in (time_zone) and import again (inspected)"), true)
  assert.equal(needsTimeZone('the source declares no usable CRS — supply source_srid (EPSG) explicitly'), false)
})

test("the browser's zone is offered first, then UTC, never twice", () => {
  assert.deepEqual(zoneOptions('America/New_York'), ['America/New_York', 'UTC'])
  assert.deepEqual(zoneOptions('UTC'), ['UTC'])
})

test('a typed zone name is checked before the import starts', () => {
  assert.equal(isZoneName('America/Chicago'), true)
  assert.equal(isZoneName('UTC'), true)
  assert.equal(isZoneName('Not/AZone'), false)
  assert.equal(isZoneName(''), false)
  assert.equal(isZoneName('x'.repeat(65)), false)
})

test('the question names the columns, cut and counted past the limit', () => {
  assert.match(zoneQuestion(['inspected']), /in the column inspected don’t say/)
  assert.match(zoneQuestion(['a', 'b', 'c'], 2), /in the columns a, b and 1 more don’t/)
  assert.match(zoneQuestion([]), /^The dates and times don’t say/)
})

test('rows wait for the zone only while a named field has no zone chosen', () => {
  assert.equal(zoneAwaited(['inspected'], null), true)
  assert.equal(zoneAwaited(['inspected'], 'America/New_York'), false)
  assert.equal(zoneAwaited([], null), false)
})
