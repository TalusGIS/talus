import type { ReactNode } from 'react'

import PageHeader from '@/components/PageHeader'
import { ADMIN_PAGES, type AdminPage } from '@/features/shell/adminPages'

/**
 * The head of an Admin page: the shared page head, with the page's group as the small label and
 * the rail's own name for the page as its title.
 *
 * `intro` is the one line that stays in view; `more` is the rest of the explanation, folded.
 */
export default function AdminHead({
  page,
  intro,
  more,
  actions,
}: {
  page: AdminPage
  intro?: ReactNode
  more?: ReactNode
  actions?: ReactNode
}) {
  const { group, label } = ADMIN_PAGES[page]
  return <PageHeader eyebrow={`Administration · ${group}`} title={label} intro={intro} more={more} actions={actions} />
}
