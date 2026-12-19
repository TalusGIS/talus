/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  buildWebSchedule,
  cardBadge,
  DEFAULT_SCHEDULE_FORM,
  isLive,
  pauseReason,
  refreshedWhen,
  refusalHelp,
  scheduleFormFrom,
  scheduleZone,
  webRunSummary,
  webScheduleLabel,
} from './webSourceText.ts'

const ZONE = 'America/Chicago'

function run(over: Record<string, unknown>) {
  return {
    id: 'r', sourceId: 's', status: 'completed', trigger: 'manual', totalRows: null, processedRows: 0, insertedRows: 0,
    updatedRows: 0, deletedRows: 0, unchangedRows: 0, failedRows: 0, errorSample: [], error: null, bytesFetched: 0,
    pagesFetched: 0, createdAt: null, startedAt: null, finishedAt: null, ...over,
  } as Parameters<typeof webRunSummary>[0]
}

test('a new source starts on nightly at 02:00, in the zone given', () => {
  assert.deepEqual(buildWebSchedule(DEFAULT_SCHEDULE_FORM, ZONE), { kind: 'nightly', hour: 2, minutes: null, timezone: ZONE })
})

test('an interval is whole hours, one at least, sent as minutes', () => {
  assert.deepEqual(buildWebSchedule({ kind: 'interval', hour: '2', hours: '6' }, ZONE), { kind: 'interval', hour: null, minutes: 360, timezone: ZONE })
  assert.deepEqual(buildWebSchedule({ kind: 'interval', hour: '2', hours: '1' }, ZONE)?.minutes, 60)
  for (const hours of ['0', '0.5', '-1', '', 'six', '1e9']) {
    assert.equal(buildWebSchedule({ kind: 'interval', hour: '2', hours }, ZONE), null, hours)
  }
})

test('an hour that is not an hour of the day is not a schedule', () => {
  for (const hour of ['24', '-1', '', '2.5', 'two']) {
    assert.equal(buildWebSchedule({ kind: 'nightly', hour, hours: '6' }, ZONE), null, hour)
  }
  assert.equal(buildWebSchedule({ kind: 'nightly', hour: '0', hours: '6' }, ZONE)?.hour, 0)
  assert.equal(buildWebSchedule({ kind: 'nightly', hour: '23', hours: '6' }, ZONE)?.hour, 23)
})

test('by hand ignores whatever else was typed, and names no time zone', () => {
  assert.deepEqual(buildWebSchedule({ kind: 'manual', hour: 'x', hours: 'y' }, ZONE), { kind: 'manual', hour: null, minutes: null })
  assert.deepEqual(buildWebSchedule({ kind: 'manual', hour: '2', hours: '6' }, 'Etc/Unknown'), { kind: 'manual', hour: null, minutes: null })
})

test('an interval stops at 31 days', () => {
  assert.equal(buildWebSchedule({ kind: 'interval', hour: '2', hours: '744' }, ZONE)?.minutes, 44640)
  assert.equal(buildWebSchedule({ kind: 'interval', hour: '2', hours: '745' }, ZONE), null)
})

test('a saved schedule fills the form it is changed in', () => {
  assert.deepEqual(scheduleFormFrom({ kind: 'interval', hour: null, minutes: 180 }), { kind: 'interval', hour: '2', hours: '3' })
  assert.deepEqual(scheduleFormFrom({ kind: 'nightly', hour: 5, minutes: null }), { kind: 'nightly', hour: '5', hours: '6' })
  assert.deepEqual(scheduleFormFrom({ kind: 'manual', hour: null, minutes: null }), { kind: 'manual', hour: '2', hours: '6' })
  // An interval that is not whole hours (set through the API) is shown as the nearest whole number of hours.
  assert.deepEqual(scheduleFormFrom({ kind: 'interval', hour: null, minutes: 90 }), { kind: 'interval', hour: '2', hours: '2' })
})

test('giving a paused source a schedule never changes the zone its own times are read in', () => {
  const schedule = { kind: 'manual' as const, hour: null, minutes: null, timezone: ZONE }
  const other = 'America/New_York'
  assert.equal(scheduleZone({ paused: true, timesReadInZone: true, schedule }, other), ZONE)
  assert.equal(buildWebSchedule(DEFAULT_SCHEDULE_FORM, scheduleZone({ paused: true, timesReadInZone: true, schedule }, other))?.timezone, ZONE)
  // With no such times the zone is only the clock the hour is on, and that is the new owner's.
  assert.equal(scheduleZone({ paused: true, timesReadInZone: false, schedule }, other), other)
  assert.equal(scheduleZone({ paused: false, timesReadInZone: false, schedule }, other), ZONE)
  assert.equal(scheduleZone({ paused: false, timesReadInZone: true, schedule }, other), ZONE)
  assert.equal(scheduleZone({ paused: false, timesReadInZone: false, schedule: { ...schedule, timezone: undefined } }, other), other)
})

test('a schedule is said in words, with the zone its hour is in', () => {
  assert.equal(webScheduleLabel({ kind: 'nightly', hour: 2, minutes: null, timezone: ZONE }), 'nightly at 02:00 (America/Chicago)')
  assert.equal(webScheduleLabel({ kind: 'interval', hour: null, minutes: 360 }), 'every 6 h')
  assert.equal(webScheduleLabel({ kind: 'interval', hour: null, minutes: 90 }), 'every 90 min')
  assert.equal(webScheduleLabel({ kind: 'manual', hour: null, minutes: null }), 'only when you press Refresh now')
})

