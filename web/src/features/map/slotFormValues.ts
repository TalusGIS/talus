/**
 * The slot feature form's VALUES: what each input starts with when a form opens, what stops a save, and what
 * a save sends back. Part of the form model (`slotFormModel.ts`, which re-exports everything here), kept in a file of
 * its own with no import of the API client so the unit tests run it under plain node.
 */
import type { CustomField } from '@/lib/api'

import { formTimeToSend, nowLocalInput, storedToLocalInput } from '../../lib/localTime.ts'
import { filledInOnSave } from './calcModel.ts'
import { fitsFormat, ruleError } from './slotFormChecks.ts'
import type { FormLayout } from './slotFormModel'

export type Val = string | boolean

/** Local YYYY-MM-DD (the 'today' dynamic default; mirrors the trigger's CURRENT_DATE). */
export function todayISO(): string {
  const d = new Date()
  const p = (n: number): string => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** Seed a field's input from the feature's existing value, else the field's default. On a NEW record's
 * form (`creating`) a 'today'-kind date field pre-fills today and a 'now'-kind date-and-time field the
 * current time — the form sends every field explicitly, so this is what actually realises the dynamic
 * default (the trigger only fills genuinely-absent keys). On an existing record an empty one stays
 * empty: the moment the form was opened is not a value anyone gave that record, and a save would
 * store it as if someone had. */
export function seed(field: CustomField, existing: unknown, creating: boolean): Val {
  if (field.dataType === 'boolean') {
    const raw = existing !== undefined ? existing : field.defaultValue
    return raw === true || raw === 'true'
  }
  if (field.dataType === 'datetime') {
    // The input shows the viewer's own wall time; the stored value is UTC. A stored value the input
    // cannot show (not the one spelling) is shown as it is, so it is not lost from view.
    const stored = existing !== undefined && existing !== null ? existing : null
    if (stored !== null) return storedToLocalInput(stored) ?? String(stored)
    // The 'now' default is filled when a new record's form opens, to the minute, and can be changed
    // before saving.
    if (field.defaultKind === 'now') return creating ? nowLocalInput() : ''
    const raw = field.defaultValue
    return raw === null || raw === undefined ? '' : (storedToLocalInput(raw) ?? String(raw))
  }
  if (existing !== undefined && existing !== null) return String(existing)
  if (field.dataType === 'date' && field.defaultKind === 'today') return creating ? todayISO() : ''
  const raw = field.defaultValue
  return raw === null || raw === undefined ? '' : String(raw)
}

/** Coerce a field's input back into the JSON value the API expects ('' → null; checkbox → boolean). A
 *  date-and-time input is the viewer's wall time and goes back as UTC; `existing` is the value the form
 *  started from, sent back unchanged when the input still shows it. */
export function coerce(field: CustomField, v: Val, existing?: unknown): unknown {
  if (field.dataType === 'boolean') return Boolean(v)
  const s = v as string
  if (s === '') return null
  if (field.dataType === 'number') return Number(s)
  if (field.dataType === 'datetime') return formTimeToSend(s, existing)
  return s // text + date ride as strings
}

/** A whole number too long for a browser, which has already rounded it on the way in: 74434321010010013
 *  arrives as 74434321010010020. Sent back, the rounded one would replace the right one. */
function roundedOnTheWayIn(existing: unknown): boolean {
  return typeof existing === 'number' && Number.isInteger(existing) && !Number.isSafeInteger(existing)
}

/** Does the input still hold the value the record was stored with? `original`: the record's props, undefined on a
 *  new record's form. A rule is made for the values that come after it: the database applies one to a value
 *  that is new, and never to a stored one when another field of its record is changed. So does the form. */
function untouched(field: CustomField, v: Val, original: Record<string, unknown> | undefined): boolean {
  const was = original?.[field.fieldKey]
  return was !== undefined && was !== null && v === seed(field, was, false)
}

/** The form's feedback on one input (range, length, format, a number too long), or null. Feedback, not
 *  enforcement: the server judges every save. Empty values defer to `required`. */
export function fieldError(field: CustomField, v: Val, original: Record<string, unknown> | undefined): string | null {
  return untouched(field, v, original) ? null : ruleError(field, v)
}

/** Is there a format rule this input's new value is held to, which only the server can apply? */
export function formatLeftToServer(field: CustomField, v: Val, original: Record<string, unknown> | undefined): boolean {
  const rule = field.dataType === 'text' ? field.constraints?.pattern : undefined
  return !!rule && typeof v === 'string' && v !== '' && !untouched(field, v, original) && fitsFormat(rule, v) === null
}

/** Block save when a required (static, or conditional-and-firing), VISIBLE, non-boolean field is empty, or
 *  any visible value that is new violates its constraints (the server also enforces all of it). Hidden fields
 *  are not judged: they are not sent (assembleProps), and the server's static `required` can never hide (the
 *  form door refuses that document). Nor is a field the server fills in as it saves (calcModel
 *  `filledInOnSave`). */
export function blocksSave(
  fields: CustomField[],
  values: Record<string, Val>,
  layout: Pick<FormLayout, 'hidden' | 'conditionallyRequired'>,
  original: Record<string, unknown> | undefined,
): boolean {
  const { hidden, conditionallyRequired: cond } = layout
  const onSave = filledInOnSave(fields)
  const missingRequired = fields.some(
    (f) =>
      !hidden.has(f.fieldKey) &&
      !onSave.has(f.fieldKey) &&
      (f.required || cond.has(f.fieldKey)) &&
      f.dataType !== 'boolean' &&
      (values[f.fieldKey] ?? '') === '',
  )
  const hasConstraintError = fields.some(
    (f) => !hidden.has(f.fieldKey) && fieldError(f, values[f.fieldKey] ?? '', original) !== null,
  )
  return missingRequired || hasConstraintError
}

/** Seed every active field from the feature's props (edit) or the defaults (create). `creating` says
 *  which: it is asked for, not read from `props`, because an existing record can have no props. */
export function seedValues(
  fields: CustomField[],
  props: Record<string, unknown> | undefined,
  creating: boolean,
): Record<string, Val> {
  const seeded: Record<string, Val> = {}
  for (const f of fields) seeded[f.fieldKey] = seed(f, props?.[f.fieldKey], creating)
  return seeded
}

/** On an existing record's form: a 'now' or 'today' field that is empty, required, read-only and shown
 *  is filled as on a new record. Nobody on the form can fill it, and left empty it would block every save
 *  of that record; filling it is what earlier releases did for every such field. Any other empty field
 *  is left as `seedValues` gave it. */
export function fillWhereNoOneCan(
  fields: CustomField[],
  values: Record<string, Val>,
  layout: { readOnly: ReadonlySet<string>; hidden: ReadonlySet<string>; conditionallyRequired: ReadonlySet<string> },
): Record<string, Val> {
  const out = { ...values }
  for (const f of fields) {
    const k = f.fieldKey
    const dynamic =
      (f.dataType === 'datetime' && f.defaultKind === 'now') || (f.dataType === 'date' && f.defaultKind === 'today')
    if (!dynamic || (out[k] ?? '') !== '' || !layout.readOnly.has(k) || layout.hidden.has(k)) continue
    if (f.required || layout.conditionallyRequired.has(k)) out[k] = seed(f, null, true)
  }
  return out
}

/** The `props` object a save sends: every VISIBLE active field, coerced. A hidden field is omitted —
 *  on edit the row keeps its stored value (PATCH props is a partial merge), on create the trigger's
 *  defaults apply. `original` is the record's props on edit, so a time nobody touched goes back as it
 *  was stored. Two kinds of stored value are left out unless they were changed, so the row keeps them: a number
 *  the browser cannot hold, and a value outside a rule made after it (the api checks whatever it is sent). */
export function assembleProps(
  fields: CustomField[],
  values: Record<string, Val>,
  hidden: Set<string> = new Set(),
  original?: Record<string, unknown>,
): Record<string, unknown> {
  const props: Record<string, unknown> = {}
  for (const f of fields) {
    if (hidden.has(f.fieldKey)) continue
    const was = original?.[f.fieldKey]
    if (f.dataType === 'number' && roundedOnTheWayIn(was) && values[f.fieldKey] === String(was)) continue
    const v = values[f.fieldKey] ?? ''
    if (untouched(f, v, original) && ruleError(f, v) !== null) continue
    props[f.fieldKey] = coerce(f, v, was)
  }
  return props
}
