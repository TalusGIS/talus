// The Catalog's row for a reference, after its Details were saved in Manage.
import type { ExternalRef, ExternalRefSummary } from '@/lib/api'

/**
 * Lay what the server answered over the row as the list has it now. The answer is the reference
 * itself (its name, address, colour); what the list knows besides (how it is shared, whose it is,
 * whether it is starred) stays as the list has it, because Manage stays open after a save and those
 * may have been changed there since it opened.
 */
export function withRefUpdate(rows: ExternalRefSummary[] | null, updated: ExternalRef): ExternalRefSummary[] | null {
  return rows?.map((r) => (r.id === updated.id ? { ...r, ...updated } : r)) ?? rows
}
