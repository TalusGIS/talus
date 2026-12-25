import type { WebMapDefinition } from '@/lib/api'

/**
 * Draft autosave: the saveable definition of a SAVED map the caller can manage, snapshotted to this browser's
 * localStorage a moment after changes settle, and offered back on the next open of the same map (Restore /
 * Discard). It is a per-device convenience, not a server state: a crash, a tab closed past the leave warning, or
 * an expired session no longer loses the edits. v1 = saved maps only: a never-saved New Map has no identity to
 * reopen. Every access is try/catch'd: storage can be blocked, full, or private-window-empty, and the map must
 * render identically without it.
 *
 * Filed by PERSON and map. A draft outlives its owner's sign-out on purpose, so that it is there when they come
 * back; on a computer several people use, the next one who may edit the map must not be offered it as their own.
 */
export interface MapDraft {
  savedAt: string
  definition: WebMapDefinition
}

const DRAFT_MAX_BYTES = 2 * 1024 * 1024 // a sketch-heavy map past this is just not drafted (quota is ~5 MB)
const draftKey = (person: string, mapId: string): string => `talus:mapDraftOf:${person}:${mapId}`

/**
 * Does this drawing of a map keep a draft at all? Only the map page, for a saved map its signed-in opener
 * may save. A map drawn inside something else (a story's stage, a dashboard's widget, an embed) is changed by
 * what is around it: a story step shows its own layers, a dashboard's filter narrows a layer. Those are not
 * edits of the map and cannot be saved from there, so nothing of them is kept, and a draft the person does
 * have, from the map page, is neither offered there nor cleared.
 */
export function keepsDraft(map: { embed: boolean; saved: boolean; editable: boolean; signedIn: boolean }): boolean {
  return !map.embed && map.saved && map.editable && map.signedIn
}

export function readDraft(person: string | undefined, mapId: string): MapDraft | null {
  if (!person) return null
  try {
    const raw = localStorage.getItem(draftKey(person, mapId))
    if (!raw) return null
    const d = JSON.parse(raw) as { savedAt?: unknown; definition?: unknown }
    if (typeof d.savedAt !== 'string' || !d.definition || typeof d.definition !== 'object') return null
    return { savedAt: d.savedAt, definition: d.definition as WebMapDefinition }
  } catch {
    return null
  }
}

export function writeDraft(person: string | undefined, mapId: string, definition: WebMapDefinition): void {
  if (!person) return
  try {
    const raw = JSON.stringify({ savedAt: new Date().toISOString(), definition })
    if (raw.length > DRAFT_MAX_BYTES) return
    localStorage.setItem(draftKey(person, mapId), raw)
  } catch {
    // storage blocked or full — the leave warning still stands; nothing else changes
  }
}

export function clearDraft(person: string | undefined, mapId: string): void {
  if (!person) return
  try {
    localStorage.removeItem(draftKey(person, mapId))
  } catch {
    // nothing to clear
  }
}

/**
 * Drafts an earlier release stored, filed by map alone. Nobody can tell whose they are, so they are offered to
 * nobody, and removed as the portal starts rather than left in the browser for ever.
 */
export function dropUnnamedDrafts(): void {
  try {
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const key = localStorage.key(i)
      if (key?.startsWith('talus:mapDraft:')) localStorage.removeItem(key)
    }
  } catch {
    // storage blocked: there is nothing this could remove
  }
}
