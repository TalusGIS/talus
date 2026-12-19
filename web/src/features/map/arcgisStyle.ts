import type { Renderer, RendererBreak, RendererStop, WebMapOperationalLayer } from '@/lib/api'

import { OWN_TITLE, cleanText, fillColor, lineColor, type FieldPart, type ReportLine } from './arcgisWebMap.ts'
import { esriDateToIsoDay } from './esriDates.ts'

/**
 * Turns the drawing of an ArcGIS layer into the style of the Talus layer it was copied into.
 *
 * A Talus layer has one style, of three kinds: one colour, a colour for each value of one field, or a
 * colour for each range of one number field. An ArcGIS drawing of one of those kinds comes across. Any
 * other kind (a formula, two fields, a colour that changes smoothly, sizes that vary) gives no style
 * at all, with a line saying why, because half of a drawing would be a legend that is not true.
 *
 * Nothing here touches the network or the screen, and the drawing is untrusted: every number is
 * checked and held to the limits the save door checks. The door still has the last word, on the
 * field above all, and the caller says so when it refuses.
 */

/** A field of the copied layer as Talus lists it: the key it made, the source's own name, its type. */
export interface CopiedField {
  name: string
  label?: string
  type: string
  /** True for a field the copy made from the source's own columns; absent for the columns every
   *  Talus layer has (its id, its stamps), which no source field may be taken for. */
  props?: boolean
}

type Family = 'point' | 'line' | 'polygon'
type Obj = Record<string, unknown>

const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const obj = (v: unknown): Obj => (isObj(v) ? v : {})
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const quote = (v: unknown): string => `“${cleanText(v, 60) || '?'}”`
const round2 = (n: number): number => Math.round(n * 100) / 100
const clamp = (n: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, n))

// The limits of the style door, so nothing made here is refused by it.
const MAX_CATEGORIES = 200
const MIN_RANGES = 2
const MAX_RANGES = 10
const MAX_RANGE_LABEL = 100
const NUMBER_TYPES = new Set(['smallint', 'integer', 'bigint', 'numeric', 'real', 'double precision'])
const OTHER_COLOR = '#cccccc'
/** For a class ArcGIS draws nothing for. Talus cannot hide one class of a layer. */
const UNSEEN_COLOR = '#cccccc'
const OTHER_LABEL = '«Other or no value»'
/** The style door takes a range's start only inside these. ArcGIS writes a number past them for "no end". */
const EDGE_LIMIT = 1e300
const MAX_VALUE_LENGTH = 500

/** The key Talus makes for a source column: small letters, anything else an underscore. */
function keyFor(name: string): string {
  let k = name.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_')
  if (k === '' || !/^[a-z]/.test(k)) k = `f_${k}`
  return k.slice(0, 63)
}

/**
 * The copied layer's field for a field of the ArcGIS layer, or null when the copy has none. The copy
 * keeps the source's own name as the field's label, so that is tried first; then the key Talus makes
 * from the name, and that key with the ending Talus adds when the name is one it keeps for itself.
 */
export function matchCopiedField(arcgisName: unknown, columns: CopiedField[]): string | null {
  if (typeof arcgisName !== 'string' || arcgisName.trim() === '') return null
  const want = arcgisName.trim()
  const lower = want.toLowerCase()
  // Only the fields the copy made from the source, and its notes. A source column called "ID" or
  // "created_at" made no field (Talus keeps those names), and must not be taken for Talus's own.
  const own = columns.filter((c) => c.props === true || c.name === 'notes')
  const byLabel = own.find((c) => c.label === want) ?? own.find((c) => typeof c.label === 'string' && c.label.toLowerCase() === lower)
  if (byLabel) return byLabel.name
  const key = keyFor(want)
  // A field that carries the name of another source column is that column's, though both names give one key.
  const byKey = own.find((c) => c.name === key && (c.label === undefined || c.label.trim().toLowerCase() === lower))?.name
  if (byKey) return byKey
  // Talus renames exactly two source names it keeps for itself; any other is not taken on trust.
  return key === 'objectid' || key === 'globalid' ? (own.find((c) => c.name === `${key}_src`)?.name ?? null) : null
}

