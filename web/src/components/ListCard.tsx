import type { ReactNode } from 'react'

import Fold from './Fold'

/**
 * A named list in a card: at the left of its head the list's name and one line saying what it is,
 * at the right the act that adds to it, and under the head the list itself.
 *
 * `more` is the rest of the explanation, folded behind the end of the line.
 */
export default function ListCard({
  title,
  line,
  more,
  action,
  children,
}: {
  title: string
  line?: ReactNode
  more?: ReactNode
  action?: ReactNode
  children?: ReactNode
}) {
  return (
    <section className="list-card" aria-label={title}>
      <header className="list-card__head">
        <div className="list-card__about">
          <h2 className="list-card__title">{title}</h2>
          {more != null ? (
            <Fold lead={line} className="list-card__line">
              {more}
            </Fold>
          ) : (
            line != null && <p className="list-card__line">{line}</p>
          )}
        </div>
        {action != null && action !== false && <div className="list-card__action">{action}</div>}
      </header>
      <div className="list-card__body">{children}</div>
    </section>
  )
}
