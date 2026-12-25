/// <reference types="node" />
// Import can be opened from the Maps tab, where an ArcGIS web map comes in; any other source can then be
// chosen in it. When what it made is a layer and the person presses "Open catalog", the Catalog must be on
// the tab that lists layers, or the new layer is nowhere on the screen they are sent to.
//
// Nothing in this repository draws the Catalog, so this reads its source: what the Catalog does when the
// wizard says a layer was made.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const source = readFileSync(new URL('./CatalogView.tsx', import.meta.url), 'utf8')

test('a layer made by Import is shown on the Layers tab, whichever tab Import was opened from', () => {
  const wizard = source.slice(source.indexOf('<ImportWizard'))
  const told = /onImported=\{\(\) => \{([^}]*)\}\}/.exec(wizard.slice(0, wizard.indexOf('/>')))
  assert.ok(told, 'the Catalog hears that a layer was made')
  assert.match(told[1], /setMode\('layers'\)/, 'and goes to the tab that lists it')
  assert.match(told[1], /reloadLayers\(\)/, 'with the list read again')
})
