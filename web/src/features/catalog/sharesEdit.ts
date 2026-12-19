import type { ShareGroup } from '@/lib/api'

/** The sharing of an item, as the server answers it. */
export interface StoredShares {
  organizationOnly: boolean
  publicAccess: boolean
  groups: ShareGroup[]
}

export type ShareTier = 'owner' | 'org' | 'public'

/** The one choice a sharing dialog shows for it: the broadest tier wins. */
export function tierOf(shares: StoredShares): ShareTier {
  return shares.publicAccess ? 'public' : shares.organizationOnly ? 'org' : 'owner'
}

/** The groups a sharing dialog shows ticked for it. */
export function groupsOf(shares: StoredShares): Set<string> {
  return new Set(shares.groups.map((g) => g.group_id))
}

/** What a save sends: what the dialog shows, and nothing else. The server replaces the whole sharing with it. */
export function asShown(
  tier: ShareTier,
  groups: ReadonlySet<string>,
): { organizationOnly: boolean; publicAccess: boolean; groups: string[] } {
  return { organizationOnly: tier === 'org', publicAccess: tier === 'public', groups: [...groups] }
}

/** Said when `sharingMoved`. */
export const SHARING_MOVED =
  'The sharing was changed after this was opened, so nothing was saved. This is how it stands now.'

/**
 * Has the sharing changed since this dialog read it, to something other than what the dialog shows? A dialog
 * can stay open for hours while somebody else changes the sharing, and its own last save may have been stored
 * although the answer was lost. Saving then would undo a change nobody here has seen, and leaving that change
 * in would save something other than what is on the screen. So each dialog reads the sharing again just before
 * it saves; if this is true it saves nothing, shows the sharing as it stands, and the person decides.
 */
export function sharingMoved(opened: StoredShares, tier: ShareTier, groups: ReadonlySet<string>, now: StoredShares): boolean {
  const key = (t: ShareTier, g: Iterable<string>): string => JSON.stringify([t, [...g].sort()])
  const current = key(tierOf(now), groupsOf(now))
  return current !== key(tierOf(opened), groupsOf(opened)) && current !== key(tier, groups)
}

/** The groups a dialog lists: the ones this person may share with, then any other the item is shared with. */
export function listedGroups<G extends { group_id: string }>(offered: readonly G[], sharedWith: readonly G[]): G[] {
  const have = new Set(offered.map((g) => g.group_id))
  return [...offered, ...sharedWith.filter((g) => !have.has(g.group_id))]
}
