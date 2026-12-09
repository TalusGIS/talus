/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

// The zone is set before the module loads. New York is behind UTC all year and changes its clocks twice a
// year, so a conversion that ignored the zone, or daylight saving, shows here as the wrong hour or day.
process.env.TZ = 'America/New_York'
const {
  dayRange,
  formTimeToSend,
  isStoredTime,
  lastDayBefore,
  localDayOf,
  localDayStart,
  localInputToStored,
  nextDay,
  nowLocalInput,
  singleDay,
  storedToLocalInput,
} = await import('./localTime.ts')

test('a stored time is shown as the viewer’s wall time, to the minute', () => {
  // 14:30:22 UTC in December is 9:30 EST; the seconds are not shown.
  assert.equal(storedToLocalInput('2026-12-05T14:30:22Z'), '2026-12-05T09:30')
  // In July, EDT: four hours behind.
  assert.equal(storedToLocalInput('2026-07-04T14:30:00Z'), '2026-07-04T10:30')
  // Crossing midnight backwards: early UTC on the 5th is the evening of the 4th here.
  assert.equal(storedToLocalInput('2026-12-05T02:15:00Z'), '2026-12-04T21:15')
})

test('what the viewer types is stored in UTC, in the one spelling', () => {
  assert.equal(localInputToStored('2026-12-05T09:30'), '2026-12-05T14:30:00Z')
  assert.equal(localInputToStored('2026-07-04T10:30'), '2026-07-04T14:30:00Z')
  assert.equal(localInputToStored('2026-12-04T21:15'), '2026-12-05T02:15:00Z')
  // Seconds, when an input gives them, are kept.
  assert.equal(localInputToStored('2026-12-05T09:30:45'), '2026-12-05T14:30:45Z')
})

test('a round trip at the minute is exact', () => {
  for (const s of ['2026-12-05T14:30:00Z', '2026-03-08T06:59:00Z', '2026-11-01T05:30:00Z']) {
    assert.equal(localInputToStored(storedToLocalInput(s)!), s, s)
  }
  // The one exception: the second 1:30 of the autumn night shows as 01:30 and would read back as the
  // first. formTimeToSend below is what keeps it.
  assert.equal(localInputToStored(storedToLocalInput('2026-11-01T06:30:00Z')!), '2026-11-01T05:30:00Z')
})

test('a form sends a time nobody touched exactly as it was stored', () => {
  // Seconds survive an edit of another field.
  assert.equal(formTimeToSend('2026-12-05T09:30', '2026-12-05T14:30:22Z'), '2026-12-05T14:30:22Z')
  // So does the second 1:30 of the autumn night.
  assert.equal(formTimeToSend('2026-11-01T01:30', '2026-11-01T06:30:00Z'), '2026-11-01T06:30:00Z')
  // A changed value is converted.
  assert.equal(formTimeToSend('2026-12-05T09:31', '2026-12-05T14:30:22Z'), '2026-12-05T14:31:00Z')
  assert.equal(formTimeToSend('2026-12-05T09:30'), '2026-12-05T14:30:00Z')
  // Cleared is null; a stored spelling passes; an unreadable value goes as typed, for the server to refuse.
  assert.equal(formTimeToSend('', '2026-12-05T14:30:22Z'), null)
  assert.equal(formTimeToSend('2026-12-05T14:30:00Z'), '2026-12-05T14:30:00Z')
  assert.equal(formTimeToSend('soon'), 'soon')
})

test('daylight saving: the missing spring hour moves forward; the repeated autumn hour reads as the first', () => {
  // 2026-03-08 02:30 never happens in New York; it is read as 03:30 EDT = 07:30 UTC.
  assert.equal(localInputToStored('2026-03-08T02:30'), '2026-03-08T07:30:00Z')
  // 2026-11-01 01:30 happens twice; the first is EDT, 05:30 UTC.
  assert.equal(localInputToStored('2026-11-01T01:30'), '2026-11-01T05:30:00Z')
})

