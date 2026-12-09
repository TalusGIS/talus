/**
 * The viewer's wall clock <-> the stored time, for a date-and-time field.
 *
 * A date-and-time value is stored in one spelling, `YYYY-MM-DDTHH:MM:SSZ`: UTC, to the second. People
 * read and type times in their own browser's zone, so every input converts here, once, in both
 * directions. Nothing else in the portal should do its own time-zone arithmetic.
 *
 * The browser's own date arithmetic does the zone work, which settles the two daylight-saving cases
 * the way people expect: a wall time that happens twice (the autumn hour) is read as the first; one
 * that never happens (the spring hour) moves forward by the gap.
 *
 * No imports, so the unit tests can run it under plain node in any zone.
 */

/** `YYYY-MM-DD`, a calendar day. */
const DAY = /^(\d{4})-(\d{2})-(\d{2})$/
/** What a `datetime-local` input gives and takes: `YYYY-MM-DDTHH:MM`, seconds optional. */
const LOCAL = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/
/** The stored spelling. */
const STORED = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$/

const pad2 = (n: number): string => String(n).padStart(2, '0')
const pad4 = (n: number): string => String(n).padStart(4, '0')

/** Is `value` in the stored spelling? (Shape only; the server proves it is a real instant.) */
export function isStoredTime(value: unknown): value is string {
  return typeof value === 'string' && STORED.test(value)
}

/** A stored time as a Date, or null. Built with setUTCFullYear so a year below 100 is not read as 19xx. */
function storedToDate(stored: string): Date | null {
  const m = STORED.exec(stored)
  if (!m) return null
  const [y, mo, d, h, mi, s] = m.slice(1).map(Number)
  const t = new Date(0)
  t.setUTCFullYear(y, mo - 1, d)
  t.setUTCHours(h, mi, s, 0)
  // Refuse a value the calendar rolled over (2026-02-30 becoming March 2).
  if (t.getUTCFullYear() !== y || t.getUTCMonth() !== mo - 1 || t.getUTCDate() !== d) return null
  if (t.getUTCHours() !== h || t.getUTCMinutes() !== mi || t.getUTCSeconds() !== s) return null
  return t
}

/** A Date as the stored spelling, or null outside the years 0001 to 9999 the server accepts. */
function dateToStored(t: Date): string | null {
  if (Number.isNaN(t.getTime())) return null
  const y = t.getUTCFullYear()
  if (y < 1 || y > 9999) return null
  return (
    `${pad4(y)}-${pad2(t.getUTCMonth() + 1)}-${pad2(t.getUTCDate())}` +
    `T${pad2(t.getUTCHours())}:${pad2(t.getUTCMinutes())}:${pad2(t.getUTCSeconds())}Z`
  )
}

/** The viewer's local wall time of a Date, `YYYY-MM-DDTHH:MM` (to the minute: the form works to the minute). */
function dateToLocalInput(t: Date): string {
  return (
    `${pad4(t.getFullYear())}-${pad2(t.getMonth() + 1)}-${pad2(t.getDate())}` +
    `T${pad2(t.getHours())}:${pad2(t.getMinutes())}`
  )
}

/** The viewer's local calendar day of a Date. */
function dateToLocalDay(t: Date): string {
  return `${pad4(t.getFullYear())}-${pad2(t.getMonth() + 1)}-${pad2(t.getDate())}`
}

/** A local wall time as a Date. setFullYear keeps years below 100 as written. Null when a part is out of
 *  range (the browser would otherwise roll 25:00 into the next day). */
function localPartsToDate(y: number, mo: number, d: number, h: number, mi: number, s: number): Date | null {
  if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59 || s > 59) return null
  const t = new Date(2000, 0, 1, 12, 0, 0, 0)
  t.setFullYear(y, mo - 1, d)
  if (t.getFullYear() !== y || t.getMonth() !== mo - 1 || t.getDate() !== d) return null
  t.setHours(h, mi, s, 0)
  return Number.isNaN(t.getTime()) ? null : t
}

