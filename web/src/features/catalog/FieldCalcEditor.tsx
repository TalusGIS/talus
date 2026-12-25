/**
 * Set a field's calculation (Manage ▸ Fields ▸ Calculated). A calculation is ONE named operation over fields of the
 * same record, picked from lists: nothing is typed as an expression. The server checks it again (types, loops) and
 * computes it on every save, at every door; the forms preview it while the crew types.
 *
 * After a calculation is set on a layer that already has records, they still hold the old values until they are
 * saved again or the layer is recalculated: the editor offers that, and says what it does to unsynced edits.
 *
 * Five types are the server's alone (forms-and-tasks ft4): a value from another layer or table by key, from the
 * polygon the record sits in, from the nearest feature, a running number, and the time a field became a value. The
 * other layer is chosen from those this person may manage (the server allows only an administrator or the owner of
 * both layers), and the editor says plainly what that opens: anyone who can edit this layer can read the copied
 * field of any record over there.
 */
import { useEffect, useState } from 'react'
import { ArrowRight, X } from 'lucide-react'

import ReadFailed from '@/components/ReadFailed'
import { ApiError, fetchMyLayers, getCustomDomain, listCustomFields, putFieldCalc, recalculateLayer } from '@/lib/api'
import type { CustomField, DomainValue, MyLayer } from '@/lib/api'
import type { Calc, CalcMode, CalcOp } from '@/features/map/calcModel'
import { SERVER_ONLY_OPS } from '@/features/map/calcModel'
import { readFault } from '@/lib/readFault'

const OP_LABEL: Record<CalcOp, string> = {
  copy: 'Copy another field',
  join: 'Join text with a separator',
  value_map: 'Look up a value in a table',
  range: 'Sort a number into ranges',
  sum: 'Add up fields',
  difference: 'Subtract one field from another',
  product: 'Multiply two fields',
  times: 'Multiply a field by a number',
  round: 'Round a number',
  point_x: "The point's X (longitude)",
  point_y: "The point's Y (latitude)",
  days_between: 'Days between two dates',
  add_days: 'A date plus a number of days',
  lookup: 'A value from another layer or table, by key',
  in_polygon: 'A value from the polygon it sits in',
  nearest: 'A value from the nearest feature',
  number: 'A running number (an ID)',
  stamp: 'When a field became a value (a date and time)',
}

const CROSS: CalcOp[] = ['lookup', 'in_polygon', 'nearest']
const FEET_PER_M = 3.28084
const MAX_REACH_M = 1609.344

/** The operations whose result a field of this type can hold. */
function opsFor(target: CustomField['dataType'], isPoint: boolean, located: boolean): CalcOp[] {
  const cross: CalcOp[] = located ? CROSS : ['lookup']
  switch (target) {
    case 'number':
      return ['sum', 'difference', 'product', 'times', 'round', 'days_between', 'copy', 'value_map', 'range',
        ...(isPoint ? (['point_x', 'point_y'] as CalcOp[]) : []), ...cross]
    case 'text':
      return ['join', 'copy', 'value_map', 'range', ...cross, 'number']
    case 'date':
      return ['add_days', 'copy', ...cross]
    case 'coded':
    case 'boolean':
      return ['value_map', 'range', 'copy', ...cross]
    case 'datetime':
      return ['copy', 'stamp', ...cross]
    default:
      return ['copy']
  }
}

/** Can a value of `src`'s kind be written to `target` (the copy rule, also for another layer's field)? */
function copyable(src: CustomField, target: CustomField): boolean {
  if (src.dataType === 'datetime') return target.dataType === 'datetime'
  if (target.dataType === 'text') return true
  return src.dataType === target.dataType && (src.dataType !== 'coded' || src.domainId === target.domainId)
}

