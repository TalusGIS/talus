/**
 * Import's XLSForm source: pick an XLSForm, see what Talus will make and a report of every row, then
 * make the layer. Nothing is made until **Make the layer**; the report says, for every row that
 * changed on the way or did not convert, why, what to do in Talus instead, and links to the guide
 * section that explains it.
 *
 * Two steps. Form: the file; choosing it has the server read it, which makes nothing, and moves on.
 * Report: what it makes, the name, and the report.
 */
import { useState, type ChangeEvent } from 'react'

import Callout from '@/components/Callout'
import FilePicker from '@/components/FilePicker'
import Fold from '@/components/Fold'
import { ApiError, importXlsform, type XlsformReport } from '@/lib/api'
import { OUTCOME_WORDS, fileToBase64, guideUrl, reportCsv } from '@/features/catalog/xlsformReport'
import { TALUS_VERSION } from '@/lib/release'

import type { ImportFlow } from './importFlow'

const MAX_BYTES = 5 * 1024 * 1024
const KIND: Record<XlsformReport['summary']['geomType'], string> = {
  point: 'a point layer', line: 'a line layer', polygon: 'a polygon layer', none: 'a table',
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

export function useXlsformFlow({
  accessToken,
  onClose,
  onOpenLayer,
}: {
  accessToken: string
  onClose: () => void
  /** The layer was made and the person asked to open it. */
  onOpenLayer: (layerId: string) => void
}): ImportFlow {
  const [file, setFile] = useState<string | null>(null)
  // The file as chosen, for the box: its name and size. Kept here, so the box is right on a step returned to.
  const [picked, setPicked] = useState<{ name: string; size: number } | null>(null)
  const [name, setName] = useState('')
  const [report, setReport] = useState<XlsformReport | null>(null)
  const [step, setStep] = useState<0 | 1>(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const pick = async (f: File | undefined) => {
    setReport(null)
    setError(null)
    setFile(null)
    setPicked(null)
    if (!f) return
    setPicked({ name: f.name, size: f.size })
    if (f.size > MAX_BYTES) {
      setError('The file is larger than 5 MB; an XLSForm is far smaller.')
      return
    }
    setBusy(true)
    try {
      const b64 = await fileToBase64(f)
      const r = await importXlsform(b64, null, false, accessToken)
      setFile(b64)
      setName(r.summary.title)
      setReport(r)
      setStep(1) // the file was read: its report is the next thing to see
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'The file could not be read.')
    } finally {
      setBusy(false)
    }
  }

  const make = async () => {
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      const r = await importXlsform(file, name.trim() || null, true, accessToken)
      setReport(r)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'The layer could not be made; nothing was kept.')
    } finally {
      setBusy(false)
    }
  }

  const saveCsv = () => {
    if (!report) return
    const blob = new Blob([reportCsv(report.entries, TALUS_VERSION)], { type: 'text/csv' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${((picked?.name ?? '').replace(/\.xlsx$/i, '') || 'form').slice(0, 80)} import report.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const s = report?.summary
  const made = report?.committed ? report.layerId : undefined

  const formStep = (
    <section className="modal__section">
      <Fold lead="Pick an XLSForm (.xlsx). Talus shows what it will make and a report of every row before anything is made.">
        <p>It reads the file's values only, runs none of its expressions and fetches nothing it points to.</p>
      </Fold>
      <label className="sign-form__field">
        <span>XLSForm file</span>
        <FilePicker
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          disabled={busy}
          file={picked}
          onChange={(e: ChangeEvent<HTMLInputElement>) => void pick(e.target.files?.[0])}
        />
      </label>
      {busy && !report && <p className="modal__muted">Reading the form…</p>}
    </section>
  )

  const reportStep = s && report && (
    <section className="modal__section xlsform">
      <p className="xlsform__summary">
        {made ? 'Made ' : 'Makes '}{KIND[s.geomType]} with {plural(s.fields, 'field', 'fields')},{' '}
        {plural(s.lists, 'picklist', 'picklists')}, {plural(s.calculations, 'calculation', 'calculations')} and{' '}
        {plural(s.rules, 'show-when or required-when rule', 'show-when or required-when rules')}
        {s.photo ? ', with attachments and a photo prompt' : ''}.
        {s.tables.length > 0 && (
          <> Related {s.tables.length === 1 ? 'table' : 'tables'}:{' '}
            {s.tables.map((t) => `${t.name} (${plural(t.fields, 'field', 'fields')})`).join(', ')}.</>
        )}
      </p>
      <p className="modal__muted">
        {s.counts.converted} converted, {s.counts.changed} changed on the way,{' '}
        {s.counts.not_converted} not converted.
        {s.notCarried.length > 0 && <> Columns Talus has no place for: {s.notCarried.join(', ')}.</>}
      </p>
      {!made && (
        <>
          {/* In view, not folded: making the layer is what shows these lists to everyone signed in. */}
          <Callout tone="info">The form's picklists are made too, and picklists can be seen by everyone signed in.</Callout>
          <label className="sign-form__field">
            <span>Name</span>
            <input value={name} maxLength={120} disabled={busy} onChange={(e) => setName(e.target.value)} aria-label="Name" />
          </label>
        </>
      )}
      <div className="xlsform__report">
        <table className="data-table">
          <thead>
            <tr><th>Row</th><th>Name</th><th>What happened</th><th>Why, and what to do instead</th></tr>
          </thead>
          <tbody>
            {report.entries.map((e, i) => {
              const link = guideUrl(e.guide, TALUS_VERSION)
              return (
                <tr key={i} className={`xlsform__row xlsform__row--${e.outcome}`}>
                  <td>{e.sheet === 'survey' ? e.row : `${e.sheet} ${e.row}`}</td>
                  <td>{e.name}</td>
                  <td><strong>{OUTCOME_WORDS[e.outcome]}</strong>{e.became ? `: ${e.became}` : ''}</td>
                  <td>
                    {e.reason}{e.instead ? ` ${e.instead}` : ''}
                    {link && <> <a href={link} target="_blank" rel="noopener noreferrer">Guide</a></>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {report.more > 0 && <p className="modal__muted">And {report.more} more rows, not listed.</p>}
      </div>
    </section>
  )

  const saveButton = <button type="button" className="btn" onClick={saveCsv}>Save the report (CSV)</button>
  const steps = ['Form', 'Report']
  const at = report === null ? 0 : step

  return {
    steps,
    step: made ? steps.length : at,
    body: (
      <>
        {at === 0 ? formStep : reportStep}
        {error && <p className="sign-form__error">{error}</p>}
      </>
    ),
    back: () => { setError(null); setStep(0) },
    next: () => setStep(1),
    canNext: report !== null,
    finishLabel: 'Make the layer',
    busyLabel: 'Making…',
    finish: () => void make(),
    canFinish: file !== null && name.trim() !== '',
    extra: at === 1 ? saveButton : undefined,
    actions: made ? (
      <>
        {saveButton}
        <button type="button" className="btn btn--primary" onClick={() => onOpenLayer(made)}>Open the layer</button>
      </>
    ) : undefined,
    cancelLabel: made ? 'Close' : undefined,
    dirty: picked !== null && !made,
    busy,
    // Reading the form and making the layer are both one answer away: the dialog waits for it.
    locked: busy,
    size: at === 1 ? 'lg' : 'md',
    close: onClose,
  }
}