test('an old date and a year below 100 keep their year', () => {
  // The 1899 example: a time well before 1970.
  assert.equal(localInputToStored(storedToLocalInput('1899-01-08T15:20:00Z')!), '1899-01-08T15:20:00Z')
  // A two-digit year is not read as 19xx.
  assert.equal(storedToLocalInput('0050-06-01T12:00:00Z')?.slice(0, 4), '0050')
})

test('what is not a time is refused, not guessed', () => {
  for (const v of ['', 'tomorrow', '2026-12-05', '2026-12-05 09:30', '2026-02-30T09:30', '2026-12-05T25:00', '2026-12-05T09:60']) {
    assert.equal(localInputToStored(v), null, v)
  }
  for (const v of [null, 42, '2026-12-05', '2026-12-05T14:30:00', '2026-12-05T14:30:00.123Z', '2026-02-30T14:30:00Z']) {
    assert.equal(storedToLocalInput(v), null, String(v))
  }
  assert.equal(isStoredTime('2026-12-05T14:30:00Z'), true)
  assert.equal(isStoredTime('2026-12-05T14:30:00+00:00'), false)
})

test('now, to the minute', () => {
  assert.equal(nowLocalInput(new Date(Date.UTC(2026, 11, 5, 14, 30, 59))), '2026-12-05T09:30')
})

test('the viewer’s day as a range of instants: midnight to the next midnight', () => {
  assert.equal(localDayStart('2026-09-04'), '2026-09-04T04:00:00Z')
  assert.equal(localDayStart('2026-12-05'), '2026-12-05T05:00:00Z')
  assert.deepEqual(dayRange('2026-09-01', '2026-09-04'), {
    gte: '2026-09-01T04:00:00Z',
    lt: '2026-09-05T04:00:00Z',
  })
  // Open-ended either way.
  assert.deepEqual(dayRange('', '2026-09-04'), { lt: '2026-09-05T04:00:00Z' })
  assert.deepEqual(dayRange('2026-09-01', ''), { gte: '2026-09-01T04:00:00Z' })
  assert.deepEqual(dayRange('', ''), {})
  // A day that changes the clocks is 23 or 25 hours long, and the range follows it.
  assert.deepEqual(dayRange('2026-03-08', '2026-03-08'), { gte: '2026-03-08T05:00:00Z', lt: '2026-03-09T04:00:00Z' })
  assert.deepEqual(dayRange('2026-11-01', '2026-11-01'), { gte: '2026-11-01T04:00:00Z', lt: '2026-11-02T05:00:00Z' })
})

test('the last day of a range keeps its evening (the old bare-day bound dropped it)', () => {
  const { lt } = dayRange('2026-09-04', '2026-09-04')
  // 11 pm on the 4th in New York is 03:00 UTC on the 5th: inside the range.
  assert.ok('2026-09-05T03:00:00Z' < lt!)
  assert.ok('2026-09-05T04:00:00Z' >= lt!)
})

test('reading a saved range back as the viewer’s days', () => {
  assert.equal(localDayOf('2026-09-01T04:00:00Z'), '2026-09-01')
  assert.equal(lastDayBefore('2026-09-05T04:00:00Z'), '2026-09-04')
  // Filters saved before this change hold bare days; they read back as themselves.
  assert.equal(localDayOf('2026-09-01'), '2026-09-01')
  assert.equal(lastDayBefore('2026-09-04'), '2026-09-04')
  assert.equal(localDayOf('junk'), null)
  assert.equal(singleDay('2026-09-04T04:00:00Z', '2026-09-05T04:00:00Z'), '2026-09-04')
  assert.equal(singleDay('2026-11-01T04:00:00Z', '2026-11-02T05:00:00Z'), '2026-11-01')
  assert.equal(singleDay('2026-09-04T04:00:00Z', '2026-09-06T04:00:00Z'), null)
  assert.equal(singleDay('2026-09-04T05:00:00Z', '2026-09-05T05:00:00Z'), null)
})

test('calendar arithmetic across a month, a year and a leap day', () => {
  assert.equal(nextDay('2026-09-30'), '2026-10-01')
  assert.equal(nextDay('2026-12-31'), '2027-01-01')
  assert.equal(nextDay('2028-02-28'), '2028-02-29')
  assert.equal(nextDay('bad'), null)
})
