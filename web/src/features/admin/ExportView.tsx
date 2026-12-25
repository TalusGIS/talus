import { useCallback, useEffect, useState } from 'react'
import { useAuth } from 'react-oidc-context'

import {
  ApiError,
  cancelExport,
  deleteExport,
  downloadExport,
  fetchExportOverview,
  startExport,
  type ExportOverview,
} from '@/lib/api'
import {
  attemptSentence,
  estimateBytes,
  fmtCount,
  fmtSize,
  hasRoom,
  isWorking,
  removedWhen,
  statusSentence,
} from '@/features/admin/exportText'
import Callout from '@/components/Callout'
import Fold from '@/components/Fold'
import AdminHead from '@/features/admin/AdminHead'

/**
 * Admin -> Export everything. One act that writes every layer, table and attachment into one
 * archive of files that open without Talus. The server does the work in the background; this page
 * starts it, shows how far it is, and hands the finished archive over.
 *
 * Everything is on the page at once: what an export is and is not, what it would hold and whether
 * there is room, the one button, and the current or last export with its warnings in full. Nothing
 * is tucked behind a click.
 *
 * The page never holds the archive. Download asks the server for a link that works once and lets
 * the browser save the file itself, so an archive of many gigabytes saves like any other download.
 */
const POLL_MS = 3000

function fmtWhen(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString()
}

