/** What the Edit details form of a group holds. */
export interface GroupForm {
  name: string
  summary: string
  protect: boolean
}

/**
 * What a save of that form sends: only what was changed in it. The server leaves alone what is not sent,
 * and the form may have been open for a while; sending all of it put an older name back, and switched off
 * a protection somebody else had turned on meanwhile. An emptied summary is a change. Null = no change.
 */
export function groupEdit(
  opened: GroupForm,
  form: GroupForm,
): { displayName?: string; summary?: string; deleteProtected?: boolean } | null {
  const patch = {
    ...(form.name.trim() !== opened.name.trim() ? { displayName: form.name.trim() } : {}),
    ...(form.summary.trim() !== opened.summary.trim() ? { summary: form.summary.trim() } : {}),
    ...(form.protect !== opened.protect ? { deleteProtected: form.protect } : {}),
  }
  return Object.keys(patch).length > 0 ? patch : null
}
