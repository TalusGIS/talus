/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

const { fileToBase64, guideUrl, reportCsv } = await import('./xlsformReport.ts')

test('a report row links to its guide section, and nothing that is not an anchor becomes a link', () => {
  assert.equal(guideUrl('repeats', 'v1.3.0'), 'https://github.com/TalusGIS/talus/blob/v1.3.0/docs/guide-layers.md#repeats')
  assert.equal(guideUrl('repeats', undefined), 'https://github.com/TalusGIS/talus/blob/main/docs/guide-layers.md#repeats')
  assert.equal(guideUrl(undefined, 'v1'), null)
  assert.equal(guideUrl('x"><script>', 'v1'), null)
  assert.equal(guideUrl('../../evil', 'v1'), null)
})

test('the report as CSV, with names a spreadsheet would run as formulas made harmless', () => {
  const csv = reportCsv([
    { sheet: 'survey', row: 4, name: '=HYPERLINK("x")', outcome: 'not_converted', became: '', reason: 'A, "b"',
      instead: 'Do this', guide: 'repeats' },
    { sheet: 'survey', row: 5, name: 'plain', outcome: 'converted', became: 'Text field' },
  ], 'v1')
  const lines = csv.trim().split('\r\n')
  assert.equal(lines[0], 'Sheet,Row,Name,Outcome,Became,Reason,What to do in Talus,Guide')
  assert.ok(lines[1].includes(`"'=HYPERLINK(""x"")"`), lines[1])
  assert.ok(lines[1].includes('"A, ""b"""'), lines[1])
  assert.ok(lines[1].includes('Not converted'))
  assert.equal(lines[2], 'survey,5,plain,Converted,Text field,,,')
})

test('a file read as base64', async () => {
  assert.equal(await fileToBase64(new Blob([new Uint8Array([0, 1, 2, 250, 255])])), 'AAEC+v8=')
})
