/// <reference types="node" />
// Import's "Existing layer" lists the layers a file's features could be added to. It was handed the Catalog's
// list as filtered at that moment (the search box, Favorites, a sharing filter, "Owned by me"), all of which
// are behind the wizard and say nothing in it: with "hyd" in the search only layers named so were offered, and
// with a search that matched nothing the choice was off with "You have no layers to add to yet".
//
// Nothing in this repository draws the Catalog, so this reads its source.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const source = readFileSync(new URL('./CatalogView.tsx', import.meta.url), 'utf8')

test('the layers Import can add to are every layer read, not the ones the Catalog’s filters are showing', () => {
  const wizard = source.slice(source.indexOf('<ImportWizard'))
  const targets = /appendTargets=\{([\s\S]*?)\}\n\s+accessToken/.exec(wizard)
  assert.ok(targets, 'the wizard is handed its targets')
  assert.match(targets[1], /\(layers \?\? \[\]\)/, 'from the whole list')
  assert.doesNotMatch(targets[1], /\bvisible\b/, 'not from what the filters leave')
  assert.match(targets[1], /renderMode !== 'features'/, 'still no view')
  assert.match(targets[1], /geomType !== 'none'/, 'and still no table')
})
