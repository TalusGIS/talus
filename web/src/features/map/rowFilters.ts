/**
 * A layer's rows, judged on the device: the map's attribute filter, and the inbox's conditions.
 *
 * The map filter is the same `field:op:value` grammar the feature and tile doors apply in SQL. The field
 * app applies it here, to rows it already holds (a pack), so a crew sees on the phone what the map's
 * author filtered in the portal. One file of cases (`rowFilterCases.json`) runs against this module and
 * against the server's own filter in PostgreSQL, so the two cannot drift apart unnoticed.
 *
 * What the server does, and so what this does:
 * - text operators (`eq`, `ne`, `in`, `ilike`) compare the value as stored text; an empty (null) value
 *   matches none of them, `ne` included;
 * - on an owner-defined date-and-time field, `eq`, `ne` and `in` compare instants instead, since one
 *   instant has many spellings; a value that is not a time matches no row here (the server refuses it);
 * - `ilike` is "contains, ignoring case", and `%` and `_` in the value are wildcards, as in SQL;
 * - range operators (`gte`, `lte`, `gt`, `lt`) compare by the field's type: numbers as numbers, days as
 *   days, times as instants (a time with no zone is read as UTC, as the database's session reads it),
 *   text in English collation order;
 * - an operator this module does not know matches nothing.
 * Known difference: a stored number written with trailing zeros (`12.0`) is text `12.0` to the server
 * and `12` here, which matters only to `eq`/`in` on a number field.
 *
 * Neither the filter nor an inbox is a permission: the rows are already on the device.
 */
import type { FilterCondition, FormInbox, InboxCondition } from '@/lib/api'

export type ValueType = 'text' | 'number' | 'date' | 'datetime' | 'boolean' | 'coded'

/** A row as the field app holds it: system columns at the top level, owner-defined values under `props`
 *  (a pack also flattens them to the top level, where a system column wins a name clash). */
export type Row = Record<string, unknown> & { props?: Record<string, unknown> | null }

/** System columns a filter may name, by type; any other system column compares as text. */
const SYSTEM_TYPES: Record<string, ValueType> = {
  objectid: 'number',
  created_at: 'datetime',
  updated_at: 'datetime',
}

/** The owner-defined fields' types, by key: what tells an owner field from a system column. */
export type OwnerTypes = Record<string, ValueType>

function valueOf(row: Row, field: string, owner: OwnerTypes): { v: unknown; type: ValueType } {
  if (field in owner) {
    const props = row.props && typeof row.props === 'object' ? row.props : {}
    return { v: props[field], type: owner[field] }
  }
  return { v: row[field], type: SYSTEM_TYPES[field] ?? 'text' }
}

/** The value as the database's `->>` / `::text` gives it; null for an empty value. */
function textOf(v: unknown): string | null {
  if (v === null || v === undefined) return null
  if (typeof v === 'string') return v
  if (typeof v === 'number' || typeof v === 'boolean') return String(v)
  return JSON.stringify(v)
}

const DAY_RE = /^(\d{4}-\d{2}-\d{2})/
const ZONE_RE = /(Z|[+-]\d{2}(:?\d{2})?)$/i

/** An instant in milliseconds, or null. A day alone is its UTC midnight; a time with no zone is UTC. */
export function instantOf(s: string): number | null {
  const t = s.trim()
  if (/^\d{4}-\d{2}-\d{2}$/.test(t)) return Date.parse(`${t}T00:00:00Z`)
  if (!DAY_RE.test(t)) return null
  // PostgreSQL writes an offset as `+00` or `+0530`; JavaScript reads only `+00:00` and `+05:30`
  const iso = t.replace(' ', 'T').replace(/([+-]\d{2})(\d{2})?$/, (_m, h: string, mm: string | undefined) => `${h}:${mm ?? '00'}`)
  const ms = Date.parse(ZONE_RE.test(iso) ? iso : `${iso}Z`)
  return Number.isNaN(ms) ? null : ms
}

const collator = new Intl.Collator('en-US')

/** -1, 0 or 1 comparing a stored value with a filter value by the field's type; null when either side
 *  cannot be read as that type (the server's cast would fail; here the row simply does not match). */
function compare(text: string, value: string, type: ValueType): number | null {
  if (type === 'number') {
    const a = Number(text)
    const b = Number(value)
    if (text.trim() === '' || value.trim() === '' || Number.isNaN(a) || Number.isNaN(b)) return null
    return a < b ? -1 : a > b ? 1 : 0
  }
  if (type === 'date') {
    const a = DAY_RE.exec(text)?.[1]
    const b = DAY_RE.exec(value)?.[1]
    if (!a || !b) return null
    return a < b ? -1 : a > b ? 1 : 0
  }
  if (type === 'datetime') {
    const a = instantOf(text)
    const b = instantOf(value)
    if (a === null || b === null) return null
    return a < b ? -1 : a > b ? 1 : 0
  }
  return Math.sign(collator.compare(text, value))
}

/** SQL LIKE as a regular expression: `%` any run, `_` any one character, everything else literal. */
function likeRegExp(pattern: string): RegExp {
  let src = ''
  for (const ch of pattern) {
    if (ch === '%') src += '.*'
    else if (ch === '_') src += '.'
    else src += ch.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')
  }
  return new RegExp(`^${src}$`, 'is')
}

