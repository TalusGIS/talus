// What a new owner has to be told, said the same way wherever an item is handed over: on the Users page, where
// everything a person owns moves at once, and in an item's own dialog.

import type { BlockedReport, TransferResult } from '@/lib/api'

export const listed = (said: string[]): string =>
  said.length > 1 ? `${said.slice(0, -1).join(', ')} and ${said[said.length - 1]}` : (said[0] ?? '')

/** Why a report that has moved will not run, and what to do about it. */
export function reportCannotRun(b: BlockedReport): string[] {
  const [is, it] = b.layers.length === 1 ? ['is', 'it'] : ['are', 'them']
  return [
    // Not "can't see": an administrator sees every layer, and a report leaves that out.
    ...(b.layers.length > 0
      ? [
          `The report “${b.title}” will not run yet. A report has only its owner’s own access, and ` +
            `${listed(b.layers)} ${is} not shared with the new owner. ` +
            `Share ${it} with the new owner, then run the report.`,
        ]
      : []),
    ...(b.deleted_layers > 0
      ? [`The report “${b.title}” reads ${b.deleted_layers === 1 ? 'a layer that has' : 'layers that have'} been deleted. Edit it before it can run.`]
      : []),
  ]
}

/** The noun is the page's own: the Domains page and the Users page do not use the same one. */
export const picklistRenamed = (noun: 'picklist' | 'domain', old: string, now: string): string =>
  `The new owner already has a ${noun} called “${old}”, so this one is now “${now}”.`

/** What one transfer leaves to be read; empty when there is nothing, and the dialog can just close. */
export const afterTransfer = (r: TransferResult, name: string): string[] => [
  ...(r.blockedReport ? reportCannotRun(r.blockedReport) : []),
  ...(r.renamedTo ? [picklistRenamed('domain', name, r.renamedTo)] : []),
]
