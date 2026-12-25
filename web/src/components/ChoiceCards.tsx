import type { ReactNode } from 'react'

export interface Choice<T extends string> {
  value: T
  /** The choice's name. */
  title: ReactNode
  /** One line under it: what choosing this leads to. */
  detail?: ReactNode
  icon?: ReactNode
  disabled?: boolean
}

/**
 * One choice out of a few, each drawn as a card with its name and a line saying what it leads to: the
 * first question of a wizard ("what kind?", "from where?"). Underneath it is an ordinary group of
 * radio buttons, so the arrow keys move the choice and Tab passes the group as one stop.
 *
 * `name` must differ between two groups on one screen; it is what makes the buttons one group.
 */
export default function ChoiceCards<T extends string>({
  label,
  name,
  choices,
  value,
  onChange,
  disabled = false,
}: {
  /** What is being chosen, for a screen reader; the step's heading usually says it to the eye. */
  label: string
  name: string
  choices: Choice<T>[]
  value: T
  onChange: (value: T) => void
  disabled?: boolean
}) {
  return (
    <div className="choices" role="radiogroup" aria-label={label}>
      {choices.map((c) => {
        const off = disabled || c.disabled === true
        return (
          <label key={c.value} className={`choice${c.value === value ? ' is-on' : ''}${off ? ' is-off' : ''}`}>
            <input
              type="radio"
              name={name}
              value={c.value}
              checked={c.value === value}
              disabled={off}
              onChange={() => onChange(c.value)}
            />
            {c.icon != null && <span className="choice__icon">{c.icon}</span>}
            <span className="choice__text">
              <span className="choice__title">{c.title}</span>
              {c.detail != null && <span className="choice__detail">{c.detail}</span>}
            </span>
          </label>
        )
      })}
    </div>
  )
}