test('a pause is told from a failure, and its reason loses the marker', () => {
  assert.equal(pauseReason({ paused: true, lastError: 'paused: the layer changed owner on 2026-12-04' }), 'The layer changed owner on 2026-12-04')
  assert.equal(pauseReason({ paused: false, lastError: 'the source answered 503' }), null)
  assert.equal(pauseReason({ paused: true, lastError: null }), null)
  assert.equal(pauseReason({ paused: true, lastError: 'owner disabled on 2026-12-04' }), 'Owner disabled on 2026-12-04')
})

test('a run is summed up by what it changed', () => {
  assert.equal(webRunSummary(null), 'never refreshed')
  assert.equal(webRunSummary(run({ insertedRows: 12, updatedRows: 3, unchangedRows: 4797 })), '12 added, 3 changed, 4,797 unchanged')
  assert.equal(webRunSummary(run({})), 'nothing to copy')
  assert.equal(webRunSummary(run({ status: 'running', processedRows: 2000, totalRows: 4812 })), 'refreshing: 2,000 of 4,812 features')
  assert.equal(webRunSummary(run({ status: 'failed', error: 'the source answered 503' })), 'failed: the source answered 503')
  assert.equal(webRunSummary(run({ status: 'canceled' })), 'stopped; the last good copy is kept')
  assert.equal(webRunSummary(run({ status: 'pending' })), 'waiting to start')
  assert.equal(webRunSummary(run({ status: 'failed', error: null })), 'failed: no reason was recorded')
  assert.equal(webRunSummary(run({ status: 'running', processedRows: 10, totalRows: null })), 'refreshing: 10 features')
})

test('a run is live only while it waits or runs', () => {
  assert.equal(isLive(null), false)
  assert.equal(isLive(run({ status: 'pending' })), true)
  assert.equal(isLive(run({ status: 'running' })), true)
  assert.equal(isLive(run({ status: 'completed' })), false)
})

test('a refusal names the next step where there is one, and is the server’s sentence otherwise', () => {
  assert.match(refusalHelp('inside_not_approved', 'x'), /administrator has to approve its host/)
  assert.match(refusalHelp('sign_in_required', 'x'), /only public addresses/)
  assert.match(refusalHelp('switched_off', 'x'), /switched off/)
  assert.match(refusalHelp('scheme_not_https', 'x'), /https:\/\//)
  assert.match(refusalHelp('not_a_publisher', 'x'), /publisher role/)
  assert.match(refusalHelp('paused_meanwhile', 'x'), /paused a moment ago/)
  assert.equal(refusalHelp('address_denied', 'that address cannot be a source'), 'That address cannot be a source.')
  assert.equal(refusalHelp(null, 'Already a sentence.'), 'Already a sentence.')
})

// Some runtimes put a narrow no-break space before AM and PM; which one is not what is tested here.
const plain = (text: string): string => text.replace(/[\u202f\u00a0]/g, ' ')

test('a refresh is dated the way a person says it', () => {
  const now = new Date(2026, 11, 4, 9, 30)
  assert.equal(plain(refreshedWhen(new Date(2026, 11, 4, 2, 0).toISOString(), now, 'en-US')), 'today, 2:00 AM')
  assert.equal(plain(refreshedWhen(new Date(2026, 11, 3, 23, 59).toISOString(), now, 'en-US')), 'yesterday, 11:59 PM')
  assert.equal(plain(refreshedWhen(new Date(2026, 10, 28, 2, 0).toISOString(), now, 'en-US')), 'Nov 28, 2:00 AM')
  // Across a year's end it is still "yesterday"; a time ahead of the clock is dated, not called today.
  assert.equal(plain(refreshedWhen(new Date(2026, 11, 31, 23, 0).toISOString(), new Date(2027, 0, 1, 8, 0), 'en-US')), 'yesterday, 11:00 PM')
  assert.equal(plain(refreshedWhen(new Date(2026, 11, 5, 2, 0).toISOString(), now, 'en-US')), 'Dec 5, 2:00 AM')
})

test('a card says paused or failing before it says when', () => {
  const ok = { paused: false, staleSince: null, lastSuccessAt: new Date(2026, 11, 4, 2, 0).toISOString() }
  assert.equal(cardBadge(ok, new Date(2026, 11, 4, 9, 0)).tone, 'ok')
  assert.match(cardBadge(ok, new Date(2026, 11, 4, 9, 0)).text, /^Refreshed today, /)
  assert.deepEqual(cardBadge({ ...ok, staleSince: '2026-12-04T03:00:00Z' }), { text: 'Refresh failing', tone: 'warn' })
  assert.deepEqual(cardBadge({ ...ok, paused: true, staleSince: '2026-12-04T03:00:00Z' }), { text: 'Refresh paused', tone: 'warn' })
  assert.deepEqual(cardBadge({ paused: false, staleSince: null, lastSuccessAt: null }), { text: 'Kept up to date', tone: 'ok' })
})
