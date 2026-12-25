/// <reference types="node" />
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

// Once a view is made, "Create view" gives way to "Create another view", which must be pressed before another
// can be made. In the same place, the second press of a double-click on it landed on "Create view" as it came
// back. (Read from the section's source: its form needs a layer's columns to be drawn.)
test('"Create another view" stands at the other end of the footer from "Create view"', () => {
  const section = readFileSync(new URL('./CreateViewSection.tsx', import.meta.url), 'utf8')
  assert.match(section, /<DialogActions lead>\s*<button[\s\S]{0,120}?>\s*Create another view/)
  assert.doesNotMatch(section, /<DialogActions>\s*\{created \? \(\s*<button/, 'not in the place where Create view is drawn')
})
