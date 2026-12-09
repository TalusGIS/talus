/**
 * The words on Admin -> Export everything, kept apart from the page so they can be tested.
 * Types are declared here in the shape the API returns, so this file needs nothing from the page.
 */

export interface ExportJobText {
  status: 'pending' | 'running' | 'completed' | 'failed' | 'canceled' | 'removed'
  cancelRequested: boolean
  layersTotal: number | null
  layersDone: number
  rowsWritten: number
  filesWritten: number
  archiveBytes: number | null
  error: string | null
  expiresAt: string | null
  removedBecause: 'expired' | 'deleted' | 'replaced' | null
  includeRasters: boolean
}

export interface ExportRoom {
  layersBytes: number
  attachmentsBytes: number
  rastersBytes: number
  freeBytes: number
  reserveBytes: number
}

/** A size a person can read: 1,536 bytes is "1.5 KB". */
export function fmtSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return '—'
  const units = ['bytes', 'KB', 'MB', 'GB', 'TB']
  let v = bytes
  let u = 0
  while (v >= 1024 && u < units.length - 1) {
    v /= 1024
    u += 1
  }
  if (u === 0) return `${v} bytes`
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[u]}`
}

export function fmtCount(n: number): string {
  return n.toLocaleString('en-US')
}

/** What an export would need on disk: the layers and attachments, and imagery when it is ticked. */
export function estimateBytes(room: ExportRoom, includeRasters: boolean): number {
  return room.layersBytes + room.attachmentsBytes + (includeRasters ? room.rastersBytes : 0)
}

/** Whether the server would take the export: the estimate and the reserve must both fit in what is free. */
export function hasRoom(room: ExportRoom, includeRasters: boolean): boolean {
  return room.freeBytes >= estimateBytes(room, includeRasters) + room.reserveBytes
}

/** True while the page should keep asking the server how the export is going. */
export function isWorking(job: ExportJobText | null): boolean {
  return job !== null && (job.status === 'pending' || job.status === 'running')
}

/** One sentence saying where an export stands. */
export function statusSentence(job: ExportJobText): string {
  switch (job.status) {
    case 'pending':
      return 'Waiting to start.'
    case 'running': {
      if (job.cancelRequested) return 'Stopping…'
      const of = job.layersTotal === null ? '' : ` of ${fmtCount(job.layersTotal)}`
      const files = job.filesWritten > 0 ? `, ${fmtCount(job.filesWritten)} files` : ''
      return `Writing: ${fmtCount(job.layersDone)}${of} layers done, ${fmtCount(job.rowsWritten)} rows${files}.`
    }
    case 'completed':
      return `Ready: ${fmtCount(job.layersDone)} layers, ${fmtCount(job.rowsWritten)} rows, ${fmtSize(job.archiveBytes)}.`
    case 'failed':
      return job.error ? `Failed: ${job.error}` : 'Failed.'
    case 'canceled':
      return 'Canceled. Nothing was kept.'
    case 'removed':
      if (job.removedBecause === 'expired') return 'The archive was removed when its time was up.'
      if (job.removedBecause === 'replaced') return 'The archive was removed when a newer export finished.'
      return 'The archive was deleted.'
  }
}

/**
 * What became of a newer export that left no archive, said above an older archive that is still on
 * the server. Empty when there is nothing to say (the newer one is not canceled or failed).
 */
export function attemptSentence(attempt: ExportJobText | null, started: string): string {
  if (attempt === null) return ''
  const tail = ' The archive below is from the export before it.'
  if (attempt.status === 'canceled') return `A newer export, started ${started}, was canceled.${tail}`
  if (attempt.status === 'failed') {
    const why = attempt.error ? `: ${attempt.error.replace(/\.$/, '')}` : ''
    return `A newer export, started ${started}, failed${why}.${tail}`
  }
  return ''
}

/** "in 6 days", "tomorrow", "today": how long until `iso`, counted from `now`. */
export function removedWhen(iso: string | null, now: Date): string {
  if (!iso) return ''
  const then = new Date(iso)
  if (Number.isNaN(then.getTime())) return ''
  const days = Math.floor((then.getTime() - now.getTime()) / 86_400_000)
  if (days <= 0) return 'today'
  if (days === 1) return 'tomorrow'
  return `in ${days} days`
}
