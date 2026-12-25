import type { ShareLevel } from '@/lib/api'

/** Whose items a list of the Catalog shows. "Shared with me" is what the person can see and does not own. */
export type Scope = 'all' | 'owned' | 'shared'

export const SCOPES: { key: Scope; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'owned', label: 'Owned by me' },
  { key: 'shared', label: 'Shared with me' },
]

/** The share-status filter: 'all' or one specific share level. */
export type ShareFilter = 'all' | ShareLevel

/**
 * An empty list's message, as its two parts. The first sentence says that the list is empty, and why
 * under these filters; where there is a second, it says how the first thing gets there. A name the
 * person searched for is quoted in the message and may hold a full stop of its own: such a message
 * is one part.
 */
export function emptyParts(message: string): { title: string; detail?: string } {
  const quote = message.indexOf('“')
  const stop = message.indexOf('. ')
  if (stop === -1 || (quote !== -1 && quote < stop)) return { title: message }
  return { title: message.slice(0, stop + 1), detail: message.slice(stop + 2) }
}

/** Does an item's share level satisfy the active share-status filter? A null/absent level (an
 * OpenFGA hiccup that left shareLevel unset) matches ONLY 'all'. */
export function matchesShare(level: string | null | undefined, filter: ShareFilter): boolean {
  return filter === 'all' || level === filter
}

/** Apply the shared catalog filters (★ favorites, share-status, name search) and the Modified sort
 * to a list of catalog rows. Every kind of item carries `shareLevel` and `updated_at`, and those
 * with stars carry `favorite`, so one helper serves every list. A share level the list was given as
 * plain text is compared as it is. `updated_at` is ISO-8601, which sorts correctly
 * lexically, so the raw strings compare directly (no Date parsing). The search is the same
 * case-insensitive name substring match as the map's Add Layers panel; each list passes its own
 * `name` accessor since the display-name field differs per item type. Returns a NEW array — never
 * mutates the input. */
export function filterAndSort<T extends { favorite?: boolean; shareLevel?: string | null; updated_at: string }>(
  items: T[],
  favoritesOnly: boolean,
  shareFilter: ShareFilter,
  sortDesc: boolean,
  query: string,
  name: (it: T) => string,
): T[] {
  return items
    .filter(
      (it) =>
        (!favoritesOnly || it.favorite) &&
        matchesShare(it.shareLevel, shareFilter) &&
        (!query || name(it).toLowerCase().includes(query)),
    )
    .sort((a, b) =>
      sortDesc ? b.updated_at.localeCompare(a.updated_at) : a.updated_at.localeCompare(b.updated_at),
    )
}

/** Share-status labels — the tooltip/aria text behind each share-status icon (Talus 36; was the
 * text-pill label pre-T36). 'owner' = private. Also feeds the share-filter empty-state copy. */
export const SHARE_LABEL: Record<string, string> = {
  owner: 'Owner',
  organization: 'Organization',
  groups: 'Groups',
  public: 'Public',
}
