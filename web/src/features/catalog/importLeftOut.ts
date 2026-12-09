/** A column of an uploaded file that no field was made for, and why. The server sends these in
 * its answer to the upload; nothing later carries them, so the dialog keeps them from there. */
export interface LeftOutColumn {
  name: string
  reason: string
}

/** One sentence naming the columns left out of an import, grouped by reason in the order first
 * seen. A long run of names is cut and counted. Null when nothing was left out. */
export function leftOutSentence(columns: LeftOutColumn[], maxNames = 10): string | null {
  if (columns.length === 0) return null
  const byReason = new Map<string, string[]>()
  for (const c of columns) {
    const names = byReason.get(c.reason) ?? []
    names.push(c.name)
    byReason.set(c.reason, names)
  }
  const parts: string[] = []
  for (const [reason, names] of byReason) {
    const more = names.length > maxNames ? ` and ${names.length - maxNames} more` : ''
    parts.push(`${names.slice(0, maxNames).join(', ')}${more} (${reason})`)
  }
  const without = columns.length === 1 ? 'that column' : 'those columns'
  return `Not imported: ${parts.join('; ')}. The rows are imported without ${without}.`
}
