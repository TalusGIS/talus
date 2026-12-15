/**
 * Calculated fields, previewed in the form (the desk form and Talus Field) while the crew types.
 *
 * The server computes every calculated field on save, at every door, and its value is the one kept: this is a
 * preview. It mirrors the database's operations one for one (each a fixed, named operation over fields of the
 * same record; nothing evaluated as an expression), and one file of cases (`calcCases.json`) runs against both,
 * so the preview and the saved value cannot drift apart unnoticed.
 *
 * What the database does, and so what this does: an empty input gives an empty result (a sum adds what is filled);
 * numbers are decimals, so 0.1 + 0.2 is 0.3 and a result keeps no trailing zeros; rounding is half away from zero;
 * dates are whole days, with no time zone; 'always' replaces what was typed, 'on_create' fills an empty field when a
 * record is created. A point's location in the layer's own coordinate system is the server's alone (the phone has
 * no projection library): the preview leaves it as it is.
 *
 * Five operations are the server's alone, because they read what the record does not hold: a value from another
 * layer by key, from the polygon the record sits in, from the nearest feature, a running number, and the time a
 * field became a value. The preview never computes them; the forms say they are filled in when the record is saved.
 */
import type { CustomField } from '@/lib/api'

export type CalcOp =
  | 'copy' | 'join' | 'value_map' | 'range' | 'sum' | 'difference' | 'product' | 'times' | 'round'
  | 'point_x' | 'point_y' | 'days_between' | 'add_days'
  | 'lookup' | 'in_polygon' | 'nearest' | 'number' | 'stamp'

/** The operations only the server can make (another layer, a counter, the record as it was). */
export const SERVER_ONLY_OPS: ReadonlySet<CalcOp> = new Set<CalcOp>(['lookup', 'in_polygon', 'nearest', 'number', 'stamp'])

export interface Calc {
  op: CalcOp
  field?: string
  fields?: string[]
  sep?: string
  map?: Record<string, unknown>
  otherwise?: unknown
  ranges?: { upTo: number; value: unknown }[]
  by?: number
  places?: number
  crs?: 'wgs84' | 'layer'
  days?: number
  layer?: string
  layerKey?: string
  key?: string
  take?: string
  within?: number
  prefix?: string
  start?: number
  width?: number
  value?: string
}

export type CalcMode = 'always' | 'on_create'

/** The part of a field this module reads. */
export type CalcField = Pick<CustomField, 'fieldKey' | 'dataType'> & { calc?: Calc | null; calcMode?: CalcMode | null }

export function inputsOf(calc: Calc | null | undefined): string[] {
  if (!calc) return []
  if (calc.op === 'lookup') return typeof calc.key === 'string' ? [calc.key] : []
  if (calc.op === 'in_polygon' || calc.op === 'nearest' || calc.op === 'number') return []
  if (Array.isArray(calc.fields)) return calc.fields
  return typeof calc.field === 'string' ? [calc.field] : []
}

/** The calculated fields in the order they run: one that reads another's result runs after it. */
export function calcOrder<T extends CalcField>(fields: readonly T[]): T[] {
  const calculated = fields.filter((f) => f.calc)
  const byKey = new Map(calculated.map((f) => [f.fieldKey, f]))
  const rank = new Map<string, number>()
  const visit = (f: T, seen: Set<string>): number => {
    const known = rank.get(f.fieldKey)
    if (known !== undefined) return known
    if (seen.has(f.fieldKey)) return 1 // a loop cannot be stored (the server refuses it); do not hang on one
    seen.add(f.fieldKey)
    let r = 1
    for (const k of inputsOf(f.calc)) {
      const dep = byKey.get(k)
      if (dep) r = Math.max(r, visit(dep, seen) + 1)
    }
    rank.set(f.fieldKey, r)
    return r
  }
  for (const f of calculated) visit(f, new Set())
  return [...calculated].sort((a, b) => (rank.get(a.fieldKey)! - rank.get(b.fieldKey)!) || (a.fieldKey < b.fieldKey ? -1 : 1))
}