/**
 * The source's columns that would land on a field another column has taken, because Talus makes one key
 * of both names ("SHAPE.AREA" and "SHAPE_AREA", or two long names that differ only at the end). The
 * first keeps the field; without this the last one's values would be stored under the first one's name.
 */
export function twinFields(names: string[]): string[] {
  const taken = new Set<string>()
  return names.filter((name) => {
    const k = keyFor(name)
    const key = k === 'objectid' || k === 'globalid' ? `${k}_src` : k
    if (taken.has(key)) return true
    taken.add(key)
    return false
  })
}

/** The smallest number above `x`. A Talus range starts at its edge; an ArcGIS range ends at its edge,
 *  the edge included. Starting the next Talus range one step above keeps the edge where ArcGIS had it. */
export function nextNumberUp(x: number): number {
  if (x === 0) return Number.MIN_VALUE
  const buf = new DataView(new ArrayBuffer(8))
  buf.setFloat64(0, x)
  const bits = buf.getBigUint64(0)
  buf.setBigUint64(0, x > 0 ? bits + 1n : bits - 1n)
  return buf.getFloat64(0)
}

/** Points to pixels, as ArcGIS sizes are in points and Talus's in pixels. */
const px = (pt: number): number => round2((pt * 4) / 3)

interface SymbolRead {
  color: string
  /** The parts of a style that hold for the whole layer, from this symbol. */
  wide: Partial<Renderer>
  /** False for a marker or polygon drawn as an outline only. */
  filled: boolean
  /** ArcGIS draws nothing for it: no fill, and no line either. */
  unseen: boolean
  /** A fill of lines or crosses, which Talus draws solid. */
  hatched?: boolean
  /** A marker, line or outline that is partly see-through. Talus has that for a polygon's fill alone. */
  faded?: boolean
  /** A marker that is not a circle, or has an outline. Talus draws its own circle. */
  marker?: boolean
}

/** One ArcGIS simple symbol as a colour and the layer-wide parts, or null for a kind Talus cannot read. */
function readSymbol(symbol: unknown, family: Family): SymbolRead | null {
  const s = obj(symbol)
  const wide: Partial<Renderer> = {}
  if (family === 'point' && s.type === 'esriSMS') {
    const fill = fillColor(s)
    const edge = lineColor(s.outline)
    const size = num(s.size)
    if (size !== null && size > 0) wide.pointSize = clamp(px(size), 1, 96)
    const seen = fill ?? edge
    return {
      color: seen?.hex ?? UNSEEN_COLOR, wide, filled: fill !== null, unseen: seen === null, faded: seen !== null && seen.alpha < 1,
      marker: edge !== null || (typeof s.style === 'string' && s.style !== 'esriSMSCircle'),
    }
  }
  if (family === 'line' && s.type === 'esriSLS') {
    const c = lineColor(s)
    const width = num(s.width)
    if (c === null) wide.lineWidth = 0
    else if (width !== null && width >= 0) wide.lineWidth = clamp(px(width), 0, 50)
    if (s.style === 'esriSLSDot') wide.lineDash = [1, 2]
    else if (typeof s.style === 'string' && s.style !== 'esriSLSSolid' && s.style !== 'esriSLSNull') wide.lineDash = [3, 2]
    return { color: c?.hex ?? UNSEEN_COLOR, wide, filled: c !== null, unseen: c === null, faded: c !== null && c.alpha < 1 }
  }
  if (family === 'polygon' && s.type === 'esriSFS') {
    const fill = fillColor(s)
    const edge = lineColor(s.outline)
    wide.fillOpacity = fill ? round2(fill.alpha) : 0
    // The outline's own colour is set only beside a fill. With no fill the outline is all there is,
    // and it must be free to follow the colour, which is what changes from one category to the next.
    if (edge && fill) wide.outlineColor = edge.hex
    const width = num(obj(s.outline).width)
    // No line around it must be said: a Talus polygon with no word about its outline is given one.
    if (!edge) wide.outlineWidth = 0
    else if (width !== null && width >= 0) wide.outlineWidth = clamp(px(width), 0, 50)
    return {
      // A polygon drawn as an outline only is the colour of its outline.
      color: (fill ?? edge)?.hex ?? UNSEEN_COLOR, wide, filled: fill !== null, unseen: !fill && !edge,
      hatched: fill !== null && typeof s.style === 'string' && s.style !== 'esriSFSSolid', faded: edge !== null && edge.alpha < 1,
    }
  }
  return null
}

