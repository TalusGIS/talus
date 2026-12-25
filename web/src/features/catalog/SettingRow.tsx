import type { ReactNode } from 'react'

import Fold from '@/components/Fold'

/**
 * One setting in Manage's Settings that takes effect the moment it is changed: its name and one line
 * at the left, the switch at the right. Anything longer than the line is folded under it.
 *
 * `checked` is null until the setting has been read. No switch is drawn until then: one drawn off
 * would say something that is not known to be so.
 */
export default function SettingRow({
  name,
  line,
  more,
  moreLabel,
  note,
  checked,
  disabled,
  onChange,
  error,
  children,
}: {
  name: string
  line: ReactNode
  /** The rest of the explanation, folded. */
  more?: ReactNode
  moreLabel?: string
  /** A sentence that stays in view under the row: why the switch cannot be used here. */
  note?: ReactNode
  checked: boolean | null
  disabled?: boolean
  onChange: (next: boolean) => void
  error?: string | null
  /** What belongs to this setting and is drawn under it. */
  children?: ReactNode
}) {
  return (
    <section className="modal__section setting">
      <label className="setting__row">
        <span className="setting__text">
          <span className="setting__name">{name}</span>
          <span className="setting__line">{line}</span>
        </span>
        {checked === null ? (
          !error && <span className="setting__wait">Loading…</span>
        ) : (
          <span className="switch setting__switch">
            <input
              type="checkbox"
              checked={checked}
              disabled={disabled}
              onChange={(e) => onChange(e.target.checked)}
            />
            <span className="switch__track" aria-hidden="true" />
          </span>
        )}
      </label>
      {note != null && <p className="modal__muted">{note}</p>}
      {more != null && <Fold label={moreLabel}>{more}</Fold>}
      {children}
      {error && <p className="modal__field-error">{error}</p>}
    </section>
  )
}
