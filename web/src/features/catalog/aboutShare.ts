import type { ShareLevel } from '@/lib/api'

/**
 * How the line under an item's name in Manage says the item is shared.
 *
 * What this dialog read is said. While that is being read again after something done in Open Data, the
 * row Manage was opened from is older than the change and is not said: the line says Public if Open Data
 * left the item public, and otherwise nothing until the read answers. Before anything was read or done,
 * the row's own.
 *
 * `after` is how Open Data left the item: undefined if nothing was done there, null if something was and
 * how it stands is not known.
 */
export function aboutShare(
  read: ShareLevel | null,
  after: { public: boolean } | null | undefined,
  row: ShareLevel | null | undefined,
): ShareLevel | null {
  if (read !== null) return read
  if (after === undefined) return row ?? null
  return after?.public ? 'public' : null
}
