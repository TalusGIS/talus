/// <reference types="node" />
// A list the Catalog cannot read again must not take the screen, and any open dialog, with it.
//
// The defect: the layer list is read again each time the sign-in renews, and one failed read put an
// error line in place of the whole screen. A dialog open at that moment was unmounted, with its typed
// input or the report of a copy still running, and the error stayed after later reads succeeded.
//
// Nothing in this repository renders this screen, so this is a check of the source, not of what is
// drawn: the only whole-screen returns are the ones below, and every failed read has a good read that
// clears it. It keeps the early return from coming back; it does not prove a dialog stays open.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const source = readFileSync(new URL('./CatalogView.tsx', import.meta.url), 'utf8')
const screen = source.slice(source.indexOf('export default function CatalogView()'))

test('a failed read replaces the screen only when the layers were never read', () => {
  const mainReturn = screen.indexOf('<div className="catalog">')
  assert.notEqual(mainReturn, -1)
  // The conditions, at the top level of the component, that return before the dialogs are reached.
  const early = [...screen.slice(0, mainReturn).matchAll(/^ {2}if \((.+?)\) (?:return\b|\{)/gm)].map((m) => m[1])
  assert.deepEqual(early, ['!layers', 'layerId'])
})

test('every list that can fail is cleared by its next good read', () => {
  const lists = ['layers', 'maps', 'rasters', 'refs', 'projects']
  const named = (call: string) => [...screen.matchAll(new RegExp(`${call}\\('(\\w+)'`, 'g'))].map((m) => m[1])
  assert.deepEqual([...new Set(named('listFailed'))].sort(), [...lists].sort())
  assert.deepEqual(named('listRead').sort(), named('listFailed').sort())
})

test('the dialogs are drawn once, after every early return', () => {
  const last = screen.lastIndexOf('if (layerId)')
  for (const dialog of ['ArcgisWebMapImportDialog', 'ImportDataDialog', 'BatchGeocodeDialog', 'ManageLayerDialog']) {
    const at = [...screen.matchAll(new RegExp(`<${dialog}\\b`, 'g'))].map((m) => m.index)
    assert.equal(at.length, 1, dialog)
    assert.ok(at[0] > last, dialog)
  }
})

test('each list is read in one place, which keeps the order of its answers', () => {
  // An older answer that landed last put a deleted row back, so every read asks whether it still counts.
  for (const [list, read] of [['layers', 'fetchMyLayers'], ['maps', 'fetchMyWebMaps'], ['rasters', 'fetchMyRasters'], ['refs', 'fetchMyExternalRefs'], ['projects', 'fetchMyFieldProjects']]) {
    assert.equal(screen.split(`${read}(`).length - 1, 1, read)
    assert.match(screen, new RegExp(`const counts = reads\\.${list}\\.begin\\(\\)[^}]*?${read}\\(`), list)
    assert.match(screen, new RegExp(`changedHere\\('${list}'\\)`), `${list}: a change made here starts an older read again`)
  }
})
