/// <reference types="node" />
// What the file picker's box says of the files chosen.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { chosenFile, fileSizeLabel } from './filePickerLabel.ts'

test('a size reads in the unit a person would say', () => {
  assert.equal(fileSizeLabel(0), '0 B')
  assert.equal(fileSizeLabel(1023), '1023 B')
  assert.equal(fileSizeLabel(1024), '1 KB')
  assert.equal(fileSizeLabel(320 * 1024), '320 KB')
  assert.equal(fileSizeLabel(1024 * 1024), '1.0 MB')
  assert.equal(fileSizeLabel(1.44 * 1024 * 1024), '1.4 MB')
})

test('one file shows its name and its size; several show how many; none shows nothing', () => {
  assert.equal(chosenFile([]), null)
  assert.deepEqual(chosenFile([{ name: 'roads.gpkg', size: 2 * 1024 * 1024 }]), { name: 'roads.gpkg', size: '2.0 MB' })
  assert.deepEqual(chosenFile([{ name: 'a.jpg', size: 1 }, { name: 'b.jpg', size: 2 }]), { name: '2 files', size: null })
})
