// What a legend lists for a layer's style: one row per category or number range, then the row for
// everything else. Pure, and the ONLY place that turns a style into rows: the Layers panel, the PNG and
// PDF export, the dashboard legend and Talus Field's legend all draw what this returns, so a new kind
// of style is worded once and they cannot disagree.

import type { Renderer, RendererBreak } from '@/lib/api'

export const NO_VALUE_LABEL = '«No value»'
export const OTHER_LABEL = '«Other or no value»'

export interface LegendRow {
  key: string
  color: string
  label: string
  /** the last row: what matched none of the others */
  isDefault: boolean
}

/** A number as a legend writes it. No thousands separator under 10,000, so a year reads 1985. */
export function formatEdge(n: number): string {
  return n.toLocaleString('en-US', { useGrouping: Math.abs(n) >= 10_000, maximumSignificantDigits: 12 })
}

/** A range in words. A number exactly on an edge belongs to the range above it, hence "to under". */
export function rangeLabel(breaks: RendererBreak[], i: number): string {
  const typed = breaks[i].label?.trim()
  if (typed) return typed
  const from = breaks[i].min
  const to = breaks[i + 1]?.min ?? null
  if (from === null) return to === null ? 'All numbers' : `Under ${formatEdge(to)}`
  return to === null ? `${formatEdge(from)} or more` : `${formatEdge(from)} to under ${formatEdge(to)}`
}

/** The rows of a style that has any; empty for a layer in one colour. `fallbackColor` adds the last row
 *  also when the style names no default, in the colour the map then uses. */
export function legendRows(r: Renderer | null | undefined, fallbackColor?: string): LegendRow[] {
  const rows: LegendRow[] = []
  if (r?.type === 'uniqueValue' && r.field) {
    for (const s of r.stops ?? []) {
      rows.push({ key: `v:${s.value}`, color: s.color, label: s.label?.trim() || s.value || 'No value', isDefault: false })
    }
  } else if (r?.type === 'classBreaks' && r.field) {
    const breaks = r.breaks ?? []
    breaks.forEach((b, i) => rows.push({ key: `r:${i}`, color: b.color, label: rangeLabel(breaks, i), isDefault: false }))
  }
  if (rows.length === 0) return rows
  const color = r?.default?.color ?? fallbackColor
  if (color) rows.push({ key: 'default', color, label: r?.default?.label?.trim() || 'Other', isDefault: true })
  return rows
}

/** The words for the last row. "No value" is only true when nothing with a value can land there; a
 *  category list that was cut short, a pick-list (a record can hold a value that is not on it) and a
 *  lowest range with a start all send real values to it. Words somebody chose are kept. */
export function defaultRowLabel(current: string | null | undefined, holdsOthers: boolean): string {
  const kept = current?.trim()
  if (kept && kept !== NO_VALUE_LABEL && kept !== OTHER_LABEL) return kept
  return holdsOthers ? OTHER_LABEL : NO_VALUE_LABEL
}

const NUMERIC_TYPES = new Set(['number', 'smallint', 'integer', 'bigint', 'numeric', 'real', 'double precision'])

/** Can a layer be coloured by ranges of this field? A coded field's numbers are codes, not amounts. */
export function holdsNumbers(f: { type: string; customDomain?: string | null }): boolean {
  return NUMERIC_TYPES.has(f.type) && !f.customDomain
}

/** Why these ranges cannot be saved, in words for the person who typed them, or null. */
export function rangesProblem(breaks: RendererBreak[]): string | null {
  if (breaks.length < 2) return 'Choose a field with numbers that can be divided into at least two ranges.'
  let last = breaks[0].min
  for (const b of breaks.slice(1)) {
    if (b.min === null) return 'Each range after the first needs a starting number.'
    if (last !== null && b.min <= last) return `Each range must start above the one before it: ${formatEdge(b.min)} comes after ${formatEdge(last)}.`
    last = b.min
  }
  return null
}
