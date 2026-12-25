/// <reference types="node" />
// The first save of a map asks for a title in a dialog. When the server refused, the reason was written in
// the map's notices, which lie under the dialog's overlay: the button went from "Saving…" back to "Save" and
// the dialog said nothing. The reason belongs in the dialog, in its fixed line above the buttons.
//
// The map cannot be drawn in a test here, so this reads its source.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const map = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
const firstSave = map.slice(map.indexOf('async function createSavedMap('), map.indexOf('async function updateSavedMap('))
const dialog = map.slice(map.indexOf('function SaveMapDialog('))

test('a refused first save is said in the Save map dialog', () => {
  assert.notEqual(firstSave, '', 'the first save is where it was')
  assert.match(firstSave, /catch \(err\) \{\s*setSaveRefused\(/, 'the reason is kept for the dialog')
  assert.doesNotMatch(firstSave, /catch \(err\) \{\s*setMapNotice\(/, 'and not written under it')
  assert.match(map, /<SaveMapDialog[^>]*\berror=\{saveRefused\}/)
  assert.match(dialog.slice(0, dialog.indexOf('\n}\n')), /<DialogError>\{error\}<\/DialogError>/, 'in the fixed line above its buttons')
})

test('each try, and each opening of the dialog, starts with nothing said', () => {
  assert.match(firstSave, /setSaving\(true\)\s*setSaveRefused\(null\)/)
  assert.match(map, /setSaveRefused\(null\)\s*setSaveOpen\(true\)/)
})
