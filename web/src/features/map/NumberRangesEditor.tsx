import { useEffect, useRef, useState } from 'react'

import { ApiError, fetchNumberRanges } from '@/lib/api'
import type { RendererBreak, SymbolizableField } from '@/lib/api'
import { defaultRowLabel, holdsNumbers, rangeLabel, rangesProblem } from '@/features/map/legendRows'
import {
  describeNumbers,
  keptSelectors,
  notANumberNote,
  nothingToDivide,
  readFailed,
  readNumberBox,
  type Grouping,
  type Selectors,
} from '@/features/map/rangeEditorModel'
import { RAMPS, rampColors } from '@/features/map/ramps'
import RampPicker from '@/features/map/RampPicker'

/** What the panel saves for a layer colored by number range. */
export interface RangesDraft {
  field: string
  breaks: RendererBreak[]
  defaultColor: string
}

const DEFAULT_RANGES = 5
const MIN_RANGES = 2
const MAX_RANGES = 10
const DEFAULT_RAMP = RAMPS.find((r) => r.name === 'Viridis') ?? RAMPS[0]

/** A number box that reports on Enter or on leaving it, not on every key: each report may ask the
 *  server, and half a number is not one. Empty means none where `optional`, else it is put back. Text
 *  that is not a number is put back too, and `onNotANumber` is told, so the box can be explained. */
function NumberBox({
  value,
  label,
  optional = false,
  placeholder,
  onCommit,
  onNotANumber,
}: {
  value: number | null
  label: string
  optional?: boolean
  placeholder?: string
  onCommit: (v: number | null) => void
  onNotANumber?: (notANumber: boolean) => void
}) {
  const shown = value === null ? '' : String(value)
  const [text, setText] = useState(shown)
  useEffect(() => setText(shown), [shown])
  function commit(box: HTMLInputElement): void {
    const read = readNumberBox(text, box.validity.badInput, optional, value)
    if (read.kind === 'commit') {
      onNotANumber?.(false)
      onCommit(read.value)
    } else if (read.kind === 'put-back' || read.kind === 'not-a-number') {
      // Set on the box as well: text that is not a number already reads as '', so with no number before
      // it React would find nothing to change and leave the text showing.
      box.value = shown
      setText(shown)
      if (read.kind === 'not-a-number') onNotANumber?.(true)
    }
  }
  return (
    <input
      type="number"
      step="any"
      className="styles-panel__edge"
      value={text}
      placeholder={placeholder}
      aria-label={label}
      onChange={(e) => {
        setText(e.target.value)
        onNotANumber?.(false)
      }}
      onBlur={(e) => commit(e.currentTarget)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') commit(e.currentTarget)
      }}
    />
  )
}

