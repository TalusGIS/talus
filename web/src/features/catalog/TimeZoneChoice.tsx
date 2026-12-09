import { useState } from 'react'

import { zoneOptions, zoneQuestion } from './importTimeZone'

interface TimeZoneChoiceProps {
  /** The columns (or fields) whose times carry no zone, named in the question. */
  columns: string[]
  /** The chosen zone's name; the server checks it against its own list of zones. */
  value: string
  onChange: (zone: string) => void
  /** The browser's own zone, offered first. */
  browserZone: string
  disabled?: boolean
}

const OTHER = '__other__'

/** Which time zone a file's zoneless times are in: the browser's zone, UTC, or another typed by its
 * name (America/Chicago). Shown only when the file has such times; the answer goes with that import. */
export default function TimeZoneChoice({ columns, value, onChange, browserZone, disabled }: TimeZoneChoiceProps) {
  const offered = zoneOptions(browserZone)
  const [typing, setTyping] = useState(!offered.includes(value))
  return (
    <div className="sign-form__field">
      {/* A sentence, not a field label: shown as ordinary text, not in the label's capitals. */}
      <span className="zone-choice__question">{zoneQuestion(columns)}</span>
      <select
        aria-label="Time zone"
        value={typing ? OTHER : value}
        disabled={disabled}
        onChange={(e) => {
          if (e.target.value === OTHER) {
            setTyping(true)
          } else {
            setTyping(false)
            onChange(e.target.value)
          }
        }}
      >
        {offered.map((z) => (
          <option key={z} value={z}>{z === browserZone ? `${z} (this browser’s zone)` : z}</option>
        ))}
        <option value={OTHER}>Another zone…</option>
      </select>
      {typing && (
        <input
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value.trim())}
          placeholder="America/Chicago"
          aria-label="Time zone name"
        />
      )}
    </div>
  )
}
