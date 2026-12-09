/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  attemptSentence,
  estimateBytes,
  fmtSize,
  hasRoom,
  isWorking,
  removedWhen,
  statusSentence,
  type ExportJobText,
} from './exportText.ts'

function job(over: Partial<ExportJobText>): ExportJobText {
  return {
    status: 'running', cancelRequested: false, layersTotal: 31, layersDone: 9, rowsWritten: 690207, filesWritten: 0,
    archiveBytes: null, error: null, expiresAt: null, removedBecause: null, includeRasters: false, ...over,
  }
}

const ROOM = { layersBytes: 1000, attachmentsBytes: 200, rastersBytes: 5000, freeBytes: 2000, reserveBytes: 500 }

test('a size reads as a person would say it', () => {
  assert.equal(fmtSize(0), '0 bytes')
  assert.equal(fmtSize(1536), '1.5 KB')
  assert.equal(fmtSize(323702631), '309 MB')
  assert.equal(fmtSize(5 * 1024 ** 3), '5.0 GB')
  assert.equal(fmtSize(null), '—')
  assert.equal(fmtSize(-1), '—')
})

test('imagery counts toward the estimate only when it is ticked', () => {
  assert.equal(estimateBytes(ROOM, false), 1200)
  assert.equal(estimateBytes(ROOM, true), 6200)
})

test('there is room only if the estimate and the reserve both fit', () => {
  assert.equal(hasRoom(ROOM, false), true) // 1200 + 500 <= 2000
  assert.equal(hasRoom({ ...ROOM, freeBytes: 1699 }, false), false)
  assert.equal(hasRoom({ ...ROOM, freeBytes: 1700 }, false), true)
  assert.equal(hasRoom(ROOM, true), false) // imagery does not fit
})

test('the page keeps asking only while an export is waiting or running', () => {
  assert.equal(isWorking(null), false)
  assert.equal(isWorking(job({ status: 'pending' })), true)
  assert.equal(isWorking(job({ status: 'running' })), true)
  for (const status of ['completed', 'failed', 'canceled', 'removed'] as const) {
    assert.equal(isWorking(job({ status })), false)
  }
})

test('each state has one plain sentence', () => {
  assert.equal(statusSentence(job({ status: 'pending' })), 'Waiting to start.')
  assert.equal(statusSentence(job({})), 'Writing: 9 of 31 layers done, 690,207 rows.')
  assert.equal(statusSentence(job({ filesWritten: 5 })), 'Writing: 9 of 31 layers done, 690,207 rows, 5 files.')
  assert.equal(statusSentence(job({ layersTotal: null, layersDone: 0, rowsWritten: 0 })), 'Writing: 0 layers done, 0 rows.')
  assert.equal(statusSentence(job({ cancelRequested: true })), 'Stopping…')
  assert.equal(
    statusSentence(job({ status: 'completed', layersDone: 31, rowsWritten: 1143003, archiveBytes: 323702631 })),
    'Ready: 31 layers, 1,143,003 rows, 309 MB.',
  )
  assert.equal(statusSentence(job({ status: 'failed', error: 'The export was interrupted.' })), 'Failed: The export was interrupted.')
  assert.equal(statusSentence(job({ status: 'failed' })), 'Failed.')
  assert.equal(statusSentence(job({ status: 'canceled' })), 'Canceled. Nothing was kept.')
  assert.equal(statusSentence(job({ status: 'removed', removedBecause: 'expired' })), 'The archive was removed when its time was up.')
  assert.equal(statusSentence(job({ status: 'removed', removedBecause: 'replaced' })), 'The archive was removed when a newer export finished.')
  assert.equal(statusSentence(job({ status: 'removed', removedBecause: 'deleted' })), 'The archive was deleted.')
})

test('when an archive will be removed, counted in whole days', () => {
  const now = new Date('2026-12-05T12:00:00Z')
  assert.equal(removedWhen('2026-12-12T12:00:00Z', now), 'in 7 days')
  assert.equal(removedWhen('2026-12-06T13:00:00Z', now), 'tomorrow')
  assert.equal(removedWhen('2026-12-05T23:00:00Z', now), 'today')
  assert.equal(removedWhen('2026-12-01T00:00:00Z', now), 'today')
  assert.equal(removedWhen(null, now), '')
  assert.equal(removedWhen('nonsense', now), '')
})

test('a newer export that left no archive is named above the older archive', () => {
  assert.equal(attemptSentence(null, '5 Dec'), '')
  assert.equal(
    attemptSentence(job({ status: 'canceled' }), '5 Dec, 3:10 PM'),
    'A newer export, started 5 Dec, 3:10 PM, was canceled. The archive below is from the export before it.',
  )
  assert.equal(
    attemptSentence(job({ status: 'failed', error: 'The export was interrupted.' }), '5 Dec'),
    'A newer export, started 5 Dec, failed: The export was interrupted. The archive below is from the export before it.',
  )
  assert.equal(
    attemptSentence(job({ status: 'failed' }), '5 Dec'),
    'A newer export, started 5 Dec, failed. The archive below is from the export before it.',
  )
  // a newer one that is running or finished is the page's own job, never a "last attempt"
  assert.equal(attemptSentence(job({ status: 'running' }), '5 Dec'), '')
  assert.equal(attemptSentence(job({ status: 'completed' }), '5 Dec'), '')
})
