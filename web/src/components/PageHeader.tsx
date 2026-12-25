import type { ReactNode } from 'react'

import Fold from './Fold'

/**
 * The head of a page: a small label saying which part of the portal this is, the page's title, one
 * line of introduction, and at the right the page's actions (one of them filled, and that one only).
 *
 * `more` is the rest of the explanation, folded behind "How this works" at the end of the line.
 */
export default function PageHeader({
  eyebrow,
  title,
  intro,
  more,
  actions,
}: {
  eyebrow?: ReactNode
  title: ReactNode
  intro?: ReactNode
  more?: ReactNode
  actions?: ReactNode
}) {
  return (
    <header className="mp-header">
      <div className="mp-head">
        <div>
          {eyebrow != null && <p className="eyebrow">{eyebrow}</p>}
          <h1 className="mp-title">{title}</h1>
        </div>
        {actions != null && actions !== false && <div className="mp-head__actions">{actions}</div>}
      </div>
      {more != null ? (
        <Fold lead={intro} className="mp-intro">
          {more}
        </Fold>
      ) : (
        intro != null && <p className="mp-intro">{intro}</p>
      )}
    </header>
  )
}