export default function ExportView() {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''

  const [data, setData] = useState<ExportOverview | null>(null)
  const [error, setError] = useState<string | null>(null)
  // Kept apart from `error`: a read that failed is over once a later one succeeds, while a button
  // that failed stays said until the next button is pressed.
  const [readError, setReadError] = useState<string | null>(null)
  const [includeRasters, setIncludeRasters] = useState(false)
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState<'start' | 'delete' | null>(null)

  const reload = useCallback(async () => {
    if (!token) return
    try {
      setData(await fetchExportOverview(token))
      setReadError(null)
    } catch (err) {
      setReadError(err instanceof ApiError ? err.message : 'Could not read the export’s state')
    }
  }, [token])

  useEffect(() => {
    void reload()
  }, [reload])

  const job = data?.job ?? null
  const working = isWorking(job)
  useEffect(() => {
    if (!working) return
    const id = window.setInterval(() => void reload(), POLL_MS)
    return () => window.clearInterval(id)
  }, [working, reload])

  const act = useCallback(
    async (what: () => Promise<unknown>, failed: string) => {
      setBusy(true)
      setError(null)
      setConfirming(null)
      try {
        await what()
        await reload()
      } catch (err) {
        setError(err instanceof ApiError ? err.message : failed)
      } finally {
        setBusy(false)
      }
    },
    [reload],
  )

  const room = data ? { ...data.estimate, ...data.volume } : null
  const fits = room ? hasRoom(room, includeRasters) : true
  const hasArchive = job?.status === 'completed'

  return (
    <div className="admin">
      <AdminHead
        page="export"
        intro="A copy of everything that you can open without Talus. It is not a backup."
        more={
          <p>
            Talus can make three kinds of copy. A <strong>backup</strong> is a copy Talus can restore from: use it to
            recover this server. The <strong>upgrade’s safety copy</strong> is taken by the upgrade command so it can
            go back if an upgrade fails; it stays on this server and is replaced at the next upgrade. An{' '}
            <strong>export</strong> is a copy you can open without Talus: every layer as a GeoPackage, with photos
            and lists of maps, people and sharing. An export cannot be restored into Talus, and a backup cannot be
            opened in QGIS.
          </p>
        }
        actions={
          <button type="button" className="btn" onClick={() => void reload()}>
            Refresh
          </button>
        }
      />

      {error !== null && <p className="sa__error">{error}</p>}
      {readError !== null && <p className="sa__error">{readError}</p>}

      {data === null || room === null ? (
        <p className="sa__muted">Loading…</p>
      ) : (
        <>
          <h2 className="admin__title" style={{ fontSize: '1rem', marginTop: '1.5rem' }}>
            What an export would hold
          </h2>
          <table className="data-table">
            <tbody>
              <tr>
                <td>Layers and tables</td>
                <td>{fmtCount(data.estimate.layerCount)}</td>
                <td>about {fmtSize(data.estimate.layersBytes)} before it is compressed</td>
              </tr>
              <tr>
                <td>Photos and attachments</td>
                <td>{fmtCount(data.estimate.attachmentCount)}</td>
                <td>{fmtSize(data.estimate.attachmentsBytes)}</td>
              </tr>
              <tr>
                <td>
                  <label>
                    <input
                      type="checkbox"
                      checked={includeRasters}
                      disabled={working || data.estimate.rasterCount === 0}
                      onChange={(e) => setIncludeRasters(e.target.checked)}
                    />{' '}
                    Include imagery
                  </label>
                </td>
                <td>{fmtCount(data.estimate.rasterCount)}</td>
                <td>
                  {data.estimate.rasterCount === 0
                    ? 'This server holds no imagery.'
                    : `${fmtSize(data.estimate.rastersBytes)}. Left out unless ticked: imagery is usually the largest part and often still exists where it came from.`}
                </td>
              </tr>
              <tr>
                <td>Room on the server</td>
                <td />
                <td>
                  {fmtSize(data.volume.freeBytes)} free. An export needs about{' '}
                  {fmtSize(estimateBytes(room, includeRasters))}, and Talus keeps {fmtSize(data.volume.reserveBytes)}{' '}
                  free for the server itself.
                </td>
              </tr>
            </tbody>
          </table>

          {/* Stays in view: it says what the file about to be made holds, and how to keep it. */}
          <Callout tone="warning" className="admin__callout">
            The archive is a plain copy of all your data, private layers and people’s names and email addresses
            included, so keep the downloaded file as carefully as you keep the server.
          </Callout>
          <Fold lead="An export reads every layer, so on a busy server it is best run outside working hours.">
            <p>
              Also in the archive: each web map’s definition, each item’s metadata, and lists of items, people,
              groups and sharing. Never in it: passwords, access tokens, keys and stored connection details. It stays
              on the server for {data.retentionDays} days and is then removed; a file-level backup tool that sweeps
              the storage volume will carry it along until then.
            </p>
          </Fold>

          {!fits && (
            <p className="sa__error">
              There is not enough free space on the server for this export. Free some space, or leave imagery out.
            </p>
          )}

          <p>
            {confirming === 'start' ? (
              <>
                <span className="admin__note">
                  The archive from {fmtWhen(job?.finishedAt ?? null)} will be removed when the new one is complete.{' '}
                </span>
                <button
                  type="button"
                  className="btn btn--primary"
                  disabled={busy}
                  onClick={() => void act(() => startExport(token, includeRasters), 'Could not start the export')}
                >
                  Yes, start a new export
                </button>{' '}
                <button type="button" className="btn" onClick={() => setConfirming(null)}>
                  Keep the current one
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn btn--primary"
                disabled={busy || working || !fits}
                onClick={() =>
                  hasArchive
                    ? setConfirming('start')
                    : void act(() => startExport(token, includeRasters), 'Could not start the export')
                }
              >
                Start export
              </button>
            )}
          </p>

          <h2 className="admin__title" style={{ fontSize: '1rem', marginTop: '1.5rem' }}>
            {working ? 'The export now running' : 'The last export'}
          </h2>
          {job === null ? (
            <p className="sa__muted">No export has been made on this server.</p>
          ) : (
            <>
              {data.lastAttempt !== null && attemptSentence(data.lastAttempt, fmtWhen(data.lastAttempt.createdAt)) !== '' && (
                <p className="sa__error">{attemptSentence(data.lastAttempt, fmtWhen(data.lastAttempt.createdAt))}</p>
              )}
              <p>
                <strong>{statusSentence(job)}</strong>
              </p>
              <table className="data-table">
                <tbody>
                  <tr>
                    <td>Started</td>
                    <td>{fmtWhen(job.createdAt)}</td>
                  </tr>
                  {job.finishedAt !== null && (
                    <tr>
                      <td>Finished</td>
                      <td>{fmtWhen(job.finishedAt)}</td>
                    </tr>
                  )}
                  <tr>
                    <td>Imagery</td>
                    <td>{job.includeRasters ? 'Included' : 'Left out'}</td>
                  </tr>
                  {job.status === 'completed' && (
                    <>
                      <tr>
                        <td>File</td>
                        <td>
                          {job.archiveName} ({fmtSize(job.archiveBytes)})
                        </td>
                      </tr>
                      <tr>
                        <td>SHA-256</td>
                        <td>
                          <code>{job.archiveSha256}</code>
                        </td>
                      </tr>
                      <tr>
                        <td>Removed from the server</td>
                        <td>
                          {fmtWhen(job.expiresAt)} ({removedWhen(job.expiresAt, new Date())})
                        </td>
                      </tr>
                      <tr>
                        <td>Downloaded</td>
                        <td>
                          {job.downloadCount === 0
                            ? 'Not yet'
                            : `${fmtCount(job.downloadCount)} time${job.downloadCount === 1 ? '' : 's'}, last ${fmtWhen(job.lastDownloadedAt)}`}
                        </td>
                      </tr>
                    </>
                  )}
                </tbody>
              </table>

              <p style={{ marginTop: '0.75rem' }}>
                {working && (
                  <button
                    type="button"
                    className="btn"
                    disabled={busy || job.cancelRequested}
                    onClick={() => void act(() => cancelExport(token, job.id), 'Could not cancel the export')}
                  >
                    Cancel
                  </button>
                )}
                {job.status === 'completed' && confirming !== 'delete' && (
                  <>
                    <button
                      type="button"
                      className="btn"
                      disabled={busy}
                      onClick={() => void act(() => downloadExport(token, job.id), 'Could not start the download')}
                    >
                      Download
                    </button>{' '}
                    <button type="button" className="btn btn--danger" disabled={busy} onClick={() => setConfirming('delete')}>
                      Delete now
                    </button>
                  </>
                )}
                {job.status === 'completed' && confirming === 'delete' && (
                  <>
                    <span className="admin__note">Delete this archive from the server? </span>
                    <button
                      type="button"
                      className="btn btn--primary btn--danger"
                      disabled={busy}
                      onClick={() => void act(() => deleteExport(token, job.id), 'Could not delete the archive')}
                    >
                      Yes, delete it
                    </button>{' '}
                    <button type="button" className="btn" onClick={() => setConfirming(null)}>
                      Keep it
                    </button>
                  </>
                )}
              </p>

              {job.warnings.length > 0 && (
                <>
                  <p className="admin__note" style={{ marginTop: '1rem' }}>
                    Things to know about this export ({fmtCount(job.warnings.length)}). They are also in the
                    archive’s README.
                  </p>
                  <ul>
                    {job.warnings.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
        </>
      )}
    </div>
  )
}
