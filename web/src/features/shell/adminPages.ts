/**
 * Admin's pages: which group of the rail each is in, and its name. The rail and each page's own
 * head both read this, so a page is never called one thing on the rail and another at its top.
 */
export const ADMIN_PAGES = {
  health: { group: 'Operations', label: 'Health' },
  backups: { group: 'Operations', label: 'Backups & recovery' },
  export: { group: 'Operations', label: 'Export everything' },
  maintenance: { group: 'Operations', label: 'Maintenance' },
  usage: { group: 'Operations', label: 'Usage' },
  users: { group: 'People', label: 'Users' },
  'service-accounts': { group: 'People', label: 'Service accounts' },
  notices: { group: 'Organization', label: 'Notices' },
  sharing: { group: 'Organization', label: 'Sharing & access' },
  home: { group: 'Organization', label: 'Home page' },
  connections: { group: 'Organization', label: 'Connections' },
  basemap: { group: 'Map data', label: 'Basemap' },
  geocoders: { group: 'Map data', label: 'Geocoders' },
  'database-sources': { group: 'Map data', label: 'Data sources' },
} as const

export type AdminPage = keyof typeof ADMIN_PAGES

/** The rail's groups, in the order drawn, each with its pages in the order drawn. */
export const ADMIN_GROUPS: ReadonlyArray<{ label: string; pages: AdminPage[] }> = (() => {
  const groups: { label: string; pages: AdminPage[] }[] = []
  for (const page of Object.keys(ADMIN_PAGES) as AdminPage[]) {
    const { group } = ADMIN_PAGES[page]
    const last = groups[groups.length - 1]
    if (last?.label === group) last.pages.push(page)
    else groups.push({ label: group, pages: [page] })
  }
  return groups
})()