/** Does one row pass one map-filter condition? */
export function passesFilter(cond: FilterCondition, row: Row, owner: OwnerTypes): boolean {
  const { v, type } = valueOf(row, cond.field, owner)
  const text = textOf(v)
  if (text === null) return false
  const value = String(cond.value ?? '')
  // a system time column (created_at) is still compared as its text, as the server compares it
  const asTime = type === 'datetime' && cond.field in owner
  switch (cond.op as string) {
    case 'eq':
      return asTime ? compare(text, value, type) === 0 : text === value
    case 'ne': {
      if (!asTime) return text !== value
      const c = compare(text, value, type)
      return c !== null && c !== 0
    }
    case 'in':
      return asTime ? value.split(',').some((v) => compare(text, v, type) === 0) : value.split(',').includes(text)
    case 'ilike':
      return likeRegExp(`%${value}%`).test(text)
    case 'gte':
    case 'lte':
    case 'gt':
    case 'lt': {
      const c = compare(text, value, type)
      if (c === null) return false
      return cond.op === 'gte' ? c >= 0 : cond.op === 'lte' ? c <= 0 : (cond.op as string) === 'gt' ? c > 0 : c < 0
    }
    default:
      return false
  }
}

/** Does one row pass every condition of a layer's map filter? No filter passes everything. */
export function passesFilters(conds: readonly FilterCondition[] | null | undefined, row: Row, owner: OwnerTypes): boolean {
  if (!conds || conds.length === 0) return true
  return conds.every((c) => passesFilter(c, row, owner))
}

/** A username as "me" compares it: without surrounding spaces, ignoring case. */
export function normaliseUser(s: string): string {
  return s.trim().toLowerCase()
}

/** Does one row pass one inbox condition? The form operators mean what they mean in a form rule; `me`
 *  means the field holds `me`. With no `me` known (nobody signed in on this device yet), `me` matches
 *  nothing. */
export function passesInboxCondition(cond: InboxCondition, row: Row, me: string): boolean {
  const props = row.props && typeof row.props === 'object' ? row.props : {}
  const v = props[cond.field]
  if ('me' in cond) {
    const who = normaliseUser(me)
    return who !== '' && typeof v === 'string' && normaliseUser(v) === who
  }
  if ('eq' in cond) {
    if (typeof cond.eq === 'boolean') return (v === true) === cond.eq
    return v !== null && v !== undefined && typeof v !== 'boolean' && String(v) === cond.eq
  }
  if ('in' in cond) return typeof v === 'string' && v !== '' && cond.in.includes(v)
  const empty = v === null || v === undefined || v === '' || v === false
  return 'isEmpty' in cond ? empty : !empty
}

export function inInbox(box: FormInbox, row: Row, me: string): boolean {
  return box.where.every((c) => passesInboxCondition(c, row, me))
}

/** The inbox's rows in its order: by its sort field (empty values last whichever way), then by object
 *  id so the order is stable. */
export function sortInbox<T extends Row>(rows: T[], box: FormInbox, owner: OwnerTypes): T[] {
  const sort = box.sort
  const objectid = (r: Row): number => (typeof r.objectid === 'number' ? r.objectid : Number(r.objectid ?? 0) || 0)
  const out = [...rows]
  out.sort((a, b) => {
    if (sort) {
      const ta = textOf(valueOf(a, sort.field, owner).v)
      const tb = textOf(valueOf(b, sort.field, owner).v)
      const ea = ta === null || ta === ''
      const eb = tb === null || tb === ''
      if (ea !== eb) return ea ? 1 : -1
      if (!ea && !eb) {
        const type = owner[sort.field] ?? SYSTEM_TYPES[sort.field] ?? 'text'
        const c = compare(ta as string, tb as string, type) ?? collator.compare(ta as string, tb as string)
        if (c !== 0) return sort.dir === 'desc' ? -c : c
      }
    }
    return objectid(a) - objectid(b)
  })
  return out
}

/** Is a day or time value before today (a day) or now (a time)? For marking a past due date. */
export function isPast(v: unknown, type: ValueType | undefined, now: Date = new Date()): boolean {
  const text = textOf(v)
  if (!text) return false
  if (type === 'date') {
    const p = (n: number): string => String(n).padStart(2, '0')
    const today = `${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}`
    const day = DAY_RE.exec(text)?.[1]
    return !!day && day < today
  }
  if (type === 'datetime') {
    const at = instantOf(text)
    return at !== null && at < now.getTime()
  }
  return false
}

/** The owner fields' types from a layer's field list. */
export function ownerTypesOf(fields: readonly { fieldKey: string; dataType: string }[]): OwnerTypes {
  const out: OwnerTypes = {}
  for (const f of fields) out[f.fieldKey] = f.dataType as ValueType
  return out
}

/** The features a map filter leaves showing. With no filter, the collection itself (no copy). */
export function featuresPassing(
  fc: GeoJSON.FeatureCollection,
  filters: readonly FilterCondition[] | null | undefined,
  owner: OwnerTypes,
): GeoJSON.FeatureCollection {
  if (!filters || filters.length === 0) return fc
  return { type: 'FeatureCollection', features: fc.features.filter((f) => passesFilters(filters, (f.properties ?? {}) as Row, owner)) }
}