export default function NumberRangesEditor({
  layerId,
  accessToken,
  fields,
  fieldsError,
  fieldLabel,
  value,
  savedDefaultLabel,
  onChange,
  onReading,
}: {
  layerId: string
  accessToken: string
  fields: SymbolizableField[] | null
  fieldsError: string | null
  fieldLabel: (field: string) => string
  value: RangesDraft
  savedDefaultLabel: string | null
  onChange: (next: RangesDraft) => void
  /** true while the ranges on screen are about to be replaced: they must not be saved */
  onReading: (reading: boolean) => void
}) {
  const { field, breaks, defaultColor } = value
  // What the person ASKED for, kept apart from the ranges: until the answer arrives the two differ, and
  // a second question asked meanwhile must carry the start that was just typed.
  const [start, setStart] = useState<number | null>(breaks[0]?.min ?? null)
  const [count, setCount] = useState(breaks.length || DEFAULT_RANGES)
  const [grouping, setGrouping] = useState<Grouping>(breaks.length ? 'typed' : 'groups')
  // What made the ranges on screen. The two selectors show what was asked while an answer is awaited, and
  // go back to this, or to the ranges themselves, when the answer is given up (keptSelectors).
  const settled = useRef<Selectors>({ grouping, count })
  const [rampName, setRampName] = useState(breaks.length ? '' : DEFAULT_RAMP.name)
  const [flip, setFlip] = useState(false)
  const [loading, setLoading] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [warning, setWarning] = useState<string | null>(null)
  // the start box was last given text that is not a number, which was put back
  const [startNotANumber, setStartNotANumber] = useState(false)
  // Only the latest question counts: a slow answer for the last field must not replace this one's.
  const asked = useRef(0)
  const numberFields = fields?.filter(holdsNumbers) ?? null

  /** Colors for n ranges: the chosen ramp, or the colors already there stretched over n. */
  function colorsFor(n: number): string[] {
    const ramp = RAMPS.find((r) => r.name === rampName)
    if (ramp) return rampColors(ramp, n, flip)
    if (breaks.length === n) return breaks.map((b) => b.color)
    const from = breaks.length >= 2 ? { ...DEFAULT_RAMP, colors: breaks.map((b) => b.color) } : DEFAULT_RAMP
    return rampColors(from, n, false)
  }

  async function divide(ask: { field: string; classes: number; method: 'groups' | 'steps'; start: number | null }): Promise<void> {
    const mine = ++asked.current
    setGrouping(ask.method)
    setStart(ask.start)
    setReading(true)
    setWarning(null)
    try {
      const res = await fetchNumberRanges(layerId, ask.field, ask, accessToken)
      if (mine !== asked.current) return
      settled.current = { grouping: ask.method, count: ask.classes }
      setNote(describeNumbers(res, ask.start))
      if (res.edges.length === 0) {
        setWarning(nothingToDivide(res, ask.start, ask.method))
        // the start stays in its box, so it can be corrected
        onChange({ field: ask.field, breaks: [], defaultColor })
        return
      }
      const mins = [ask.start, ...res.edges]
      if (mins.length < ask.classes)
        setWarning(`${mins.length} ranges, not ${ask.classes}: many records share the same number.`)
      const colors = colorsFor(mins.length)
      onChange({ field: ask.field, breaks: mins.map((min, i) => ({ min, color: colors[i], label: null })), defaultColor })
    } catch (err) {
      if (mine !== asked.current) return
      // the ranges still on screen: their start, and the selectors that made them
      const sameField = ask.field === field
      setStart(sameField ? (breaks[0]?.min ?? null) : null)
      const kept = keptSelectors({ grouping: ask.method, count: ask.classes }, settled.current, sameField ? breaks.length : 0, 'failed')
      setGrouping(kept.grouping)
      setCount(kept.count)
      setNote(null)
      setWarning(readFailed(err instanceof ApiError ? err : null))
    } finally {
      if (mine === asked.current) setReading(false)
    }
  }

  function setReading(reading: boolean): void {
    setLoading(reading)
    onReading(reading)
  }

  /** Forget a question whose answer is no longer wanted. */
  function stopReading(): void {
    asked.current++
    setReading(false)
  }

  const method = grouping === 'steps' ? 'steps' : 'groups'

  function onPickField(next: string): void {
    stopReading()
    setStart(null)
    setStartNotANumber(false)
    setNote(null)
    setWarning(null)
    onChange({ field: next, breaks: [], defaultColor })
    if (next) void divide({ field: next, classes: count, method, start: null })
  }

  function setBreak(i: number, patch: Partial<RendererBreak>): void {
    onChange({ field, breaks: breaks.map((b, j) => (j === i ? { ...b, ...patch } : b)), defaultColor })
  }

  const ready = !loading && breaks.length >= 2
  const problem = ready ? rangesProblem(breaks) : null

  return (
    <>
      <label className="styles-panel__field">
        <span>Attribute</span>
        {fieldsError ? (
          <span className="styles-panel__muted">Could not load fields ({fieldsError})</span>
        ) : (
          <select value={field} onChange={(e) => onPickField(e.target.value)} disabled={!numberFields}>
            <option value="">{numberFields ? 'Choose a number field…' : 'Loading…'}</option>
            {/* a saved style's field stays visible when the list no longer offers it */}
            {numberFields && field && !numberFields.some((f) => f.field === field) && (
              <option value={field}>{fieldLabel(field)}</option>
            )}
            {numberFields?.map((f) => (
              <option key={f.field} value={f.field}>
                {fieldLabel(f.field)}
              </option>
            ))}
          </select>
        )}
      </label>
      {numberFields?.length === 0 && <p className="styles-panel__muted">This layer has no number fields.</p>}

      {field && (
        <>
          <label className="styles-panel__field">
            <span>Divide by</span>
            <select
              value={grouping}
              onChange={(e) => {
                const g = e.target.value as Grouping
                if (g === 'typed') {
                  stopReading()
                  setStart(breaks[0]?.min ?? null)
                  // the count of the ranges kept, not one asked for and given up
                  const kept = keptSelectors({ grouping, count }, settled.current, breaks.length, 'typed')
                  settled.current = kept
                  setGrouping(kept.grouping)
                  setCount(kept.count)
                } else void divide({ field, classes: count, method: g, start })
              }}
            >
              <option value="groups">Equal-sized groups</option>
              <option value="steps">Equal steps</option>
              <option value="typed">Typed edges</option>
            </select>
          </label>
          <div className="styles-panel__field">
            <span>Ranges</span>
            <select
              value={count}
              aria-label="Number of ranges"
              onChange={(e) => {
                const n = Number(e.target.value)
                setCount(n)
                void divide({ field, classes: n, method, start })
              }}
            >
              {Array.from({ length: MAX_RANGES - MIN_RANGES + 1 }, (_, i) => i + MIN_RANGES).map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>
          <div className="styles-panel__field">
            <span>Lowest range starts at</span>
            <NumberBox
              value={start}
              label="Lowest range starts at"
              optional
              placeholder="No limit"
              onCommit={(v) => {
                if (grouping === 'typed' && breaks.length >= 2) {
                  setStart(v)
                  setBreak(0, { min: v })
                } else void divide({ field, classes: count, method, start: v })
              }}
              onNotANumber={setStartNotANumber}
            />
          </div>
          {startNotANumber && (
            <p className="styles-panel__warn" role="status">
              {notANumberNote(start)}
            </p>
          )}
          <p className="styles-panel__muted styles-panel__hint">
            Set this when a low number means unknown, such as a year of 0. Numbers below it use the last color.
          </p>
        </>
      )}

      {loading && <p className="styles-panel__muted">Reading the numbers…</p>}
      {!loading && note && <p className="styles-panel__muted styles-panel__hint">{note}</p>}
      {!loading && warning && <p className="styles-panel__warn">{warning}</p>}

      {ready && (
        <>
          <RampPicker
            selected={rampName}
            flip={flip}
            onPick={(ramp, flipped) => {
              setRampName(ramp.name)
              setFlip(flipped)
              const colors = rampColors(ramp, breaks.length, flipped)
              onChange({ field, breaks: breaks.map((b, i) => ({ ...b, color: colors[i] })), defaultColor })
            }}
          />
          {problem && <p className="styles-panel__warn">{problem}</p>}
          <ul className="styles-panel__stops">
            {breaks.map((b, i) => {
              const words = rangeLabel(breaks.map((x) => ({ ...x, label: null })), i)
              return (
                <li className="styles-panel__stop" key={i}>
                  <input
                    type="color"
                    value={b.color}
                    aria-label={`Color for ${words}`}
                    onChange={(e) => {
                      setRampName('')
                      setBreak(i, { color: e.target.value })
                    }}
                  />
                  {i === 0 ? (
                    <span className="styles-panel__edge styles-panel__muted">Lowest</span>
                  ) : (
                    <NumberBox
                      value={b.min}
                      label={`Range ${i + 1} starts at`}
                      onCommit={(v) => {
                        // typing an edge keeps the ranges shown: the count becomes theirs
                        const kept = keptSelectors({ grouping, count }, settled.current, breaks.length, 'typed')
                        setGrouping(kept.grouping)
                        setCount(kept.count)
                        settled.current = kept
                        setWarning(null)
                        setBreak(i, { min: v })
                      }}
                    />
                  )}
                  <input
                    type="text"
                    className="styles-panel__range-label"
                    value={b.label ?? ''}
                    maxLength={100}
                    placeholder={words}
                    aria-label={`Label for ${words}`}
                    onChange={(e) => setBreak(i, { label: e.target.value || null })}
                  />
                </li>
              )
            })}
            <li className="styles-panel__stop styles-panel__stop--muted">
              <input
                type="color"
                value={defaultColor}
                aria-label="Color for records in no range"
                onChange={(e) => onChange({ field, breaks, defaultColor: e.target.value })}
              />
              <span className="styles-panel__stop-label">{defaultRowLabel(savedDefaultLabel, start !== null)}</span>
            </li>
          </ul>
        </>
      )}
    </>
  )
}
