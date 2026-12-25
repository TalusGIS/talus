/// <reference types="node" />
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import type { WebMapDefinition } from '@/lib/api'
import { clearDraft, dropUnnamedDrafts, keepsDraft, readDraft, writeDraft } from './mapDraft.ts'

const held = new Map<string, string>()
const storage = {
  get length() { return held.size }, key: (i: number) => [...held.keys()][i] ?? null, getItem: (k: string) => held.get(k) ?? null,
  setItem: (k: string, v: string) => void held.set(k, v), removeItem: (k: string) => void held.delete(k), clear: () => held.clear(),
}
Object.defineProperty(globalThis, 'localStorage', { value: storage, configurable: true })

const drawn = (basemap: string) => ({ basemap }) as unknown as WebMapDefinition

test('unsaved changes to a map are offered to the person who made them, and to nobody else', () => {
  writeDraft('ana', 'm1', drawn('ana’s'))
  assert.deepEqual(readDraft('ana', 'm1')?.definition, drawn('ana’s'), 'also after signing out and in again')
  assert.equal(readDraft('bo', 'm1'), null)
  assert.equal(readDraft(undefined, 'm1'), null)
  assert.equal(readDraft('ana', 'm2'), null)
})

test('what the next person does with the same map leaves the first one’s draft alone', () => {
  writeDraft('bo', 'm1', drawn('bo’s'))
  clearDraft('bo', 'm1') // saved, discarded, or nothing changed
  clearDraft(undefined, 'm1')
  writeDraft(undefined, 'm1', drawn('nobody’s'))
  assert.deepEqual(readDraft('ana', 'm1')?.definition, drawn('ana’s'))
  assert.equal(held.size, 1)
})

test('a draft an earlier release kept, with no person on it, is offered to nobody and removed at the start', () => {
  const old = JSON.stringify({ savedAt: '2026-12-01T08:00:00Z', definition: drawn('whose?') })
  for (const id of ['m1', 'm3', 'm4']) held.set(`talus:mapDraft:${id}`, old)
  held.set('talus-theme', 'dark')
  for (const person of ['ana', 'bo', undefined]) assert.equal(readDraft(person, 'm3'), null)
  dropUnnamedDrafts()
  assert.deepEqual([...held.keys()].filter((k) => k.startsWith('talus:mapDraft:')), [])
  assert.ok(readDraft('ana', 'm1'))
  assert.equal(held.get('talus-theme'), 'dark')
  assert.match(readFileSync(new URL('../../main.tsx', import.meta.url), 'utf8'), /^dropUnnamedDrafts\(\)/m)
})

test('a browser that refuses its storage changes nothing else', () => {
  Object.defineProperty(globalThis, 'localStorage', { get: () => { throw new Error('blocked') }, configurable: true })
  writeDraft('ana', 'm1', drawn('x'))
  assert.equal(readDraft('ana', 'm1'), null)
  clearDraft('ana', 'm1')
  dropUnnamedDrafts()
  Object.defineProperty(globalThis, 'localStorage', { value: storage, configurable: true })
})

test('the map passes the person on every time', () => {
  const map = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
  const calls = [...map.matchAll(/\b(?:read|write|clear)Draft\((\w+),/g)].map((m) => m[1])
  assert.equal(calls.length, 6)
  assert.deepEqual([...new Set(calls)], ['person'])
  assert.doesNotMatch(map, /localStorage\.\w+\([^)]*[dD]raft/)
})

// A story's stage and a dashboard's map widget draw the map itself, signed in, and change it as they go: a
// story step shows its own layers, a dashboard's filter narrows a layer. To the map that looks like an edit by
// someone who manages it. It is not theirs to save there (such a map has no Save), so no draft of it is kept,
// none is offered, none is cleared, and the browser is not asked to warn before the tab closes.
test('only the map page keeps a draft: a map drawn inside a story, a dashboard or an embed keeps none', () => {
  const page = { embed: false, saved: true, editable: true, signedIn: true }
  assert.equal(keepsDraft(page), true)
  assert.equal(keepsDraft({ ...page, embed: true }), false, 'drawn inside something else')
  assert.equal(keepsDraft({ ...page, saved: false }), false, 'a map never saved has nothing to reopen')
  assert.equal(keepsDraft({ ...page, editable: false }), false, 'not this person’s to save')
  assert.equal(keepsDraft({ ...page, signedIn: false }), false)
})

test('the map asks that rule before it writes, clears or offers a draft, and an inner map is never "unsaved"', () => {
  const map = readFileSync(new URL('./AssetMap.tsx', import.meta.url), 'utf8')
  const lineOf = (call: RegExp): string[] => map.split('\n').filter((l) => call.test(l))
  // Every write and clear of the autosave, and the read that makes the offer, sit behind the rule.
  assert.match(map, /if \(!keepsDraft\(\{ embed, saved: savedMap !== null, editable: mapEditable, signedIn: !!accessToken \}\) \|\| draftOffer !== null\) return/)
  assert.match(map, /else if \(keepsDraft\(\{ embed, saved: true, editable: wm\.canManage, signedIn: !!accessToken \}\)\) \{\s*const d = readDraft\(person, wm\.id\)/)
  assert.equal(lineOf(/\breadDraft\(/).length, 1, 'the one read is the one checked above')
  // The rule the leave warning reads: never true for a map drawn inside something else.
  assert.match(map, /dirtyCheckRef\.current = \(\) =>\s*!embed && mapEditable && /)
})