const HATCHED = 'A hatched fill is drawn as a solid one.'
const ONE_LOOK = 'Sizes, widths, fills or outlines that differ from one class to the next become the same for all: in Talus only the colour changes by class.'
const MARKER = "Talus draws every point as a circle with a thin dark edge of its own. The ArcGIS marker's shape and outline did not come across."

/** The class the whole layer takes its look from: the first with a fill, so that one hollow or unseen class
 *  does not empty all the others; else the first that is drawn at all. */
const lookOf = (classes: SymbolRead[]): SymbolRead => classes.find((s) => s.filled) ?? classes.find((s) => !s.unseen) ?? classes[0]

/** What a drawing loses whatever its kind, said once for all its symbols. `look` is the symbol the whole
 *  layer takes its look from; `other` is the one for features no class takes, if the drawing has one. */
function sayLosses(symbols: SymbolRead[], other: SymbolRead | null, look: SymbolRead, family: Family, lines: ReportLine[]): void {
  const classes = symbols.filter((s) => !s.unseen)
  const drawn = other && !other.unseen ? [...classes, other] : classes
  if (drawn.some((s) => s.hatched)) lines.push({ kind: 'changed', text: HATCHED })
  if (drawn.some((s) => s.faded)) lines.push({ kind: 'dropped', text: `The transparency of its ${family === 'point' ? 'markers' : family === 'line' ? 'lines' : 'outlines'}. Talus draws them solid.` })
  if (drawn.some((s) => s.marker)) lines.push({ kind: 'changed', text: MARKER })
  if (family === 'point' && drawn.some((s) => !s.filled)) lines.push({ kind: 'changed', text: 'A hollow marker is drawn filled, in the colour of its outline.' })
  if (look.unseen) {
    lines.push({
      kind: 'changed',
      text: family === 'point'
        ? 'ArcGIS draws nothing for its markers, which have no fill and no outline. Talus draws them in light grey.'
        : 'ArcGIS draws nothing for this layer: it has no fill and no line. The copy is the same until you give it a style.',
    })
    return
  }
  const unseen = symbols.length - classes.length
  if (unseen) lines.push({ kind: 'changed', text: `ArcGIS draws nothing for ${unseen} of its classes. Talus cannot hide one class, so it draws ${unseen === 1 ? 'that one' : 'those'} in light grey.` })
  // A hollow `other` beside filled classes has a line of its own (sayOthers).
  const compared = look.filled && other && !other.filled ? classes : drawn
  if (compared.some((s) => JSON.stringify(s.wide) !== JSON.stringify(look.wide))) lines.push({ kind: 'changed', text: ONE_LOOK })
}

/** What becomes of the features no class takes (`which`, in words), when that is not what ArcGIS does. */
function sayOthers(symbol: unknown, other: SymbolRead | null, look: SymbolRead, which: string, lines: ReportLine[]): void {
  if (other && !other.unseen) {
    if (look.filled && !other.filled) lines.push({ kind: 'changed', text: `ArcGIS draws ${which} as an outline only. Talus draws it filled, in the colour of that outline.` })
  } else if (isObj(symbol) && !other) {
    lines.push({ kind: 'changed', text: `ArcGIS draws ${which} with a picture or another symbol Talus cannot read. Talus draws it in the layer's plain colour.` })
  } else lines.push({ kind: 'changed', text: `ArcGIS does not draw ${which}. Talus draws it, in the layer's plain colour.` })
}

