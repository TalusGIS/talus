// The number-range editor's decisions, kept apart from React so they can be tested (NumberRangesEditor.tsx
// draws them): what is typed in a number box, what the numbers read turned out to be, what to say when they
// cannot be divided or could not be read, and what the Divide-by and Ranges selectors show when an answer
// is given up.

import type { NumberRangesResponse } from '@/lib/api'

import { httpNote } from '../../lib/api/errorCode.ts'
import { formatEdge } from './legendRows.ts'

// `typed` is never asked of the server: it is what the ranges become once an edge is changed by hand,
// and what a saved style opens as (the way its edges were chosen is not stored, the edges are).
export type Grouping = 'groups' | 'steps' | 'typed'

/** What a number box does with its text when the person presses Enter or leaves it. */
export type BoxRead =
  | { kind: 'commit'; value: number | null }
  | { kind: 'same' }
  | { kind: 'put-back' }
  /** keep the number there was, show it again, and say why */
  | { kind: 'not-a-number' }

/**
 * `badInput` is the box's own verdict (`validity.badInput`): a number box hands over '' both for an empty
 * box and for text that is not a number ("1,950", "1e", "-"), and only this tells the two apart. Taken
 * as empty, a mistyped start would quietly become no start while the box still showed the text.
 */
export function readNumberBox(text: string, badInput: boolean, optional: boolean, current: number | null): BoxRead {
  const t = text.trim()
  if (badInput) return { kind: 'not-a-number' }
  if (t === '') {
    if (!optional) return { kind: 'put-back' }
    return current === null ? { kind: 'same' } : { kind: 'commit', value: null }
  }
  const n = Number(t)
  if (!Number.isFinite(n)) return { kind: 'not-a-number' }
  return n === current ? { kind: 'same' } : { kind: 'commit', value: n }
}

/** Beside the start box, after text that is not a number was put back. */
export function notANumberNote(start: number | null): string {
  return start === null
    ? 'That was not a number, so the lowest range still has no start.'
    : `That was not a number, so the lowest range still starts at ${formatEdge(start)}.`
}

/** What the numbers turned out to be, for the person choosing: where they run, and who is left out. */
export function describeNumbers(res: NumberRangesResponse, start: number | null): string {
  if (res.min === null || res.max === null) return 'No record has a number in this field.'
  const left: string[] = []
  if (start !== null && res.below > 0) left.push(`${res.below.toLocaleString('en-US')} below ${formatEdge(start)}`)
  if (res.blank > 0) left.push(`${res.blank.toLocaleString('en-US')} with no number`)
  let run = `The numbers run from ${formatEdge(res.min)} to ${formatEdge(res.max)}.`
  // The ranges are made from this number up (equal steps count from it), so say where it is when the
  // start left some lower numbers out.
  if (start !== null && res.below > 0 && res.first !== null)
    run = `${run.slice(0, -1)}; the lowest at or above your start is ${formatEdge(res.first)}.`
  return left.length ? `${run} Records in the last color: ${left.join(' and ')}.` : run
}

/** Why an answer with no edges divided nothing, in words; null when no record has a number. */
export function nothingToDivide(res: NumberRangesResponse, start: number | null, method: 'groups' | 'steps'): string | null {
  if (res.count === 0) return null
  if (res.below === res.count || res.first === null || res.max === null) return `No record is at or above ${formatEdge(start ?? 0)}.`
  if (res.first === res.max) {
    return start !== null && res.below > 0
      ? `Every record at or above ${formatEdge(start)} holds the same number, ${formatEdge(res.first)}, so there is nothing to divide.`
      : 'These records all have the same number, so there is nothing to divide.'
  }
  // a span past what a number can hold has no equal steps; equal-sized groups do not measure it
  if (method === 'steps' && !Number.isFinite(res.max - res.first))
    return 'The numbers run too far apart to divide into equal steps. Equal-sized groups can divide them.'
  // what is left: the server offers no edge a saved style could not start a range at
  return 'These numbers cannot be divided: a range must start above -1e300 and below 1e300.'
}

/** When the numbers could not be read: the server's reason, when it gave one. */
export function readFailed(err: { status: number; message: string } | null): string {
  if (!err) return 'Could not read the numbers.'
  const reason = err.message.trim().replace(/\.$/, '')
  // the client's stand-in when the answer carried no reason; a server fault's code is kept for the Helper
  if (!reason || reason.startsWith('Request failed with status')) return `Could not read the numbers (${httpNote(err)}).`
  return `Could not read the numbers: ${reason} (HTTP ${err.status}).`
}

export interface Selectors {
  grouping: Grouping
  count: number
}

/**
 * The selectors when the ranges on screen stay and the answer asked for is given up: by picking Typed
 * edges while it is awaited (the ranges shown become typed ones, and the count is theirs), or by a read
 * that failed (both go back to what made the ranges shown). `asked` is what the selectors show now,
 * `settled` what made the ranges on screen, `shown` how many there are. With none on screen there is
 * nothing to disagree with, and the selectors keep what was asked.
 */
export function keptSelectors(asked: Selectors, settled: Selectors, shown: number, why: 'typed' | 'failed'): Selectors {
  const onScreen = shown >= 2
  if (!onScreen) return why === 'typed' ? { grouping: 'typed', count: asked.count } : asked
  // the count is the number shown, also when an answer brought fewer than were asked
  return { grouping: why === 'typed' ? 'typed' : settled.grouping, count: shown }
}
