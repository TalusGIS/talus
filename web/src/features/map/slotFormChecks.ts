/**
 * What the browser itself can say about a value typed in a slot form: its range, its length, its format, and
 * a number too long for a browser to hold. It is a hint before the save; the server judges every save. So
 * nothing here may refuse what the server would take: where the two could differ, this says nothing and the
 * server answers. No import of the API client, so the unit tests run it under plain node.
 */
import type { CustomField } from '@/lib/api'

import { localInputToStored, storedToLocalInput } from '../../lib/localTime.ts'
import type { Val } from './slotFormValues.ts'

/** The most steps a match may need, at worst, to be made here: a few hundredths of a second. */
const MOST_STEPS = 20_000_000
const PLAIN_TEXT = /^[\x20-\x7e]*$/

/** Do this browser and the database read this rule alike, and is it quick? The rule is applied by the database,
 *  and the two read some rules differently: `\w` takes an accented letter there and not here, `[[:digit:]]` and
 *  `\A` mean something there only. And a browser tries every way a rule can be read, which for a repeated
 *  group doubles with each letter, at every key pressed, in the person's own tab. So only plain text, and a
 *  rule made of what both read alike, whose ways can be counted and are few. */
function alikeAndQuick(inner: string, s: string): boolean {
  if (!PLAIN_TEXT.test(inner) || !PLAIN_TEXT.test(s)) return false
  if (/\[\^?\]|\[[:.=]/.test(inner)) return false // a ] that comes first in a set, and the database's named sets
  // An escaped sign stands for itself, and a set of characters for one of them: each is one place in the rule.
  const places = inner
    .replace(/\\[^A-Za-z0-9]/g, '_')
    .replace(/\[[^\]]*\]/g, (set) => (/\\[^dDwWsS]/.test(set) ? '\\b' : '_'))
  if (/\\[^dDwWsS]|\)[*+{]|\(\?[^:]/.test(places)) return false // another escape, a repeated group, a look-ahead
  const count = (what: RegExp): number => places.match(what)?.length ?? 0
  // Each `?` and `|` is two ways at most; n open repeats share the value's letters in (length + n over n) ways.
  let steps = (s.length + 1) * 2 ** (count(/[?|]/g) - count(/\(\?:/g))
  for (let i = 1; i <= count(/[*+]|\{\d+,/g); i++) steps *= (s.length + i) / i
  return steps <= MOST_STEPS
}

/** Does the value fit the format rule? null: that is the server's to say. */
export function fitsFormat(rule: string, s: string): boolean | null {
  const inner = /^\^\(\?:(.*)\)\$$/.exec(rule)?.[1] // how the server stores a rule: the whole value must match
  if (inner === undefined || !alikeAndQuick(inner, s)) return null
  try {
    new RegExp(inner) // throws where the rule closes that outer bracket itself: it then starts anywhere in the value
    return new RegExp(rule).test(s)
  } catch {
    return null // or a rule this browser cannot read at all
  }
}

/** A whole number too long for a browser is rounded when it is sent: 74434321010010013 goes as
 *  74434321010010020. The input still holds the digits as typed, so it can be refused before it replaces the
 *  right one. null: the number is sent as typed. */
export function tooLongToKeep(typed: string): string | null {
  const n = Number(typed)
  if (Number.isNaN(n) || Math.abs(n) <= Number.MAX_SAFE_INTEGER) return null
  const digits = (t: string): string => t.replace(/e.*$/i, '').replace(/\D/g, '').replace(/^0+|0+$/g, '')
  return digits(typed) === digits(String(n)) ? null : `Too long to save exactly: it would become ${n}`
}

/** What is wrong with a value by the field's own rules, in a few words, or null. An empty value is `required`'s
 *  to judge. */
export function ruleError(field: CustomField, v: Val): string | null {
  if (field.dataType === 'boolean' || field.dataType === 'coded') return null
  const s = (v as string) ?? ''
  if (s === '') return null
  const c = field.constraints ?? {}
  if (field.dataType === 'number') {
    const n = Number(s)
    if (Number.isNaN(n)) return null // a non-number is the server/type concern, not a range message
    if (c.min !== undefined && n < Number(c.min)) return `Must be at least ${c.min}`
    if (c.max !== undefined && n > Number(c.max)) return `Must be at most ${c.max}`
    return tooLongToKeep(s)
  } else if (field.dataType === 'date') {
    // ISO YYYY-MM-DD compares correctly as strings (zero-padded).
    if (c.min !== undefined && s < String(c.min)) return `Must be on or after ${c.min}`
    if (c.max !== undefined && s > String(c.max)) return `Must be on or before ${c.max}`
  } else if (field.dataType === 'datetime') {
    // Compared as instants: the stored spelling (UTC, fixed width) orders as time does. The message names
    // the bound in the viewer's own wall time, as the input shows it.
    const at = localInputToStored(s)
    if (at === null) return null // not a time: the server's refusal names it
    if (c.min !== undefined && at < String(c.min)) return `Must be at or after ${shownBound(c.min)}`
    if (c.max !== undefined && at > String(c.max)) return `Must be at or before ${shownBound(c.max)}`
  } else if (field.dataType === 'text') {
    const length = Array.from(s).length // as the database counts: a character outside the basic set is one, not two
    if (c.minLength !== undefined && length < c.minLength) return `Must be at least ${c.minLength} characters`
    if (c.maxLength !== undefined && length > c.maxLength) return `Must be at most ${c.maxLength} characters`
    if (c.pattern && fitsFormat(c.pattern, s) === false) return 'Does not match the required format'
  }
  return null
}

/** A stored bound as the viewer reads it, `YYYY-MM-DD HH:MM` in their zone. */
function shownBound(v: unknown): string {
  const local = storedToLocalInput(v)
  return local ? local.replace('T', ' ') : String(v)
}