function hasControl(v: string): boolean {
  for (const ch of v) {
    const c = ch.codePointAt(0) ?? 0
    if (c < 0x20 || (c >= 0x7f && c <= 0x9f)) return true
  }
  return false
}

function none(lines: ReportLine[], text: string): { renderer: null; lines: ReportLine[] } {
  lines.push({ kind: 'changed', text })
  return { renderer: null, lines }
}

/** The classes of a unique-value drawing, in the older flat form or the newer grouped one. */
function uniqueClasses(r: Obj): { value: unknown; label: unknown; symbol: unknown }[] {
  const out: { value: unknown; label: unknown; symbol: unknown }[] = []
  for (const g of arr(r.uniqueValueGroups).filter(isObj)) {
    for (const c of arr(g.classes).filter(isObj)) {
      for (const v of arr(c.values)) out.push({ value: arr(v)[0], label: c.label, symbol: c.symbol })
    }
  }
  // A drawing that holds both forms is drawn by the grouped one; the flat one is there for older readers.
  return out.length ? out : arr(r.uniqueValueInfos).filter(isObj).map((i) => ({ value: i.value, label: i.label, symbol: i.symbol }))
}

/** A category's date as the copy holds it, a plain day; undefined when it is not one. ArcGIS writes a day as
 *  the milliseconds of its midnight in UTC, or, for a field of days alone, as the day itself. */
function dayOf(v: unknown): string | undefined {
  if (typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v)) return v
  const ms = typeof v === 'string' && /^-?\d{1,15}$/.test(v) ? Number(v) : v
  const day = typeof ms === 'number' && ms % 86_400_000 === 0 ? esriDateToIsoDay(ms) : undefined
  return typeof day === 'string' ? day : undefined
}

/**
 * The Talus style for a copied layer, from the ArcGIS drawing. `columns` are the copy's own fields;
 * `wholeNumberFields` are the ArcGIS names of the fields that hold whole numbers only. `renderer` is
 * null when the layer keeps Talus's plain default; `lines` say what came across and what did not.
 */
