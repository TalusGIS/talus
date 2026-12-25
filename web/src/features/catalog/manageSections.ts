/** A part of Manage: one thing about an item that its owner looks after. */
export type ManageSectionId =
  | 'sharing'
  | 'opendata'
  | 'metadata'
  | 'details'
  | 'file'
  | 'fields'
  | 'relates'
  | 'views'
  | 'usein'
  | 'settings'

export interface ManageSection {
  id: ManageSectionId
  label: string
  /** Sections that belong together share a number; the list draws a rule where it changes. */
  group: number
}

// One order for every kind of item, so that a section is in the same place whatever is being managed.
// Who can see the item comes first; then what it is and holds; then taking it elsewhere; then the
// switches and the acts that are rarely wanted.
const ORDER: ManageSection[] = [
  { id: 'sharing', label: 'Sharing', group: 0 },
  { id: 'opendata', label: 'Open Data', group: 0 },
  { id: 'metadata', label: 'Metadata', group: 1 },
  { id: 'details', label: 'Details', group: 1 },
  { id: 'file', label: 'Project file', group: 1 },
  { id: 'fields', label: 'Fields', group: 1 },
  { id: 'relates', label: 'Relates', group: 1 },
  { id: 'views', label: 'Views', group: 1 },
  { id: 'usein', label: 'Use in…', group: 2 },
  { id: 'settings', label: 'Settings', group: 3 },
]

/**
 * The sections an item has, in the order they are listed. Sharing and Settings are always there; the
 * rest are named by the caller, which knows what kind of item it is managing.
 */
export function sectionsFor(has: Partial<Record<ManageSectionId, boolean>>): ManageSection[] {
  return ORDER.filter((s) => s.id === 'sharing' || s.id === 'settings' || has[s.id] === true)
}

/** The section to open on: the one asked for if the item has it, otherwise the first. */
export function openOn(sections: ManageSection[], wanted: ManageSectionId | undefined): ManageSectionId {
  return sections.some((s) => s.id === wanted) ? (wanted as ManageSectionId) : sections[0].id
}

/** Whether a rule is drawn above the section at `i`: it starts a new group. */
export const startsGroup = (sections: ManageSection[], i: number): boolean =>
  i > 0 && sections[i - 1].group !== sections[i].group

/**
 * How an item is shared, in the line under its name. The Catalog's filter calls the first of these
 * "Owner", which beside "Owned by you" says nothing.
 */
export const SHARED_AS: Record<'owner' | 'groups' | 'organization' | 'public', string> = {
  owner: 'Not shared',
  groups: 'Shared with groups',
  organization: 'Shared with the organization',
  public: 'Public',
}
