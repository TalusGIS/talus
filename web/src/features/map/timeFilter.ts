/**
 * The map filter's rows for a column that holds instants (a date-and-time field, created_at, updated_at).
 *
 * People pick days; the column holds instants. So a row works in the viewer's days and is saved as the
 * range of instants those days cover, from the midnight that starts the first day (`gte`) to the
 * midnight after the last (`lt`). Saved that way, the filter means the same rows for everyone who opens
 * the map and for the server, which has no viewer's zone of its own.
 *
 * Pure, and imported with its extension, so `node --test` can load it as the app does.
 */
import { dayRange, isStoredTime, lastDayBefore, localDayOf, singleDay } from '../../lib/localTime.ts'

/** A saved condition, as the map stores it. */
export interface Cond {
  field: string
  op: string
  value: string
}

/** One editing row before the panel gives it a key. `value2` is the upper day of "between". */
export interface RowDraft {
  field: string
  op: string
  value: string
  value2: string
}

/** The operators a time column offers. "is" and "is not" are not among them: a day cannot equal an instant. */
export const TIME_OPS: { op: string; label: string }[] = [
  { op: 'on', label: 'is on' },
  { op: 'between', label: 'is between' },
  { op: 'gte', label: 'is on or after' },
  { op: 'lte', label: 'is on or before' },
]

/** Is this saved condition one of a time column's bounds? Told by its value: only those hold an instant. */
function isTimeBound(c: Cond): boolean {
  return (c.op === 'gte' || c.op === 'lt') && isStoredTime(c.value)
}

/**
 * Saved conditions -> editing rows. A time column's bounds come back as the viewer's days; a `gte`/`lt`
 * pair spanning exactly one day comes back as one "is on" row. Every other condition is one row, as saved.
 */
export function rowsFromSaved(conds: Cond[]): RowDraft[] {
  const rows: RowDraft[] = []
  const used = new Set<number>()
  conds.forEach((c, i) => {
    if (used.has(i)) return
    if (!isTimeBound(c)) {
      rows.push({ field: c.field, op: c.op, value: c.value, value2: '' })
      return
    }
    if (c.op === 'gte') {
      const j = conds.findIndex((d, k) => k > i && !used.has(k) && d.field === c.field && d.op === 'lt' && isTimeBound(d))
      const day = j >= 0 ? singleDay(c.value, conds[j].value) : null
      if (day !== null) {
        used.add(j)
        rows.push({ field: c.field, op: 'on', value: day, value2: '' })
        return
      }
      rows.push({ field: c.field, op: 'gte', value: localDayOf(c.value) ?? c.value, value2: '' })
      return
    }
    // `lt`: the midnight after the last day, read back as "on or before" that day.
    rows.push({ field: c.field, op: 'lte', value: lastDayBefore(c.value) ?? c.value, value2: '' })
  })
  return rows
}

/** A day-valued row that saved as a bare day before (an `eq` on created_at) reads as "is on" that day. */
export function normaliseTimeRow(row: RowDraft): RowDraft {
  return row.op === 'eq' ? { ...row, op: 'on' } : row
}

/**
 * One time column's editing row -> the conditions to save: the viewer's days as instants. Empty when the
 * row has no usable day. A value that is not a day (an older saved filter) is kept as it was.
 */
export function timeConditions(row: RowDraft): Cond[] {
  const v = row.value.trim()
  const v2 = row.value2.trim()
  const range =
    row.op === 'on'
      ? v ? dayRange(v, v) : {}
      : row.op === 'between'
        ? dayRange(v, v2)
        : row.op === 'gte'
          ? dayRange(v, '')
          : row.op === 'lte'
            ? dayRange('', v)
            : null
  if (range === null) return v ? [{ field: row.field, op: row.op, value: v }] : []
  const out: Cond[] = []
  if (range.gte) out.push({ field: row.field, op: 'gte', value: range.gte })
  if (range.lt) out.push({ field: row.field, op: 'lt', value: range.lt })
  return out
}