const isEmpty = (v: unknown): boolean => v === null || v === undefined || (typeof v === 'string' && v === '')

/** A value as text, as the database's join and lookup read it. */
function textOf(v: unknown): string | null {
  if (v === null || v === undefined) return null
  if (typeof v === 'string') return v
  if (typeof v === 'number' || typeof v === 'boolean') return String(v)
  return null
}

const numOf = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

/** A decimal result as the database stores it: binary noise trimmed (0.30000000000000004 is 0.3). */
function decimal(n: number | null): number | null {
  if (n === null || !Number.isFinite(n)) return null
  return Number(n.toPrecision(15))
}

/** Half away from zero, on the decimal the number stands for (1.005 to 2 places is 1.01, as in the database). */
export function roundHalfAway(n: number, places: number): number {
  const f = 10 ** places
  const scaled = Number((Math.abs(n) * f).toPrecision(15))
  return (Math.sign(n) * Math.round(scaled)) / f
}

const DAY_RE = /^(\d{4})-(\d{2})-(\d{2})$/

/** A date input as a UTC day number, or null when it is not a real day. */
function dayOf(v: unknown): number | null {
  if (typeof v !== 'string') return null
  const m = DAY_RE.exec(v)
  if (!m) return null
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])]
  if (y < 1) return null // there is no year 0000: the server reads such a date as empty
  // setUTCFullYear, not Date.UTC: Date.UTC reads a year below 100 as 19xx, where the server reads it as written
  const back = new Date(0)
  back.setUTCFullYear(y, mo - 1, d)
  if (back.getUTCFullYear() !== y || back.getUTCMonth() !== mo - 1 || back.getUTCDate() !== d) return null
  return back.getTime() / 86400000
}

/** A day number as YYYY-MM-DD, or null outside 0001-01-01 .. 9999-12-31, which have no such spelling (the server
 *  gives an empty value there too, rather than a date its own check refuses). */
function dayText(day: number): string | null {
  const d = new Date(day * 86400000)
  const y = d.getUTCFullYear()
  if (!(y >= 1 && y <= 9999)) return null // written this way round so that "not a number" is empty too
  const p = (n: number, w = 2): string => String(n).padStart(w, '0')
  return `${p(y, 4)}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`
}

/** One calculation's result over the record's values, or null for an empty result; `undefined` when the
 *  preview cannot know it (a location in the layer's own coordinate system). */
export function compute(
  calc: Calc,
  props: Record<string, unknown>,
  target: CustomField['dataType'],
  point?: { lon: number; lat: number } | null,
): unknown {
  if (SERVER_ONLY_OPS.has(calc.op)) return undefined // the server's alone
  switch (calc.op) {
    case 'copy': {
      const v = props[calc.field ?? '']
      if (target === 'text') return textOf(v) // anything copied into text is its text
      return v === null || v === undefined ? null : v
    }
    case 'join': {
      const parts = (calc.fields ?? []).map((k) => textOf(props[k])).filter((t): t is string => t !== null && t !== '')
      return parts.length ? parts.join(calc.sep ?? '') : null
    }
    case 'value_map': {
      const t = textOf(props[calc.field ?? ''])
      if (t === null || t === '') return null
      const map = calc.map ?? {}
      return Object.prototype.hasOwnProperty.call(map, t) ? map[t] ?? null : (calc.otherwise ?? null)
    }
    case 'range': {
      const n = numOf(props[calc.field ?? ''])
      if (n === null) return null
      for (const r of calc.ranges ?? []) if (n <= r.upTo) return r.value ?? null
      return calc.otherwise ?? null
    }
    case 'sum': {
      const ns = (calc.fields ?? []).map((k) => numOf(props[k])).filter((n): n is number => n !== null)
      return ns.length ? decimal(ns.reduce((a, b) => a + b, 0)) : null
    }
    case 'difference':
    case 'product': {
      const [a, b] = (calc.fields ?? []).map((k) => numOf(props[k]))
      if (a === null || b === null || a === undefined || b === undefined) return null
      return decimal(calc.op === 'difference' ? a - b : a * b)
    }
    case 'times': {
      const n = numOf(props[calc.field ?? ''])
      return n === null || typeof calc.by !== 'number' ? null : decimal(n * calc.by)
    }
    case 'round': {
      const n = numOf(props[calc.field ?? ''])
      return n === null ? null : decimal(roundHalfAway(n, calc.places ?? 0))
    }
    case 'point_x':
    case 'point_y':
      // the layer's own CRS is the server's alone; an unknown location (editing on the desk) is left as it is
      if (calc.crs === 'layer' || point === undefined) return undefined
      if (point === null) return null
      return calc.op === 'point_x' ? point.lon : point.lat
    case 'days_between': {
      const [a, b] = (calc.fields ?? []).map((k) => dayOf(props[k]))
      return a === null || b === null || a === undefined || b === undefined ? null : Math.round(b - a)
    }
    case 'add_days': {
      const d = dayOf(props[calc.field ?? ''])
      return d === null || typeof calc.days !== 'number' ? null : dayText(d + calc.days)
    }
    default:
      return null
  }
}