export function talusStyleFromEsri(
  renderer: unknown,
  family: Family,
  columns: CopiedField[],
  wholeNumberFields: string[],
): { renderer: Renderer | null; lines: ReportLine[] } {
  const lines: ReportLine[] = []
  const r = obj(renderer)
  const type = typeof r.type === 'string' ? r.type : ''
  if (arr(r.visualVariables).length) lines.push({ kind: 'dropped', text: 'Colour, size, rotation or transparency that varies by a number.' })

  if (type === 'simple') {
    const s = readSymbol(r.symbol, family)
    if (!s) return none(lines, "Its symbol is a picture or another kind Talus cannot read. The copy is drawn in Talus's plain colour.")
    if (!s.unseen) {
      const parts = family === 'polygon' ? 'colour, with its fill and outline'
        : family === 'line' ? `colour${s.wide.lineWidth === undefined ? '' : ' and width'}${s.wide.lineDash ? ', drawn dashed' : ''}`
          : `colour${s.wide.pointSize === undefined ? '' : ' and size'}`
      lines.push({ kind: 'kept', text: `Its ${parts}.` })
    }
    sayLosses([s], null, s, family, lines)
    return { renderer: { type: 'simple', symbol: { color: s.color }, ...s.wide }, lines }
  }

  if (type === 'uniqueValue') {
    if (typeof r.valueExpression === 'string' && r.valueExpression.trim() !== '') {
      return none(lines, 'Its categories are worked out by an expression, which Talus does not run. The copy has no style of its own.')
    }
    if ((typeof r.field2 === 'string' && r.field2 !== '') || (typeof r.field3 === 'string' && r.field3 !== '')) {
      return none(lines, 'Its categories are made from two or three fields. A Talus style reads one. The copy has no style of its own.')
    }
    const field = matchCopiedField(r.field1, columns)
    if (!field) return none(lines, `Its categories are on a field the copy does not hold: the copy has no field ${quote(r.field1)}. The copy has no style of its own.`)
    const stops: RendererStop[] = []
    const symbols: SymbolRead[] = []
    const left: string[] = [] // the values of the classes that make no category
    let forNone = 0 // the classes ArcGIS keeps for a feature with no value, which a Talus category cannot name
    const seen = new Set<string>()
    let classes = uniqueClasses(r)
    if (columns.find((c) => c.name === field)?.type === 'date') {
      classes = classes.map((c) => (c.value === null || c.value === '<Null>' ? c : { ...c, value: dayOf(c.value) }))
      if (classes.some((c) => c.value === undefined)) {
        return none(lines, `Its categories are on the date field ${quote(r.field1)}, and not all of them are plain days, which is all a copied date holds. The copy has no style of its own.`)
      }
    }
    for (const c of classes) {
      const s = c.value === null || c.value === undefined || isObj(c.value) || Array.isArray(c.value) ? null : readSymbol(c.symbol, family)
      // A value is what features are matched by, so it is kept exactly as written or not at all.
      const value = typeof c.value === 'string' ? c.value : String(c.value)
      if (c.value === null || value === '<Null>') {
        forNone++
        continue
      }
      if (!s || hasControl(value) || value.length > MAX_VALUE_LENGTH || seen.has(value)) {
        left.push(value)
        continue
      }
      seen.add(value)
      symbols.push(s)
      if (stops.length < MAX_CATEGORIES) stops.push({ value, color: s.color, label: cleanText(c.label, 200) || null })
    }
    if (stops.length === 0) return none(lines, 'Its categories use pictures or other symbols Talus cannot read. The copy has no style of its own.')
    const look = lookOf(symbols)
    const other = readSymbol(r.defaultSymbol, family)
    const cut = symbols.length > MAX_CATEGORIES
    const out: Renderer = { type: 'uniqueValue', field, stops, ...look.wide }
    if (cut) out.default = { color: other?.color ?? OTHER_COLOR, label: OTHER_LABEL }
    else if (other && !other.unseen) out.default = { color: other.color, label: cleanText(r.defaultLabel, 200) || null }
    lines.push(cut
      ? { kind: 'changed', text: `It has ${symbols.length} categories on ${quote(r.field1)}. A Talus style keeps the first ${MAX_CATEGORIES}; the rest are drawn as “Other or no value”.` }
      : { kind: 'kept', text: `Its ${stops.length} categor${stops.length === 1 ? 'y' : 'ies'} on ${quote(r.field1)}, as colour by category.` })
    // Talus matches a category by the value's text, and no value has the same text as an empty one.
    const blank = stops.some((s) => s.value === '')
    if (blank) lines.push({ kind: 'changed', text: `A feature with no value in ${quote(r.field1)} is drawn as the blank category. ArcGIS tells the two apart.` })
    const skipped = left.filter((v) => !seen.has(v)).length + (blank ? 0 : forNone)
    if (skipped) lines.push({ kind: 'changed', text: `${skipped} of its categories ${skipped === 1 ? 'is' : 'are'} not in the style: a picture symbol, or a value Talus cannot hold as written. Their features are drawn like those with no category.` })
    // A value that has a category from another of its classes is drawn by that one.
    const again = new Set(left.filter((v) => stops.some((s) => s.value === v))).size
    if (again) lines.push({ kind: 'changed', text: `${again === 1 ? 'One value is' : `${again} values are`} listed more than once in its categories. The copy uses the first category Talus can read for ${again === 1 ? 'it' : 'each'}.` })
    if (!cut) sayOthers(r.defaultSymbol, other, look, 'a feature whose value has no category in this drawing', lines)
    sayLosses(symbols, other, look, family, lines)
    return { renderer: out, lines }
  }

  if (type === 'classBreaks') {
    if (typeof r.valueExpression === 'string' && r.valueExpression.trim() !== '') {
      return none(lines, 'Its ranges are worked out by an expression, which Talus does not run. The copy has no style of its own.')
    }
    if (typeof r.normalizationField === 'string' && r.normalizationField !== '' || typeof r.normalizationType === 'string' && r.normalizationType !== 'esriNormalizeNone') {
      return none(lines, 'Its ranges are of one field divided by another field or by a total. A Talus style reads one field as it is. The copy has no style of its own.')
    }
    const field = matchCopiedField(r.field, columns)
    if (!field) return none(lines, `Its ranges are on a field the copy does not hold: the copy has no field ${quote(r.field)}. The copy has no style of its own.`)
    if (!NUMBER_TYPES.has(columns.find((c) => c.name === field)?.type ?? '')) {
      return none(lines, `Its ranges are on ${quote(r.field)}, which is not a number field on the copy. The copy has no style of its own.`)
    }
    const infos = arr(r.classBreakInfos).filter(isObj)
    if (infos.length < MIN_RANGES) {
      return none(lines, 'It has one range in ArcGIS, which usually means a colour that changes smoothly with the number. Talus draws ranges, not a smooth change. The copy has no style of its own.')
    }
    if (infos.length > MAX_RANGES) {
      return none(lines, `It has ${infos.length} ranges in ArcGIS. Talus draws up to ${MAX_RANGES}, and cutting them would put numbers in the wrong range. The copy has no style of its own.`)
    }
    const whole = wholeNumberFields.some((f) => typeof r.field === 'string' && f.toLowerCase() === r.field.trim().toLowerCase())
    const breaks: RendererBreak[] = []
    const symbols: SymbolRead[] = []
    let below: number | null = null // the ArcGIS upper edge of the range before
    const gaps: string[] = []
    // Where the first range starts can be written on the range itself, or once for the whole drawing.
    const lowest = num(infos[0].classMinValue) ?? num(r.minValue)
    for (const info of infos) {
      const top = num(info.classMaxValue)
      const s = readSymbol(info.symbol, family)
      if (top === null || !s) return none(lines, 'One of its ranges has no upper value or a symbol Talus cannot read. The copy has no style of its own.')
      symbols.push(s)
      let min: number | null
      let words: string
      if (below === null) {
        // ArcGIS writes an enormous negative number for "no lower end". A range of one number, such as
        // "0", starts where it ends.
        min = lowest !== null && lowest <= top && lowest > -EDGE_LIMIT ? lowest : null
        words = min === null ? `Up to ${top}` : min === top ? `${top}` : `${min} to ${top}`
      } else {
        if (top <= below) return none(lines, 'Its ranges do not rise from one to the next. The copy has no style of its own.')
        min = whole ? Math.floor(below) + 1 : nextNumberUp(below)
        // ArcGIS may write where a range starts as well as where it ends. "Up to 1979, then 1980 to
        // 1999" on whole numbers leaves nothing between, and the small step ArcGIS writes on other
        // numbers is its way of saying "just above". A real gap is numbers ArcGIS draws in no range;
        // Talus ranges run on, so they fall in the range above, and the report says which.
        const starts = num(info.classMinValue)
        const gap = starts !== null && (whole ? Math.ceil(starts) > min : starts - below > Math.max(Math.abs(below), 1) * 1e-5)
        if (gap) gaps.push(`${below} and ${starts}`)
        words = whole ? `${min} to ${top}` : `Over ${below} to ${top}`
      }
      if (min !== null && Math.abs(min) >= EDGE_LIMIT) return none(lines, 'One of its ranges starts at a number larger than Talus holds as an edge. The copy has no style of its own.')
      // ArcGIS's own words for the range; without them, words from ArcGIS's own edges, so the legend
      // shows the number the person chose and not the next step above it.
      breaks.push({ min, color: s.color, label: cleanText(info.label, MAX_RANGE_LABEL) || cleanText(words, MAX_RANGE_LABEL) })
      below = top
    }
    const mins = breaks.map((b) => b.min).filter((m): m is number => m !== null)
    if (mins.some((m, i) => i > 0 && m <= mins[i - 1])) return none(lines, 'Its ranges do not rise from one to the next. The copy has no style of its own.')
    lines.push({ kind: 'kept', text: `Its ${breaks.length} ranges on ${quote(r.field)}, as colour by number range. A number exactly on an edge stays in the range ArcGIS put it in.` })
    lines.push({ kind: 'changed', text: 'A number above the last range\'s upper value falls in the last range in Talus; ArcGIS draws it as its other values, or not at all.' })
    if (lowest === null) lines.push({ kind: 'changed', text: 'The ArcGIS drawing does not say where its first range starts. In Talus that range takes every lower number.' })
    for (const g of gaps) lines.push({ kind: 'changed', text: `ArcGIS draws no range for numbers between ${g}. Talus draws them in the range above.` })
    const look = lookOf(symbols)
    const other = readSymbol(r.defaultSymbol, family)
    const out: Renderer = { type: 'classBreaks', field, breaks, ...look.wide }
    if (other && !other.unseen) out.default = { color: other.color, label: cleanText(r.defaultLabel, 200) || null }
    sayOthers(r.defaultSymbol, other, look, `a feature with no number${breaks[0].min === null ? '' : ', or with one below the first range'}`, lines)
    sayLosses(symbols, other, look, family, lines)
    return { renderer: out, lines }
  }

  if (type === 'heatmap') return none(lines, 'It is a heat map in ArcGIS. The copy is drawn as plain points.')
  if (type !== '') return none(lines, `Its ArcGIS drawing (${cleanText(type, 30)}) has no match in Talus. The copy has no style of its own.`)
  return { renderer: null, lines }
}

