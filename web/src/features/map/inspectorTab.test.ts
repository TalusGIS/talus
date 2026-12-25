/// <reference types="node" />
// Which tab of the map's inspector is shown for the layer now chosen. The person's own choice of tab stands
// from one layer to the next, except where the layer chosen has no such tab for them: a layer they do not
// manage has neither Style nor Form, and a view they do manage has Style and no Form. Left on a tab the layer
// does not have, the inspector showed that tab chosen and greyed, with nothing under it.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { shownTab } from './inspectorTab.ts'

const managed = { canManage: true, canForm: true }
const managedView = { canManage: true, canForm: false }
const notMine = { canManage: false, canForm: false }

test('a tab the layer has for this person is the one shown', () => {
  for (const tab of ['style', 'form', 'visibility', 'filter', 'labels', 'popup'] as const) assert.equal(shownTab(tab, managed), tab)
  assert.equal(shownTab('style', managedView), 'style')
  assert.equal(shownTab('filter', notMine), 'filter')
  assert.equal(shownTab('form', null), 'form', 'no layer chosen: nothing to move away from')
})

test('Style or Form on a layer the person does not manage shows Filter', () => {
  assert.equal(shownTab('style', notMine), 'filter')
  assert.equal(shownTab('form', notMine), 'filter')
})

test('Form on a view the person manages shows Style, which a view has', () => {
  assert.equal(shownTab('form', managedView), 'style')
})

test('the map asks this rule which tab to show, by what it tells the tab strip of the layer', () => {
  const map = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
  assert.match(map, /const tab: InspectorTab = shownTab\(inspectorTab, cfg \? \{ canManage: cfg\.canManage, canForm: cfg\.canManage && isSlotId\(cfg\.id\) \} : null\)/)
  assert.match(map, /canForm: cfg\.canManage && isSlotId\(cfg\.id\),/, 'the tab strip is told the same')
})
