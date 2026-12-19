/// <reference types="node" />
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

import { asShown, groupsOf, listedGroups, sharingMoved, tierOf, type ShareTier, type StoredShares } from './sharesEdit.ts'

const shares = (tier: ShareTier, ...groups: string[]): StoredShares => ({
  organizationOnly: tier === 'org',
  publicAccess: tier === 'public',
  groups: groups.map((group_id) => ({ group_id, display_name: group_id })),
})
const moved = (opened: StoredShares, tier: ShareTier, ticked: string[], now: StoredShares) => sharingMoved(opened, tier, new Set(ticked), now)

test('with nobody else in between, what the dialog shows is saved', () => {
  for (const opened of [shares('owner'), shares('org', 'parks'), shares('public', 'parks', 'roads')]) {
    for (const tier of ['owner', 'org', 'public'] as const) {
      assert.equal(moved(opened, tier, ['roads'], opened), false)
      const sent = asShown(tier, new Set(['roads']))
      assert.equal(tierOf({ ...sent, groups: [] }), tier)
      assert.deepEqual(sent.groups, ['roads'])
    }
  }
})

test('"Owner Only" on the screen is never saved as anything wider', () => {
  // published and withdrawn in another tab of the same dialog; a colleague; a save whose answer was lost
  assert.equal(moved(shares('owner'), 'owner', [], shares('public')), true)
  assert.equal(moved(shares('owner'), 'owner', [], shares('owner', 'parks')), true)
  assert.deepEqual(asShown('owner', new Set()), { organizationOnly: false, publicAccess: false, groups: [] })
})

test('a withdrawal by somebody else is not undone by ticking a group', () => {
  assert.equal(moved(shares('public', 'parks'), 'public', ['parks', 'roads'], shares('owner', 'parks')), true)
})

test('a save that was stored, its answer lost, can be pressed again', () => {
  assert.equal(moved(shares('owner'), 'public', ['parks'], shares('public', 'parks')), false)
})

test('the order of the groups is nothing', () => {
  assert.equal(moved(shares('org', 'a', 'b'), 'owner', [], shares('org', 'b', 'a')), false)
  assert.deepEqual([...groupsOf(shares('org', 'b', 'a'))].sort(), ['a', 'b'])
})

test('a group the item is shared with is listed, also when this person cannot share with it', () => {
  const parks = { group_id: 'parks' }, fire = { group_id: 'fire' }
  assert.deepEqual(listedGroups([parks], [fire, parks]), [parks, fire])
  assert.deepEqual(listedGroups([parks], []), [parks])
  assert.deepEqual(listedGroups([], [fire]), [fire])
})

test('every sharing dialog asks before it saves, sends what it shows, and lists every group it sends', () => {
  const dialogs = ['Layer', 'Map', 'Raster', 'ExternalRef', 'FieldProject'].map((d) => `./Manage${d}Dialog.tsx`)
  for (const dialog of [...dialogs, '../../../../paid/web/src/talus_plus/ShareDialog.tsx']) {
    const file = new URL(dialog, import.meta.url)
    if (dialog.includes('/paid/') && !existsSync(file)) continue // not in every copy of the source
    const source = readFileSync(file, 'utf8')
    assert.match(source, /if \(sharingMoved\(shared, level, selected, now\)\)/, dialog)
    assert.match(source, /asShown\(level, selected\)/, dialog)
    assert.match(source, /sharedWith=\{shared\?\.groups\}/, dialog)
    assert.match(source, /busy=\{(saving|shareSaving)\}/, dialog)
  }
})