/**
 * The map's entry for a layer once it has been copied into Talus: the same place in the list, shown
 * or hidden as before, with its zoom range, and with its pop-up and labels pointed at the copy's own
 * fields. A pop-up row or a label on a field the copy does not hold is left out, with a line; `lost` names
 * the parts of which nothing is left, so that the report does not say they came across.
 * The layer's filter is not carried: only the features it let through were copied.
 */
export function opForCopiedLayer(
  reference: WebMapOperationalLayer,
  layerId: string,
  columns: CopiedField[],
): { op: WebMapOperationalLayer; lines: ReportLine[]; lost: FieldPart[] } {
  const lines: ReportLine[] = []
  const lost: FieldPart[] = []
  const op: WebMapOperationalLayer = { kind: 'layer', layerId, visible: reference.visible }
  if (reference.visibleMinZoom != null) op.visibleMinZoom = reference.visibleMinZoom
  if (reference.visibleMaxZoom != null) op.visibleMaxZoom = reference.visibleMaxZoom
  const popup = reference.popup
  if (popup) {
    const out: NonNullable<WebMapOperationalLayer['popup']> = { enabled: popup.enabled !== false }
    if (popup.titleField) {
      const title = matchCopiedField(popup.titleField, columns)
      if (title) out.titleField = title
      else {
        lost.push('title')
        lines.push({ kind: 'changed', text: `The pop-up's title field ${quote(popup.titleField)} is not on the copy. ${OWN_TITLE}` })
      }
    }
    if (popup.fields) {
      const names: string[] = []
      let missing = 0
      for (const f of popup.fields) {
        const name = matchCopiedField(f.name, columns)
        if (name === null) missing++
        else if (!names.includes(name)) names.push(name)
      }
      out.fields = names.map((name) => ({ name }))
      if (missing && names.length === 0) lost.push('list')
      if (missing) lines.push({ kind: 'dropped', text: `${missing} pop-up field${missing === 1 ? '' : 's'}: the copy holds no such field.` })
    }
    op.popup = out
  }
  if (reference.labels) {
    const field = matchCopiedField(reference.labels.field, columns)
    if (field) op.labels = { ...reference.labels, field }
    else {
      lost.push('labels')
      lines.push({ kind: 'dropped', text: `Labels: the copy holds no field ${quote(reference.labels.field)}.` })
    }
  }
  return { op, lines, lost }
}