/** A stored time -> the value a `datetime-local` input shows, in the viewer's zone, to the minute.
 *  Null for anything that is not the stored spelling. */
export function storedToLocalInput(stored: unknown): string | null {
  if (typeof stored !== 'string') return null
  const t = storedToDate(stored)
  return t ? dateToLocalInput(t) : null
}

/** What a `datetime-local` input gave (the viewer's wall time) -> the stored spelling in UTC. Null when it
 *  is not a wall time the calendar has. */
export function localInputToStored(local: string): string | null {
  const m = LOCAL.exec(local)
  if (!m) return null
  const [y, mo, d, h, mi] = m.slice(1, 6).map(Number)
  const t = localPartsToDate(y, mo, d, h, mi, m[6] === undefined ? 0 : Number(m[6]))
  return t ? dateToStored(t) : null
}

/**
 * What a form sends for a date-and-time input: the stored value it started from, when the input still
 * shows that value, else the input converted. So saving a record never changes a time nobody touched:
 * not a time with seconds (the input shows minutes), and not one in the repeated autumn hour (the input
 * cannot say which of the two it means). A value that is already in the stored spelling passes through.
 * Null for an empty input; the input itself, unchanged, when it cannot be read, so the server's
 * refusal names it.
 */
export function formTimeToSend(input: string, original?: unknown): string | null {
  if (input === '') return null
  if (isStoredTime(original) && storedToLocalInput(original) === input) return original
  if (isStoredTime(input)) return input
  return localInputToStored(input) ?? input
}

/** The current time as a `datetime-local` value, to the minute (a form's "now" default). */
export function nowLocalInput(now: Date = new Date()): string {
  return dateToLocalInput(now)
}

/** The instant the viewer's day begins (their local midnight), in the stored spelling. */
export function localDayStart(day: string): string | null {
  const m = DAY.exec(day)
  if (!m) return null
  const t = localPartsToDate(Number(m[1]), Number(m[2]), Number(m[3]), 0, 0, 0)
  return t ? dateToStored(t) : null
}

/** The calendar day after `day` (pure calendar arithmetic, no zone). */
export function nextDay(day: string): string | null {
  const m = DAY.exec(day)
  if (!m) return null
  const t = new Date(0)
  t.setUTCFullYear(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + 1)
  return `${pad4(t.getUTCFullYear())}-${pad2(t.getUTCMonth() + 1)}-${pad2(t.getUTCDate())}`
}

/** The viewer's calendar day an instant falls on. A plain day comes back as itself. */
export function localDayOf(value: string): string | null {
  if (DAY.test(value)) return value
  const t = storedToDate(value)
  return t ? dateToLocalDay(t) : null
}

/** The viewer's last whole day before an instant: the day an exclusive upper bound ends. A plain day
 *  comes back as itself (an older inclusive "on or before" day). */
export function lastDayBefore(value: string): string | null {
  if (DAY.test(value)) return value
  const t = storedToDate(value)
  return t ? dateToLocalDay(new Date(t.getTime() - 1000)) : null
}

/**
 * The viewer's days -> a range of instants for a time column's filter: from the midnight that starts
 * `from` (inclusive) to the midnight after `to` (exclusive). So "on or before 4 September" keeps every
 * time on the 4th, which comparing with a bare day (read by the database as that day's first second)
 * would drop.
 */
export function dayRange(from: string, to: string): { gte?: string; lt?: string } {
  const out: { gte?: string; lt?: string } = {}
  if (from) {
    const s = localDayStart(from)
    if (s) out.gte = s
  }
  if (to) {
    const after = nextDay(to)
    const s = after ? localDayStart(after) : null
    if (s) out.lt = s
  }
  return out
}

/** Is [gte, lt) exactly one of the viewer's days? Returns that day, or null. */
export function singleDay(gte: string, lt: string): string | null {
  const day = localDayOf(gte)
  if (!day || localDayStart(day) !== gte) return null
  const after = nextDay(day)
  return after && localDayStart(after) === lt ? day : null
}
