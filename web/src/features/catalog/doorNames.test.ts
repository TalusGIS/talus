/// <reference types="node" />
// The Catalog has two doors for bringing data in and for making a layer: Import and New layer. Five other
// buttons once shared that work, and sentences all over the portal sent a person to one of them by name. A
// sentence that names a button which is no longer there sends its reader looking for nothing. Read from the
// source, so a new sentence that names one of them fails here.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

import '../../testing/screen.ts'

const SRC = fileURLToPath(new URL('../../', import.meta.url))

// The buttons that are gone, as they read. The geocoding button had two names over time, with and without
// "Batch"; the match is on the letters as written, so each is listed.
const GONE = ['Import data', 'Geocode addresses', 'Batch geocode addresses', 'New task layer', 'New layer from an XLSForm', 'Import an ArcGIS web map']

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.(ts|tsx|css)$/.test(name) && !/\.test\.ts$/.test(name) ? [path] : []
  })
}

test('no sentence, label or comment names a Catalog button that is gone', () => {
  const found: string[] = []
  for (const file of sources(SRC)) {
    readFileSync(file, 'utf8').split('\n').forEach((line, i) => {
      for (const name of GONE) if (line.includes(name)) found.push(`${relative(SRC, file)}:${i + 1} names “${name}”`)
    })
  }
  assert.deepEqual(found, [])
})

test('the ways forward name the doors as a person finds them', async () => {
  Object.assign(globalThis, { window: globalThis })
  const { prepareFile, UseImportDataError, MAX_FILE_MB } = await import('../map/addFromFile.ts')
  const big = { name: 'parcels.gpkg', size: (MAX_FILE_MB + 1) * 1024 * 1024 } as File
  await assert.rejects(prepareFile(big, 'token'), (err: Error) => {
    assert.ok(err instanceof UseImportDataError, 'the panel offers the door as a button for this refusal')
    assert.match(err.message, /Import in the Catalog takes files up to 2 GB\.$/)
    return true
  })
})
