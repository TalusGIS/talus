import { ChevronDown, ChevronUp } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'

let folds = 0

/**
 * Explanatory text, folded: one line stays in view and "How this works" opens the rest. Controls and
 * content are never put in here, only the explanation of them, so that a screen opens on what a
 * person came to do and the reasons are one click away.
 *
 * `lead` is the line that stays. The toggle sits at its end, as part of the sentence.
 */
export default function Fold({
  lead,
  label = 'How this works',
  startOpen = false,
  className,
  children,
}: {
  lead?: ReactNode
  label?: string
  startOpen?: boolean
  className?: string
  children: ReactNode
}) {
  const [open, setOpen] = useState(startOpen)
  const id = useRef('')
  if (!id.current) id.current = `fold-${++folds}`
  const Icon = open ? ChevronUp : ChevronDown
  return (
    <div className={`fold${className ? ` ${className}` : ''}`}>
      <p className="fold__line">
        {lead}
        {lead != null && ' '}
        <button
          type="button"
          className="fold__toggle"
          aria-expanded={open}
          aria-controls={id.current}
          onClick={() => setOpen((o) => !o)}
        >
          {label}
          <Icon size={14} aria-hidden="true" />
        </button>
      </p>
      {/* Kept on the page while folded, so the toggle always names something that exists. */}
      <div id={id.current} className="fold__body" hidden={!open}>
        {children}
      </div>
    </div>
  )
}
