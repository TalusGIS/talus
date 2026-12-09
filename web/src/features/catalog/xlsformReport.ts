/**
 * The XLSForm import's report in the portal (forms-and-tasks ft6): the link to the guide section a row names, and the
 * report as a CSV file the publisher can keep.
 */
import type { XlsformEntry } from '../../lib/api/client.ts'

const ANCHOR = /^[a-z0-9-]{1,80}$/

/** The layers guide's section for a report row, in this release's public source (`version`, the release tag; main in a
 *  development build). */
export function guideUrl(anchor: string | undefined, version: string | undefined): string | null {
  if (!anchor || !ANCHOR.test(anchor)) return null
  const ref = encodeURIComponent(version ?? 'main')
  return `https://github.com/TalusGIS/talus/blob/${ref}/docs/guide-layers.md#${anchor}`
}

export const OUTCOME_WORDS: Record<XlsformEntry['outcome'], string> = {
  converted: 'Converted',
  changed: 'Changed on the way',
  not_converted: 'Not converted',
}

/** One CSV cell. A cell a spreadsheet would read as a formula (it starts with = + - @, a tab or a return) is written
 *  with a leading apostrophe: the names in the report come from the uploaded file. */
function cell(v: string | number | undefined): string {
  let s = v === undefined ? '' : String(v)
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

export function reportCsv(entries: XlsformEntry[], version: string | undefined): string {
  const head = ['Sheet', 'Row', 'Name', 'Outcome', 'Became', 'Reason', 'What to do in Talus', 'Guide']
  const lines = entries.map((e) =>
    [e.sheet, e.row, e.name, OUTCOME_WORDS[e.outcome], e.became, e.reason, e.instead, guideUrl(e.guide, version) ?? '']
      .map(cell).join(','),
  )
  return [head.join(','), ...lines].join('\r\n') + '\r\n'
}

/** The file as base64, read in pieces so a large file does not overflow the argument list. */
export async function fileToBase64(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let bin = ''
  for (let i = 0; i < bytes.length; i += 0x8000) {
    bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  }
  return btoa(bin)
}
