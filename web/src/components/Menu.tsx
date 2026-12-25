import { Ellipsis } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import { actsOf, heldAct, isInside, opensUp } from './menuDom'

/**
 * A button that opens a short list of acts, for a row that has more acts than it has room to show.
 * The children are the acts: each a `MenuItem`, or anything that draws a button with
 * `role="menuitem"`. `MenuRule` draws a line between two groups of them.
 *
 * The list stays on the page while it is shut, only out of sight, and nothing inside it is drawn
 * then. So an act must not draw a dialog of its own here: the dialog would be hidden with the list
 * the moment the act was chosen, and still hold the keyboard. An act tells the page, and the page
 * draws the dialog (as Admin ▸ Users does for every act of its rows).
 *
 * Keyboard: Enter or Space opens it with the first act in hand; the arrow keys, Home and End move
 * between the acts; Escape closes it and gives the keyboard back to the button; Tab closes it.
 * Choosing an act gives the keyboard to the button too: the act is out of sight by then, and a dialog
 * the act opens gives the keyboard back, when it closes, to whatever had it when it opened.
 */
export default function Menu({
  label,
  disabled,
  children,
}: {
  /** What the button is for, in words: it shows only three dots. */
  label: string
  disabled?: boolean
  children: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [up, setUp] = useState(false)
  const root = useRef<HTMLSpanElement | null>(null)
  const button = useRef<HTMLButtonElement | null>(null)
  const list = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) return
    setUp(opensUp(button.current, list.current))
    actsOf(list.current)[0]?.focus()
    const away = (e: MouseEvent): void => {
      if (!isInside(root.current, e.target)) setOpen(false)
    }
    document.addEventListener('mousedown', away)
    return () => document.removeEventListener('mousedown', away)
  }, [open])

  function shut(backToButton: boolean): void {
    setOpen(false)
    if (backToButton) button.current?.focus()
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>): void {
    if (e.key === 'Escape') {
      // The list's own: a dialog around it must not close on the same press.
      e.stopPropagation()
      e.preventDefault()
      shut(true)
      return
    }
    if (e.key === 'Tab') {
      setOpen(false)
      return
    }
    const all = actsOf(list.current)
    const now = heldAct(all)
    const to =
      e.key === 'ArrowDown' ? (now + 1) % all.length
      : e.key === 'ArrowUp' ? (now - 1 + all.length) % all.length
      : e.key === 'Home' ? 0
      : e.key === 'End' ? all.length - 1
      : -1
    if (to < 0 || all.length === 0) return
    e.preventDefault()
    all[to].focus()
  }

  return (
    <span className="menu" ref={root}>
      <button
        type="button"
        ref={button}
        className={`btn btn--sm menu__button${disabled ? ' is-disabled' : ''}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={label}
        title={label}
        // Off, but without the `disabled` attribute: a button loses the keyboard the moment it gets
        // that attribute, and an act chosen here (which puts the keyboard on this button) is often
        // what turns the menu off while it works.
        aria-disabled={disabled || undefined}
        onClick={() => {
          if (!disabled) setOpen((o) => !o)
        }}
      >
        <Ellipsis size={16} aria-hidden="true" />
      </button>
      {/* Choosing an act closes the list: the press reaches here after the act's own handler. */}
      <div
        ref={list}
        role="menu"
        aria-label={label}
        className={`menu__list${up ? ' menu__list--up' : ''}`}
        hidden={!open}
        onKeyDown={onKeyDown}
        onClick={(e) => {
          if ((e.target as HTMLElement).closest?.('[role="menuitem"]')) shut(true)
        }}
      >
        {children}
      </div>
    </span>
  )
}

/** One act in a menu. `danger` is for an act that takes something away. */
export function MenuItem({
  onSelect,
  danger,
  disabled,
  children,
}: {
  onSelect: () => void
  danger?: boolean
  disabled?: boolean
  children: ReactNode
}) {
  return (
    <button
      type="button"
      role="menuitem"
      className={`menu__item${danger ? ' menu__item--danger' : ''}`}
      disabled={disabled}
      onClick={onSelect}
    >
      {children}
    </button>
  )
}

/** A line between two groups of acts. */
export function MenuRule() {
  return <div className="menu__rule" role="separator" />
}
