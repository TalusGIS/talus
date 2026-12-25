import { useEffect, useRef, useState } from 'react'

import { ApiError, fetchOrgSettings, fetchShareableGroups } from '@/lib/api'
import type { ShareGroup, ShareLevel } from '@/lib/api'
import { useIsAdmin } from '@/lib/auth/roles'
import { readFault } from '@/lib/readFault'

import { shareBadgeLevel } from './SharingSection'
import { asShown, groupsOf, SHARING_MOVED, sharingMoved, tierOf, type ShareTier, type StoredShares } from './sharesEdit'

/** What a save sends: the sharing as the screen shows it. */
export type SharesToSave = ReturnType<typeof asShown>

/** The sharing of one item while its Manage is open: what was read, what is chosen, and the saving of it. */
export interface Sharing {
  /** The groups this person may share with. null until read. */
  groups: ShareGroup[] | null
  /** The sharing as it stood when it was last read or saved. null until read, and again while it is re-read. */
  shared: StoredShares | null
  /** Both have been read: the choices may be shown. Shown without, they would be untrue. */
  ready: boolean
  /** The one tier chosen; groups are added on top of it. */
  level: ShareTier
  selected: Set<string>
  setLevel: (level: ShareTier) => void
  toggleGroup: (id: string) => void
  /** The organization allows public sharing at all. */
  publicEnabled: boolean
  /** This person may turn public sharing on or off (the server decides again on every save). */
  mayTogglePublic: boolean
  /** This person may hand the item to another owner. */
  canTransfer: boolean
  /** Why the read failed; cleared by the next good one. */
  loadError: string | null
  /** Why the save stored nothing. */
  error: string | null
  setError: (error: string | null) => void
  saving: boolean
  /** What is chosen is not what is stored. */
  dirty: boolean
  /** The last save stored what is shown, and nothing has been chosen since. */
  saved: boolean
  /** Put the choices back to what is stored. */
  reset: () => void
  /** Read again after a failed read. */
  retry: () => void
  /** Something else changed the sharing (publishing to Open Data makes an item public): drop what was read and read again. */
  reread: () => void
  /**
   * Save what is shown. `after` runs once it is stored, while the save still counts as running. True if
   * it was stored; false if nothing was (the sharing had been changed meanwhile, or the save failed), in
   * which case `error` says why.
   */
  save: (after?: (stored: StoredShares, tier: ShareTier) => Promise<void> | void) => Promise<boolean>
}

/**
 * The reading and saving of an item's sharing, the same for every kind of item; the caller says how
 * this kind is read and written.
 *
 * Kept by the frame's owner, not by the Sharing section, because other sections rest on it: Open Data
 * and Metadata need to know whether public sharing is on, the line under the item's name shows how it
 * is shared, and a choice not yet saved must still be there after a look at another section.
 */
export function useSharing({
  id,
  accessToken,
  read,
  write,
  onSharesChange,
  tellOnRead = false,
  noPublic = false,
}: {
  id: string
  accessToken: string
  read: (id: string, accessToken: string) => Promise<StoredShares>
  write: (id: string, shares: SharesToSave, accessToken: string) => Promise<StoredShares>
  /** The Catalog row's badge follows what is stored. */
  onSharesChange?: (level: ShareLevel) => void
  /** Also tell the row what each read found: for an item whose sharing another section can change. */
  tellOnRead?: boolean
  /** This kind of item is never public (a field project may carry an access token): the public tier is
   *  never the one chosen here, whatever is read. The server refuses it as well. */
  noPublic?: boolean
}): Sharing {
  const isAdmin = useIsAdmin()
  const [groups, setGroups] = useState<ShareGroup[] | null>(null)
  const [level, setLevel] = useState<ShareTier>('owner')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [publicEnabled, setPublicEnabled] = useState(false)
  const [nonadminMayPublic, setNonadminMayPublic] = useState(false)
  const [nonadminMayTransfer, setNonadminMayTransfer] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [shared, setShared] = useState<StoredShares | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)

  const tierFor = (shares: StoredShares): ShareTier => {
    const tier = tierOf(shares) // the broadest tier wins: public, then organization, then owner
    return noPublic && tier === 'public' ? (shares.organizationOnly ? 'org' : 'owner') : tier
  }

  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    if (loadedFor.current === id) return // a renewed sign-in must not undo a choice not yet saved
    let active = true
    Promise.all([read(id, accessToken), fetchShareableGroups(accessToken), fetchOrgSettings(accessToken)])
      .then(([shares, available, org]) => {
        if (!active) return
        loadedFor.current = id
        setLoadError(null)
        setShared(shares)
        if (tellOnRead) onSharesChange?.(shareBadgeLevel(shares))
        setLevel(tierFor(shares))
        setSelected(groupsOf(shares))
        setGroups(available)
        setPublicEnabled(org.publicAnonAccessEnabled)
        setNonadminMayPublic(org.nonadminCanSharePublic)
        setNonadminMayTransfer(org.nonadminCanTransferOwnership)
      })
      .catch((e) => active && setLoadError(readFault(e)))
    return () => {
      active = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- read, write and onSharesChange are the caller's own, new on every drawing
  }, [id, accessToken, attempt])

  function toggleGroup(group: string): void {
    setSaved(false)
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(group)) next.delete(group)
      else next.add(group)
      return next
    })
  }

  function show(shares: StoredShares): void {
    setShared(shares)
    setLevel(tierFor(shares))
    setSelected(groupsOf(shares))
  }

  async function save(after?: (stored: StoredShares, tier: ShareTier) => Promise<void> | void): Promise<boolean> {
    if (shared === null) return false
    setSaving(true)
    setSaved(false)
    setError(null)
    try {
      // Read it again first: saving over a change nobody here has seen would undo it (sharesEdit).
      const now = await read(id, accessToken)
      if (sharingMoved(shared, level, selected, now)) {
        show(now)
        onSharesChange?.(shareBadgeLevel(now))
        setError(SHARING_MOVED)
        setSaving(false)
        return false
      }
      const stored = await write(id, asShown(level, selected), accessToken)
      // The row's badge from the server's own answer, before anything that follows the save.
      onSharesChange?.(shareBadgeLevel(stored))
      await after?.(stored, level)
      show(stored)
      setSaving(false)
      setSaved(true)
      return true
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
      setSaving(false)
      return false
    }
  }

  const chosen = (tier: ShareTier, among: Iterable<string>): string => JSON.stringify([tier, [...among].sort()])
  const dirty = shared !== null && chosen(level, selected) !== chosen(tierFor(shared), groupsOf(shared))

  return {
    groups,
    shared,
    ready: groups !== null && shared !== null,
    level,
    selected,
    setLevel: (tier) => {
      setSaved(false)
      setLevel(tier)
    },
    toggleGroup,
    dirty,
    saved: saved && !dirty,
    reset: () => {
      setError(null)
      if (shared !== null) show(shared)
    },
    publicEnabled: !noPublic && publicEnabled,
    mayTogglePublic: !noPublic && (isAdmin || nonadminMayPublic),
    canTransfer: isAdmin || nonadminMayTransfer,
    loadError,
    error,
    setError,
    saving,
    retry: () => {
      setLoadError(null)
      setAttempt((n) => n + 1)
    },
    reread: () => {
      loadedFor.current = null
      setShared(null) // no choices until it has been read again
      setAttempt((n) => n + 1)
    },
    save,
  }
}