/** The fields an operation reads, of the types it reads. */
function sourcesFor(op: CalcOp, target: CustomField, fields: CustomField[]): CustomField[] {
  const others = fields.filter((f) => f.active && f.id !== target.id)
  const of = (...types: CustomField['dataType'][]) => others.filter((f) => types.includes(f.dataType))
  switch (op) {
    case 'copy':
      return others.filter((f) =>
        target.dataType === 'text'
          ? f.dataType !== 'datetime'
          : f.dataType === target.dataType && (f.dataType !== 'coded' || f.domainId === target.domainId),
      )
    case 'join':
      return of('text', 'coded', 'number', 'date')
    case 'value_map':
      return of('text', 'coded')
    case 'range':
    case 'sum':
    case 'difference':
    case 'product':
    case 'times':
    case 'round':
      return of('number')
    case 'days_between':
    case 'add_days':
      return of('date')
    case 'lookup':
      return of('text', 'coded', 'number')
    case 'stamp':
      return of('text', 'coded', 'boolean')
    default:
      return []
  }
}

interface Row {
  from: string
  to: string
}

/** A result typed in the editor, as the stored value for the target's type. */
function resultValue(target: CustomField, raw: string): unknown {
  if (raw === '') return null
  if (target.dataType === 'number') return Number(raw)
  if (target.dataType === 'boolean') return raw === 'true'
  return raw
}

/** The lists the editor reads to choose from, as the start of "… could not be loaded". */
const LISTS = { layers: 'Your layers', fields: 'That layer’s fields', codes: 'A pick list' }

const shown = (v: unknown): string => (v === null || v === undefined ? '' : String(v))

