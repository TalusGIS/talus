/// <reference types="node" />
// Sign out takes the whole page away without going through the router, so the screens that hold unsaved work
// are asked first, and once the person has chosen to go they are not warned a second time by the browser.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { goingAnyway, holdsWork, letGoOfWork, unsavedNow } from './unsavedWork.ts'

test('nothing holds work until a screen says it may, and then only while it does', () => {
  assert.equal(unsavedNow(), null)
  let changed = false
  const off = holdsWork('dashboard', () => changed)
  assert.equal(unsavedNow(), null, 'opened, nothing changed')
  changed = true
  assert.equal(unsavedNow(), 'dashboard')
  const offMap = holdsWork('map', () => true)
  assert.equal(unsavedNow(), 'dashboard', 'the first that holds some is named')
  off()
  assert.equal(unsavedNow(), 'map')
  offMap()
  assert.equal(unsavedNow(), null, 'a screen that has left holds nothing')
})

test('having chosen to go, no warning is due for a few seconds, and then it is again', () => {
  assert.equal(goingAnyway(1_000), false)
  letGoOfWork(1_000)
  assert.equal(goingAnyway(2_000), true)
  assert.equal(goingAnyway(15_999), true)
  assert.equal(goingAnyway(16_001), false, 'the page did not leave after all: the warnings are back')
})
