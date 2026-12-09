/**
 * Layer from an XLSForm (forms-and-tasks ft6): pick an XLSForm, see what Talus will make and a report of every row,
 * then make the layer. Nothing is made until **Make the layer**; the report says, for every row that changed on the way
 * or did not convert, why, what to do in Talus instead, and links to the guide section that explains it.
 */
import { useState } from 'react'

import CloseButton from '@/components/CloseButton'
import { ApiError, importXlsform, type XlsformReport } from '@/lib/api'
import { OUTCOME_WORDS, fileToBase64, guideUrl, reportCsv } from '@/features/catalog/xlsformReport'
import { TALUS_VERSION } from '@/lib/release'

const MAX_BYTES = 5 * 1024 * 1024
const KIND: Record<XlsformReport['summary']['geomType'], string> = {
  point: 'a point layer', line: 'a line layer', polygon: 'a polygon layer', none: 'a table',
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

export default function XlsformImportDialog({
  accessToken,
  onClose,
  onCreated,
}: {
  accessToken: string
  onClose: () => void
  onCreated: (layerId: string) => void
}) {
  const [file, setFile] = useState<string | null>(null)
  const [fileName, setFileName] = useState('')
  const [name, setName] = useState('')
  const [report, setReport] = useState<XlsformReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const pick = async (f: File | undefined) => {
    setReport(null)
    setError(null)
    setFile(null)
    if (!f) return
    if (f.size > MAX_BYTES) {
      setError('The file is larger than 5 MB; an XLSForm is far smaller.')
      return
    }
    setBusy(true)
    try {
      const b64 = await fileToBase64(f)
      const r = await importXlsform(b64, null, false, accessToken)
      setFile(b64)
      setFileName(f.name)
      setName(r.summary.title)
      setReport(r)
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
    a.download = `${(fileName.replace(/\.xlsx$/i, '') || 'form').slice(0, 80)} import report.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const s = report?.summary
  const made = report?.committed ? report.layerId : undefined

  return (
    <div className="modal__backdrop" role="presentation" onClick={busy ? undefined : onClose}>
      <div className="modal modal--wide xlsform" role="dialog" aria-modal="true" aria-label="Layer from an XLSForm"
        onClick={(e) => e.stopPropagation()}>
        <div className="modal__header">
          <h2 className="modal__title">Layer from an XLSForm</h2>
          <CloseButton onClick={onClose} />
        </div>
        <p className="modal__muted" style={{ marginTop: 0 }}>
          Pick an XLSForm (.xlsx). Talus shows what it will make and a report of every row before anything is made.
          It reads the file's values only, runs none of its expressions and fetches nothing it points to. The form's
          picklists are made too, and picklists can be seen by everyone signed in.
        </p>
        {!made && (
          <label className="sign-form__field">
            <span>XLSForm file</span>
            <input type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              disabled={busy} onChange={(e) => void pick(e.target.files?.[0])} aria-label="XLSForm file" />
          </label>
        )}
        {busy && !report && <p className="modal__muted">Reading the form…</p>}
        {error && <p className="sign-form__error">{error}</p>}

        {s && report && (
          <>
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
              <label className="sign-form__field">
                <span>Name</span>
                <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} aria-label="Name" />
              </label>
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
          </>
        )}

        <div className="sign-form__actions">
          {made ? (
            <button type="button" className="btn btn--sm" onClick={() => onCreated(made)}>Open the layer</button>
          ) : (
            <button type="button" className="btn btn--sm" disabled={busy || !file || name.trim() === ''}
              onClick={() => void make()}>
              {busy && report ? 'Making…' : 'Make the layer'}
            </button>
          )}
          {report && <button type="button" className="btn btn--sm" onClick={saveCsv}>Save the report (CSV)</button>}
          <button type="button" className="btn btn--sm" disabled={busy} onClick={onClose}>{made ? 'Close' : 'Cancel'}</button>
        </div>
      </div>
    </div>
  )
}
