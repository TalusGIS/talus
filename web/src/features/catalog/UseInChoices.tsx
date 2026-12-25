import { useEffect, useRef, type ReactNode } from 'react'
import { ArrowLeft } from 'lucide-react'

import Fold from '@/components/Fold'

/** One way of using an item somewhere else: in a desktop app, a script, or as a copy. */
export interface UseInGoal<G extends string> {
  id: G
  label: string
  /** One line under it: what the person gets. */
  hint: string
  /** Why it cannot be chosen for this item; it is then shown and not offered. */
  unavailable?: string
}

/**
 * "Use in…", for a layer and for a raster: it opens on the ways there are, since that choice is what
 * the person came for. How connecting works is one line, with the rest folded. A way chosen shows its
 * steps in the same place, with the way back to the choices above them; the steps name themselves.
 *
 * It has no buttons of its own for leaving: it is drawn inside something that closes (a section of
 * Manage, or the dialog the Catalog's row opens).
 */
export default function UseInChoices<G extends string>({
  lead,
  how,
  goals,
  goal,
  onGoal,
  backLabel,
  children,
}: {
  /** The one line that stays in view above the choices. */
  lead: ReactNode
  /** The explanation, folded behind "How connecting works". */
  how: ReactNode
  goals: UseInGoal<G>[]
  /** The way chosen; null while choosing. */
  goal: G | null
  onGoal: (goal: G | null) => void
  /** The way back to the choices, e.g. "All ways to use this layer". */
  backLabel: string
  /** The steps of the way chosen. */
  children?: ReactNode
}) {
  // Choosing a way, and going back, each take away the button that was pressed. The keyboard must not
  // be left on nothing: it goes to the way back, and from there to the way it came from.
  const back = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const was = useRef<G | null>(goal)
  useEffect(() => {
    const before = was.current
    if (before === goal) return
    was.current = goal
    if (goal !== null) back.current?.focus()
    else list.current?.querySelector<HTMLButtonElement>(`[data-way="${before}"]`)?.focus()
  }, [goal])

  if (goal !== null) {
    return (
      <>
        <p className="use-in__back">
          <button ref={back} type="button" className="btn btn--sm btn--ghost" onClick={() => onGoal(null)}>
            <ArrowLeft size={14} aria-hidden="true" />
            {backLabel}
          </button>
        </p>
        {children}
      </>
    )
  }
  return (
    <>
      <Fold lead={lead} label="How connecting works" className="use-in__how">
        {how}
      </Fold>
      <div ref={list} className="use-in__goals" role="group" aria-label="Ways to use it">
        {goals.map((g) => (
          <button
            key={g.id}
            type="button"
            className="use-in__goal"
            data-way={g.id}
            disabled={g.unavailable !== undefined}
            title={g.unavailable}
            onClick={() => onGoal(g.id)}
          >
            <span className="use-in__goal-label">{g.label}</span>
            <span className="use-in__goal-hint">{g.unavailable ?? g.hint}</span>
          </button>
        ))}
      </div>
    </>
  )
}