export default function FieldCalcEditor({
  layerId,
  field,
  fields,
  isPoint,
  located,
  accessToken,
  onClose,
  onSaved,
}: {
  layerId: string
  field: CustomField
  fields: CustomField[]
  /** the layer's features are points (the location operations apply) */
  isPoint: boolean
  /** the layer's records have a location (not a table): the polygon and nearest types apply */
  located: boolean
  accessToken: string
  onClose: () => void
  onSaved: () => void
}) {
  const ops = opsFor(field.dataType, isPoint, located)
  const c = field.calc ?? null
  const [op, setOp] = useState<CalcOp>(c?.op && ops.includes(c.op) ? c.op : ops[0])
  const [mode, setMode] = useState<CalcMode>(field.calcMode ?? 'always')
  const [one, setOne] = useState<string>(c?.field ?? '')
  const [many, setMany] = useState<string[]>(c?.fields ?? ['', ''])
  const [sep, setSep] = useState<string>(c?.sep ?? ' ')
  const [num, setNum] = useState<string>(shown(c?.by ?? c?.days ?? c?.places ?? ''))
  const [crs, setCrs] = useState<'wgs84' | 'layer'>(c?.crs ?? 'wgs84')
  const [rows, setRows] = useState<Row[]>(() => {
    if (c?.map) return Object.entries(c.map).map(([from, to]) => ({ from, to: shown(to) }))
    if (c?.ranges) return c.ranges.map((r) => ({ from: String(r.upTo), to: shown(r.value) }))
    return [{ from: '', to: '' }]
  })
  const [otherwise, setOtherwise] = useState<string>(shown(c?.otherwise))
  const [codes, setCodes] = useState<Record<string, DomainValue[]>>({})
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [toRecalculate, setToRecalculate] = useState<number | null>(null)
  const [note, setNote] = useState<string | null>(null)
  // ft4: the other layer, its fields, and the settings of the server-only types
  const [other, setOther] = useState<string>(c?.layer ?? '')
  const [otherKey, setOtherKey] = useState<string>(c?.layerKey ?? '')
  const [take, setTake] = useState<string>(c?.take ?? '')
  const [reach, setReach] = useState<string>(c?.within ? String(Math.round(c.within * FEET_PER_M)) : '100')
  const [unit, setUnit] = useState<'ft' | 'm'>('ft')
  const [prefix, setPrefix] = useState<string>(c?.prefix ?? '')
  const [start, setStart] = useState<string>(String(c?.start ?? 1))
  const [width, setWidth] = useState<string>(String(c?.width ?? 0))
  const [stampValue, setStampValue] = useState<string>(c?.value ?? '')
  const [layers, setLayers] = useState<MyLayer[] | null>(null)
  const [otherRead, setOtherRead] = useState<{ of: string; fields: CustomField[] } | null>(null)
  const otherFields = otherRead !== null && otherRead.of === other ? otherRead.fields : []
  const cross = CROSS.includes(op)
  // Why a list could not be read. It is asked for again at the next renewal of the sign-in and by Try again; what was
  // read before stays.
  const [lost, setLost] = useState<{ layers?: string; fields?: string; codes?: string }>({})
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!cross || layers !== null) return
    fetchMyLayers(accessToken)
      .then((r) => {
        setLayers(r.layers)
        setLost((cur) => ({ ...cur, layers: undefined }))
      })
      .catch((e) => setLost((cur) => ({ ...cur, layers: readFault(e) })))
  }, [cross, layers, accessToken, attempt])
  useEffect(() => {
    if (!other) return
    let live = true
    setLost((cur) => ({ ...cur, fields: undefined })) // the reason may be another layer's
    listCustomFields(other, accessToken)
      .then((r) => {
        if (!live) return
        setOtherRead({ of: other, fields: r.fields.filter((f) => f.active).sort((a, b) => a.sortOrder - b.sortOrder) })
        setLost((cur) => ({ ...cur, fields: undefined }))
      })
      .catch((e) => {
        if (live) setLost((cur) => ({ ...cur, fields: readFault(e) }))
      })
    return () => {
      live = false
    }
  }, [other, accessToken, attempt])
  // the layers this person may manage, of the kind the type reads; never this layer, never a view
  const otherLayers = (layers ?? []).filter(
    (l) =>
      l.canManage &&
      l.id !== layerId &&
      !l.sourceLayerId &&
      (op === 'in_polygon' ? l.geomType === 'polygon' : op === 'nearest' ? !!l.geomType && l.geomType !== 'none' : true),
  )
  const otherTitle = otherLayers.find((l) => l.id === other)?.displayName ?? 'the other layer'
  const takeLabel = otherFields.find((f) => f.fieldKey === take)?.label ?? 'the copied field'

  const sources = sourcesFor(op, field, fields)
  const source = fields.find((f) => f.fieldKey === one)
  // pick-lists the editor offers values from: the target's (results) and a looked-up source's (keys)
  useEffect(() => {
    for (const id of [field.domainId, source?.domainId]) {
      if (!id || codes[id]) continue
      getCustomDomain(id, accessToken)
        .then((d) => setCodes((cur) => ({ ...cur, [id]: d.values })))
        .catch((e) => {
          // gone, or not for this person: there is nothing to offer, and no use in asking again
          if (e instanceof ApiError && (e.status === 404 || e.status === 403)) setCodes((cur) => ({ ...cur, [id]: [] }))
          else setLost((cur) => ({ ...cur, codes: readFault(e) }))
        })
    }
  }, [field.domainId, source?.domainId, accessToken, codes, attempt])
  const missing = {
    layers: cross && layers === null,
    fields: cross && other !== '' && otherRead?.of !== other,
    codes: [field.domainId, source?.domainId].some((id) => id && !codes[id]),
  }

  function build(): Calc {
    switch (op) {
      case 'copy':
      case 'round':
      case 'times':
      case 'add_days':
      case 'value_map':
      case 'range': {
        const calc: Calc = { op, field: one }
        if (op === 'round') calc.places = Number(num || 0)
        if (op === 'times') calc.by = Number(num)
        if (op === 'add_days') calc.days = Number(num)
        if (op === 'value_map') {
          calc.map = Object.fromEntries(rows.filter((r) => r.from !== '').map((r) => [r.from, resultValue(field, r.to)]))
          calc.otherwise = resultValue(field, otherwise)
        }
        if (op === 'range') {
          calc.ranges = rows.filter((r) => r.from !== '').map((r) => ({ upTo: Number(r.from), value: resultValue(field, r.to) }))
          calc.otherwise = resultValue(field, otherwise)
        }
        return calc
      }
      case 'join':
        return { op, fields: many.filter(Boolean), sep }
      case 'sum':
      case 'difference':
      case 'product':
      case 'days_between':
        return { op, fields: many.filter(Boolean) }
      case 'point_x':
      case 'point_y':
        return { op, crs }
      case 'lookup':
        return { op, layer: other, layerKey: otherKey, key: one, take }
      case 'in_polygon':
        return { op, layer: other, take }
      case 'nearest': {
        const n = Number(reach)
        return { op, layer: other, take, within: Math.round((unit === 'ft' ? n / FEET_PER_M : n) * 1000) / 1000 }
      }
      case 'number':
        return { op, prefix, start: Number(start || 0), width: Number(width || 0) }
      case 'stamp':
        return { op, field: one, value: stampValue }
    }
  }

  async function send(calc: Calc | null): Promise<void> {
    setBusy(true)
    setErrors([])
    setNote(null)
    try {
      const m: CalcMode = calc && SERVER_ONLY_OPS.has(calc.op) && (calc.op === 'number' || calc.op === 'stamp') ? 'always' : mode
      const r = await putFieldCalc(layerId, field.id, calc ? { calc, mode: m } : { calc: null }, accessToken)
      if (calc && m === 'always' && r.rowsToRecalculate > 0) setToRecalculate(r.rowsToRecalculate)
      else onSaved()
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'request failed'
      setErrors(msg.startsWith('[') ? (JSON.parse(msg) as string[]) : [msg])
    } finally {
      setBusy(false)
    }
  }

  async function recalculate(): Promise<void> {
    setBusy(true)
    try {
      const r = await recalculateLayer(layerId, accessToken)
      setNote(`Recalculated ${r.rows} record${r.rows === 1 ? '' : 's'}.`)
      setToRecalculate(null)
      onSaved()
    } catch (err) {
      setErrors([err instanceof ApiError ? err.message : 'request failed'])
    } finally {
      setBusy(false)
    }
  }

  const resultInput = (value: string, set: (v: string) => void, label: string) => {
    if (field.dataType === 'coded') {
      return (
        <select value={value} onChange={(e) => set(e.target.value)} aria-label={label}>
          <option value="">(empty)</option>
          {(codes[field.domainId ?? ''] ?? []).map((v) => (
            <option key={v.code} value={v.code}>
              {v.label}
            </option>
          ))}
        </select>
      )
    }
    if (field.dataType === 'boolean') {
      return (
        <select value={value} onChange={(e) => set(e.target.value)} aria-label={label}>
          <option value="">(empty)</option>
          <option value="true">Yes</option>
          <option value="false">No</option>
        </select>
      )
    }
    return (
      <input
        type={field.dataType === 'number' ? 'number' : field.dataType === 'date' ? 'date' : 'text'}
        value={value}
        onChange={(e) => set(e.target.value)}
        aria-label={label}
      />
    )
  }

  const fieldSelect = (value: string, set: (v: string) => void, label: string) => (
    <select value={value} onChange={(e) => set(e.target.value)} aria-label={label}>
      <option value="">choose a field…</option>
      {sources.map((f) => (
        <option key={f.id} value={f.fieldKey}>
          {f.label}
        </option>
      ))}
    </select>
  )

  const manyMin = op === 'join' || op === 'sum' ? 2 : 2
  const manyMax = op === 'join' ? 5 : op === 'sum' ? 10 : 2

  return (
    <div className="cf-rules">
      {toRecalculate !== null ? (
        <>
          <p>
            Saved.{' '}
            {toRecalculate === 1
              ? 'The record already on this layer keeps its old value until it is saved again.'
              : `The ${toRecalculate} records already on this layer keep their old value until each is saved again.`}{' '}
            <strong>Recalculate now</strong> fills {toRecalculate === 1 ? 'it' : 'them all'}; each record's version
            changes, so a crew with unsynced edits to one of them is asked to choose when they sync.
          </p>
          <div className="sign-form__actions">
            <button type="button" className="btn btn--xs" disabled={busy} onClick={() => void recalculate()}>
              Recalculate now
            </button>
            <button type="button" className="btn btn--xs btn--ghost" disabled={busy} onClick={onSaved}>
              Not now
            </button>
          </div>
        </>
      ) : (
        <>
          <label className="cf-calc__row">
            <span>Calculation</span>
            <select
              value={op}
              onChange={(e) => {
                setOp(e.target.value as CalcOp)
                setOne('')
                setMany(['', ''])
                setRows([{ from: '', to: '' }])
                setOther('')
                setOtherKey('')
                setTake('')
              }}
              aria-label="Calculation"
            >
              {ops.map((o) => (
                <option key={o} value={o}>
                  {OP_LABEL[o]}
                </option>
              ))}
            </select>
          </label>

          {(['layers', 'fields', 'codes'] as const).map((list) => {
            const why = missing[list] ? lost[list] : undefined
            if (why === undefined) return null
            return (
              <ReadFailed
                key={list}
                what={LISTS[list]}
                why={why}
                onRetry={() => {
                  setLost({})
                  setAttempt((n) => n + 1)
                }}
              />
            )
          })}
          {cross && (
            <>
              <label className="cf-calc__row">
                <span>{op === 'in_polygon' ? 'Polygon layer' : op === 'nearest' ? 'Layer' : 'Layer or table'}</span>
                <select
                  value={other}
                  onChange={(e) => {
                    setOther(e.target.value)
                    setOtherKey('')
                    setTake('')
                  }}
                  aria-label="Other layer"
                >
                  <option value="">{layers === null && !lost.layers ? 'Loading…' : 'choose a layer…'}</option>
                  {otherLayers.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.displayName ?? l.id}
                    </option>
                  ))}
                </select>
              </label>
              {layers !== null && otherLayers.length === 0 && (
                <p className="modal__muted">
                  None to choose: the other layer must be one you own (or you must be an administrator).
                </p>
              )}
              {op === 'lookup' && (
                <>
                  <label className="cf-calc__row">
                    <span>Where its field</span>
                    <select value={otherKey} onChange={(e) => setOtherKey(e.target.value)} aria-label="Its key field">
                      <option value="">choose a field…</option>
                      {otherFields
                        .filter((f) => ['text', 'coded', 'number'].includes(f.dataType))
                        .map((f) => (
                          <option key={f.id} value={f.fieldKey}>
                            {f.label}
                          </option>
                        ))}
                    </select>
                  </label>
                  <label className="cf-calc__row">
                    <span>Equals this field</span>
                    {fieldSelect(one, setOne, 'This record’s key field')}
                  </label>
                </>
              )}
              <label className="cf-calc__row">
                <span>Copy its field</span>
                <select value={take} onChange={(e) => setTake(e.target.value)} aria-label="Field to copy">
                  <option value="">choose a field…</option>
                  {otherFields
                    .filter((f) => copyable(f, field))
                    .map((f) => (
                      <option key={f.id} value={f.fieldKey}>
                        {f.label}
                      </option>
                    ))}
                </select>
              </label>
              {op === 'nearest' && (
                <label className="cf-calc__row">
                  <span>Within</span>
                  <span style={{ display: 'inline-flex', gap: 4 }}>
                    <input
                      type="number"
                      min={1}
                      max={unit === 'ft' ? Math.floor(MAX_REACH_M * FEET_PER_M) : MAX_REACH_M}
                      value={reach}
                      onChange={(e) => setReach(e.target.value)}
                      aria-label="Distance"
                    />
                    <select value={unit} onChange={(e) => setUnit(e.target.value as 'ft' | 'm')} aria-label="Unit">
                      <option value="ft">feet</option>
                      <option value="m">metres</option>
                    </select>
                  </span>
                </label>
              )}
              <p className="modal__muted">
                The value is as of each record’s last save: a change in {otherTitle} reaches this layer when a record
                is saved again or the layer is recalculated. Anyone who can add or edit records here can read{' '}
                {takeLabel} of any record in {otherTitle},{' '}
                {op === 'lookup' ? 'by typing its key' : 'by placing a feature where it is'}, even if they cannot see{' '}
                {otherTitle}.
              </p>
            </>
          )}
          {op === 'number' && (
            <>
              <label className="cf-calc__row">
                <span>Prefix</span>
                <input value={prefix} maxLength={20} onChange={(e) => setPrefix(e.target.value)} aria-label="Prefix" />
              </label>
              <label className="cf-calc__row">
                <span>Start at</span>
                <input type="number" min={0} step={1} value={start} onChange={(e) => setStart(e.target.value)} aria-label="Start at" />
              </label>
              <label className="cf-calc__row">
                <span>Digits (0 for no padding)</span>
                <input type="number" min={0} max={12} step={1} value={width} onChange={(e) => setWidth(e.target.value)} aria-label="Digits" />
              </label>
              <p className="modal__muted">
                The first is {prefix}
                {String(Number(start || 0)).padStart(Number(width || 0), '0')}. Every new record gets the next number when it is
                saved (a record made on a phone without signal, when it syncs); Recalculate numbers the records that have
                none, oldest first. A number is never changed or reused.
              </p>
            </>
          )}
          {op === 'stamp' && (
            <>
              <label className="cf-calc__row">
                <span>When</span>
                {fieldSelect(one, setOne, 'Field')}
              </label>
              <label className="cf-calc__row">
                <span>Becomes</span>
                {source?.dataType === 'coded' ? (
                  <select value={stampValue} onChange={(e) => setStampValue(e.target.value)} aria-label="Value">
                    <option value="">choose…</option>
                    {(codes[source.domainId ?? ''] ?? []).map((v) => (
                      <option key={v.code} value={v.code}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                ) : source?.dataType === 'boolean' ? (
                  <select value={stampValue} onChange={(e) => setStampValue(e.target.value)} aria-label="Value">
                    <option value="">choose…</option>
                    <option value="true">Yes</option>
                    <option value="false">No</option>
                  </select>
                ) : (
                  <input value={stampValue} onChange={(e) => setStampValue(e.target.value)} aria-label="Value" />
                )}
              </label>
              <p className="modal__muted">
                The time is set when a record is saved with the field at that value and it was not before. Moving away
                keeps the time; the next time it becomes the value, the time is set again.
              </p>
            </>
          )}

          {(op === 'copy' || op === 'round' || op === 'times' || op === 'add_days' || op === 'value_map' || op === 'range') && (
            <label className="cf-calc__row">
              <span>{op === 'copy' ? 'From' : 'Field'}</span>
              {fieldSelect(one, setOne, 'Field')}
            </label>
          )}
          {(op === 'join' || op === 'sum' || op === 'difference' || op === 'product' || op === 'days_between') && (
            <div className="cf-calc__row">
              <span>{op === 'difference' ? 'This minus that' : op === 'days_between' ? 'From, to' : 'Fields'}</span>
              <div>
                {many.map((k, i) => (
                  <span key={i} style={{ display: 'inline-flex', gap: 4, marginRight: 6 }}>
                    {fieldSelect(k, (v) => setMany((m) => m.map((x, j) => (j === i ? v : x))), `Field ${i + 1}`)}
                    {many.length > manyMin && (
                      <button type="button" className="btn btn--xs" onClick={() => setMany((m) => m.filter((_, j) => j !== i))} aria-label={`Remove field ${i + 1}`}>
                        <X size={12} aria-hidden="true" />
                      </button>
                    )}
                  </span>
                ))}
                {many.length < manyMax && (
                  <button type="button" className="btn btn--xs" onClick={() => setMany((m) => [...m, ''])}>
                    Add field
                  </button>
                )}
              </div>
            </div>
          )}
          {op === 'join' && (
            <label className="cf-calc__row">
              <span>Separator</span>
              <input value={sep} maxLength={10} onChange={(e) => setSep(e.target.value)} aria-label="Separator" />
            </label>
          )}
          {(op === 'times' || op === 'round' || op === 'add_days') && (
            <label className="cf-calc__row">
              <span>{op === 'times' ? 'By' : op === 'round' ? 'Decimal places (0–6)' : 'Days'}</span>
              <input
                type="number"
                value={num}
                min={op === 'round' ? 0 : undefined}
                max={op === 'round' ? 6 : undefined}
                step={op === 'times' ? 'any' : 1}
                onChange={(e) => setNum(e.target.value)}
                aria-label={op === 'times' ? 'By' : op === 'round' ? 'Decimal places' : 'Days'}
              />
            </label>
          )}
          {(op === 'point_x' || op === 'point_y') && (
            <label className="cf-calc__row">
              <span>In</span>
              <select value={crs} onChange={(e) => setCrs(e.target.value as 'wgs84' | 'layer')} aria-label="Coordinate system">
                <option value="wgs84">degrees (WGS 84)</option>
                <option value="layer">the layer's own coordinate system</option>
              </select>
            </label>
          )}
          {(op === 'value_map' || op === 'range') && (
            <div className="cf-calc__row">
              <span>{op === 'value_map' ? 'When it is → the result' : 'Up to → the result'}</span>
              <div>
                {rows.map((r, i) => (
                  <div key={i} style={{ display: 'flex', gap: 4, marginBottom: 4 }}>
                    {op === 'value_map' && source?.dataType === 'coded' ? (
                      <select value={r.from} onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, from: e.target.value } : x)))} aria-label={`Value ${i + 1}`}>
                        <option value="">choose…</option>
                        {(codes[source.domainId ?? ''] ?? []).map((v) => (
                          <option key={v.code} value={v.code}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        type={op === 'range' ? 'number' : 'text'}
                        step="any"
                        value={r.from}
                        onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, from: e.target.value } : x)))}
                        aria-label={op === 'range' ? `Up to ${i + 1}` : `Value ${i + 1}`}
                      />
                    )}
                    <ArrowRight size={12} aria-hidden="true" />
                    {resultInput(r.to, (v) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, to: v } : x))), `Result ${i + 1}`)}
                    {rows.length > 1 && (
                      <button type="button" className="btn btn--xs" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))} aria-label={`Remove row ${i + 1}`}>
                        <X size={12} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                ))}
                <button type="button" className="btn btn--xs" onClick={() => setRows((rs) => [...rs, { from: '', to: '' }])}>
                  Add row
                </button>
                <div style={{ display: 'flex', gap: 4, marginTop: 4 }}>
                  <span>Otherwise</span>
                  {resultInput(otherwise, setOtherwise, 'Otherwise')}
                </div>
              </div>
            </div>
          )}

          {!(op === 'number' || op === 'stamp') && (
          <fieldset className="cf-calc__row">
            <legend>When</legend>
            <label>
              <input type="radio" name={`calc-mode-${field.id}`} checked={mode === 'always'} onChange={() => setMode('always')} /> On every save
              (read-only in every form)
            </label>
            <label>
              <input type="radio" name={`calc-mode-${field.id}`} checked={mode === 'on_create'} onChange={() => setMode('on_create')} /> When a
              record is created, then editable
            </label>
          </fieldset>
          )}

          {errors.length > 0 && (
            <ul className="sign-form__error">
              {errors.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          )}
          {note && <p className="modal__muted">{note}</p>}
          <div className="sign-form__actions">
            <button type="button" className="btn btn--xs btn--primary" disabled={busy} onClick={() => void send(build())}>
              Save calculation
            </button>
            {field.calc && (
              <button type="button" className="btn btn--xs" disabled={busy} onClick={() => void send(null)}>
                Remove calculation
              </button>
            )}
            <button type="button" className="btn btn--xs btn--ghost" disabled={busy} onClick={onClose}>
              Cancel
            </button>
          </div>
        </>
      )}
    </div>
  )
}
