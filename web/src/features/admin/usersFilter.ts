/** Which role the list is narrowed to: every role, one role's stored name, or the people whose role is not known. */
export type RoleFilter = '' | 'unknown' | (string & {})

interface Findable {
  display_name: string
  username: string
  email: string
  role: string | null
}

/** Is this person among those the search box and the role filter leave in the list? */
export function userMatches(u: Findable, query: string, role: RoleFilter): boolean {
  if (role === 'unknown' ? u.role !== null : role !== '' && u.role !== role) return false
  const q = query.trim().toLowerCase()
  if (q === '') return true
  return [u.display_name, u.username, u.email].some((field) => field.toLowerCase().includes(q))
}
