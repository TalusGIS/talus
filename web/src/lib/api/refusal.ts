/**
 * What to show a person when the server refuses a request for its shape.
 *
 * Such a request is answered with a list of problems, each `{ type, loc, msg }`: `loc` says where
 * (`"body"`, then the member's name) and `msg` gives the reason in words. Shown as it arrives, that
 * is a line of JSON; shown as "Request failed with status 422", it says nothing a person can act
 * on. This turns the list into sentences: the member's name as the API spells it, then the reason.
 *
 * Only the first few problems are shown, then how many more there are: a form has a handful of
 * members, and a long list in an error line helps no one. Anything that is not such a list gives
 * `null`, and the caller keeps whatever it showed before.
 */

/** How many problems are spelled out before "and N more". */
export const REFUSAL_SHOWN = 3

/** The rule library puts this in front of a reason one of our own rules wrote. */
const RULE_PREFIX = 'Value error, '

interface Problem {
  loc: unknown[]
  msg: string
}

function asProblem(item: unknown): Problem | null {
  if (item === null || typeof item !== 'object') return null
  const { loc, msg } = item as { loc?: unknown; msg?: unknown }
  if (typeof msg !== 'string' || msg.trim() === '') return null
  return { loc: Array.isArray(loc) ? loc : [], msg }
}

/** `["body", "rows", 0, "name"]` -> `rows.0.name`; the first part says only where the request
 *  carried it (body, query, path), so a problem with the body as a whole has no name. */
function memberName(loc: unknown[]): string {
  return loc
    .slice(1)
    .filter((part) => typeof part === 'string' || typeof part === 'number')
    .join('.')
}

function sentence(problem: Problem): string {
  let reason = problem.msg.trim()
  if (reason.startsWith(RULE_PREFIX)) reason = reason.slice(RULE_PREFIX.length).trim()
  if (!/[.!?]$/.test(reason)) reason += '.'
  const name = memberName(problem.loc)
  if (name) return `${name}: ${reason}`
  // A reason standing alone starts like a sentence, unless its first word is a member's name as
  // the API spells it (smtpHost), which is left as it is.
  return /^[a-z]+(\s|$)/.test(reason) ? reason.charAt(0).toUpperCase() + reason.slice(1) : reason
}

/** The sentences for a refused request's `detail`, or `null` when `detail` is not a list of
 *  problems. */
export function refusalSentence(detail: unknown): string | null {
  if (!Array.isArray(detail) || detail.length === 0) return null
  const problems: Problem[] = []
  for (const item of detail) {
    const problem = asProblem(item)
    if (problem === null) return null
    problems.push(problem)
  }
  const shown = problems.slice(0, REFUSAL_SHOWN).map(sentence)
  const more = problems.length - shown.length
  if (more > 0) shown.push(`And ${more} more.`)
  return shown.join(' ')
}

/** A door's own list of problems, each already a sentence (the form and calculation doors refuse with every
 *  problem they found, as plain strings): the sentences, each ended, joined. `null` for anything else. */
export function plainList(detail: unknown): string | null {
  if (!Array.isArray(detail) || detail.length === 0) return null
  if (!detail.every((d) => typeof d === 'string' && d.trim() !== '')) return null
  const shown = (detail as string[]).slice(0, REFUSAL_SHOWN).map((d) => (/[.!?]$/.test(d.trim()) ? d.trim() : `${d.trim()}.`))
  const more = detail.length - shown.length
  if (more > 0) shown.push(`And ${more} more.`)
  return shown.join(' ')
}
