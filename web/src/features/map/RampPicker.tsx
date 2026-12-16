import { RAMPS, rampPreview, type ColorRamp } from '@/features/map/ramps'

/** The row of color ramps, shared by the two kinds of style that have more than one color. */
export default function RampPicker({
  selected,
  flip,
  onPick,
}: {
  selected: string
  flip: boolean
  onPick: (ramp: ColorRamp, flip: boolean) => void
}) {
  const current = RAMPS.find((r) => r.name === selected)
  return (
    <div className="styles-panel__ramps">
      <span className="styles-panel__muted">Color ramp</span>
      <div className="styles-panel__ramps-row">
        {RAMPS.map((r) => (
          <button
            key={r.name}
            type="button"
            className={`styles-panel__ramp${selected === r.name ? ' is-selected' : ''}`}
            style={{ background: rampPreview(r) }}
            title={r.name}
            aria-label={`Apply ${r.name} ramp`}
            onClick={() => onPick(r, flip)}
          />
        ))}
        <label className="styles-panel__ramp-flip" title="Reverse the ramp">
          <input
            type="checkbox"
            checked={flip}
            disabled={!current}
            onChange={() => current && onPick(current, !flip)}
          />
          Flip
        </label>
      </div>
    </div>
  )
}
