// Who on the page holds unsaved work just now. An editor's guard and the map's say so here, so that
// something that takes the whole page away without going through the router (Sign out) can ask first.
// Kept apart from any screen so that the rule can be read, and tested, without a browser.

const holders = new Map<object, { what: string; unsaved: () => boolean }>()
let goingUntil = 0

/**
 * Say that a screen may hold unsaved work, and how to ask it. `what` is the thing in words ("dashboard",
 * "map"). What it gives back takes the screen off again.
 */
export function holdsWork(what: string, unsaved: () => boolean): () => void {
  const key = {}
  holders.set(key, { what, unsaved })
  return () => void holders.delete(key)
}

/** What holds unsaved work now, in words, or null when nothing does. */
export function unsavedNow(): string | null {
  for (const h of holders.values()) if (h.unsaved()) return h.what
  return null
}

/**
 * The person has been asked and chose to go: for the next few seconds a screen's own warning as the
 * page leaves is not given again. For a few seconds only: if the page does not leave after all, the
 * warnings are back.
 */
export function letGoOfWork(now: number = Date.now()): void {
  goingUntil = now + 15_000
}

/** Has the person just chosen to go, so that no warning is due? */
export const goingAnyway = (now: number = Date.now()): boolean => now < goingUntil
