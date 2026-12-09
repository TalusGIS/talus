/** Asking which time zone a file's zoneless times are in. A time written as `2026-12-05 14:30` names
 * no zone, so it could be any of 24 instants; the server stores one instant, so the person importing
 * says which zone the file means, for that import only. Nothing here is saved as a setting.
 *
 * No React and no imports that need the bundler, so the unit tests run these as they are. */

/** Words of the bulk import's refusal when a file's times have no zone and none was sent. The
 * server's sentence holds them; change both together. */
const ZONE_NEEDED_WORDS = 'times have no time zone'

/** True when an import refusal is the one that asks for a time zone. */
export function needsTimeZone(message: string): boolean {
  return message.includes(ZONE_NEEDED_WORDS)
}

/** True when the browser knows `name` as a time zone. A typed name is checked here so a slip is
 * caught before the import starts; the server still checks it against its own list. */
export function isZoneName(name: string): boolean {
  if (!name || name.length > 64) return false
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: name })
    return true
  } catch {
    return false
  }
}

/** The zones offered first: the browser's own, then UTC (once, when the browser is on UTC). */
export function zoneOptions(browserZone: string): string[] {
  return browserZone === 'UTC' ? ['UTC'] : [browserZone, 'UTC']
}

/** The question, naming the columns (a long run is cut and counted). */
export function zoneQuestion(columns: string[], maxNames = 5): string {
  const shown = columns.slice(0, maxNames).join(', ')
  const more = columns.length > maxNames ? ` and ${columns.length - maxNames} more` : ''
  const which = columns.length === 1 ? 'column' : 'columns'
  const names = columns.length ? ` in the ${which} ${shown}${more}` : ''
  return `The dates and times${names} don’t say which time zone they are in. Choose the zone they were recorded in. It is used for this import only.`
}

/** True while a dry run has named fields whose times have no zone and no zone is chosen yet. Until
 * then the rows are not judged: each would be listed as refused for the missing zone, which reads as
 * an error when it is only a question not yet answered. */
export function zoneAwaited(zoneFields: string[], zone: string | null): boolean {
  return zoneFields.length > 0 && zone === null
}
