import { ChevronLeft } from 'lucide-react'
import { Link } from 'react-router'

/**
 * The way back from one item's page to the list it is in, written where a page head's small label
 * goes: "‹ Dashboards". A page reached from a list should lead back to it without the browser's Back.
 *
 * Draw it only for someone who has the list to go back to: a page that anyone with the link may open
 * (a shared dashboard, a public story) has no list for a visitor who is not signed in.
 */
export default function BackToList({ to, label }: { to: string; label: string }) {
  return (
    <Link to={to}>
      <ChevronLeft size={12} aria-hidden="true" />
      {label}
    </Link>
  )
}
