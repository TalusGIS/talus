import type { ReactNode } from 'react'

/**
 * What a list shows when it has nothing in it, inside the list's own card: one line saying so, a
 * second line if it helps (what the list is for, or why a search found nothing), and the action that
 * would put the first thing there. The action is an outlined button: the page's filled button is in
 * its header.
 */
export default function EmptyState({
  title,
  detail,
  action,
  className,
}: {
  title: ReactNode
  detail?: ReactNode
  action?: ReactNode
  className?: string
}) {
  return (
    <div className={`empty-state${className ? ` ${className}` : ''}`}>
      <p className="empty-state__title">{title}</p>
      {detail != null && <p className="empty-state__detail">{detail}</p>}
      {action != null && action !== false && <div className="empty-state__action">{action}</div>}
    </div>
  )
}
