import { CircleCheck, Info, OctagonAlert, TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'

export type CalloutTone = 'info' | 'success' | 'warning' | 'danger' | 'neutral'

const ICON = { info: Info, success: CircleCheck, warning: TriangleAlert, danger: OctagonAlert, neutral: Info }

/**
 * The one notice inside a page or a dialog: a tinted block with an edge, an icon at the left, an
 * optional title and a sentence or two. The tone says what kind of thing it is, and the icon says it
 * again for a reader who does not see the colour.
 *
 * A warning that guards an action (sharing with the public, backups kept on the same host) is a
 * callout and stays in view; it is never folded away with the explanatory text.
 */
export default function Callout({
  tone = 'info',
  title,
  role,
  ariaLabel,
  className,
  children,
}: {
  tone?: CalloutTone
  title?: ReactNode
  /** `status` for news of something that just happened, `alert` for a fault, `region` (with `ariaLabel`)
   *  for a question the page puts to the person. None for standing text. */
  role?: 'status' | 'alert' | 'region'
  ariaLabel?: string
  className?: string
  children?: ReactNode
}) {
  const Icon = ICON[tone]
  return (
    <div className={`callout callout--${tone}${className ? ` ${className}` : ''}`} role={role} aria-label={ariaLabel}>
      <Icon className="callout__icon" size={16} aria-hidden="true" />
      <div className="callout__text">
        {title != null && <p className="callout__headline">{title}</p>}
        {children}
      </div>
    </div>
  )
}
