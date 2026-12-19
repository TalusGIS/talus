import type { ExternalRef, ExternalRefPayload } from '@/lib/api'

/** What the Details form holds. */
export interface RefForm {
  title: string
  description: string
  url: string
  where: string
  color: string
}

/**
 * What a save of the Details form sends. The server replaces the whole reference, and the form may have
 * been filled from a list read a while ago; so only what was changed in the form is taken from it, and
 * everything else is as the reference stands NOW. Without this, correcting a title put an older address
 * back, for every map that uses the reference.
 */
export function refEdit(opened: RefForm, form: RefForm, now: ExternalRef, colored: boolean): ExternalRefPayload {
  const changed = (key: keyof RefForm): boolean => form[key].trim() !== opened[key].trim()
  const where = changed('where') ? form.where.trim() : (now.where ?? '')
  const color = changed('color') ? form.color : now.color
  return {
    title: changed('title') ? form.title.trim() : now.title,
    description: changed('description') ? form.description.trim() || null : now.description,
    url: changed('url') ? form.url.trim() : now.url,
    geometryType: now.geometryType ?? null,
    ...(colored && color ? { color } : {}),
    ...(where ? { where } : {}),
  }
}