/** The record's values with every calculated field computed, as the server would store them on this save.
 *  `creating` is true for a new record (when 'on_create' fields are filled if empty). */
export function applyCalculations(
  fields: readonly CalcField[],
  props: Record<string, unknown>,
  opts: { creating: boolean; point?: { lon: number; lat: number } | null; touched?: ReadonlySet<string> },
): Record<string, unknown> {
  const out: Record<string, unknown> = { ...props }
  for (const f of calcOrder(fields)) {
    if (!f.calc) continue
    if (f.calcMode === 'on_create') {
      // filled on a new record; in a form, recomputed until the crew types in the field (`touched`)
      if (!opts.creating) continue
      if (opts.touched ? opts.touched.has(f.fieldKey) : !isEmpty(out[f.fieldKey])) continue
    }
    const v = compute(f.calc, out, f.dataType, 'point' in opts ? (opts.point ?? null) : undefined)
    if (v === undefined) continue // the server's alone; left as it is
    if (v === null) delete out[f.fieldKey]
    else out[f.fieldKey] = v
  }
  return out
}

/** Is this field filled by the server on every save (read-only in every form)? */
export const isAlwaysCalculated = (f: CalcField): boolean => !!f.calc && f.calcMode === 'always'

/** Is this field's value one only the server can work out (shown as "Filled in when saved", never previewed)? */
export const isServerOnly = (f: CalcField): boolean => !!f.calc && SERVER_ONLY_OPS.has(f.calc.op)

/** The fields the form cannot fill in and the server will, on every save: what only the server can work out, a
 *  location in the layer's own coordinate system, and whatever is calculated from one of those. Empty in the form,
 *  such a field is not missing. The server still refuses the record if it comes out empty there. */
export function filledInOnSave(fields: readonly CalcField[]): Set<string> {
  const out = new Set<string>()
  for (const f of calcOrder(fields)) {
    if (!isAlwaysCalculated(f)) continue
    const c = f.calc!
    const ownCrs = (c.op === 'point_x' || c.op === 'point_y') && c.crs === 'layer'
    if (isServerOnly(f) || ownCrs || inputsOf(c).some((k) => out.has(k))) out.add(f.fieldKey)
  }
  return out
}

/** The fields worked out from where the record is: its X or Y, and whatever is calculated from one of those. */
export function readsLocation(fields: readonly CalcField[]): Set<string> {
  const out = new Set<string>()
  for (const f of calcOrder(fields)) {
    if (f.calc?.op === 'point_x' || f.calc?.op === 'point_y' || inputsOf(f.calc).some((k) => out.has(k))) out.add(f.fieldKey)
  }
  return out
}

/** An empty value as a form holds it. */
export const isBlank = (v: unknown): boolean => v === null || v === undefined || v === ''
