import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { dropRetiredCaches, RETIRED_CACHES } from './retiredCaches.ts'
import { dropSignOutCaches, SIGN_OUT_CACHES } from './signOutCaches.ts'
import { workerCaching } from './workerCaching.ts'

const ORIGIN = 'https://gis.example.org'

/** The caches that would keep the answer to a GET of this address. */
function keptIn(address: string): string[] {
  const url = new URL(address, ORIGIN)
  return workerCaching(true)
    .filter((rule) => rule.urlPattern({ url, request: { method: 'GET' } }))
    .map((rule) => rule.options.cacheName)
}

// Reads whose stale copy did harm: a sharing setting saved back, an old export, one person's list
// shown to another.
const READS = [
  '/layers',
  '/layers/tal_1/features?limit=100',
  '/layers/tal_1/export?format=csv',
  '/layers/tal_1/shares',
  '/layers/tal_1/form',
  '/layers/tal_1/renderer',
  '/layers/tal_1/attachments/9/content',
  '/me/layers',
  '/me/web-maps',
  '/me/tokens',
  '/domains',
  '/custom-domains',
  '/open-data/layers/tal_1/curation',
  '/web-maps/1',
  '/admin/users',
]

test('no read of the API is kept, on an installed server or with the API at its own address', () => {
  for (const read of READS) {
    for (const base of ['/api/v1', '/talus/api/v1', '', 'http://localhost:8000']) {
      assert.deepEqual(keptIn(`${base}${read}`), [], `${base}${read}`)
    }
  }
})

test('nothing at all under /api/ is kept, tiles and pictures among it', () => {
  for (const path of ['tiles/tal_1/12/1/2.pbf', 'tiles-dyn/tal_1/12/1/2.pbf', 'rasters/r1/tilejson.json', 'anything']) {
    assert.deepEqual(keptIn(`/api/v1/${path}`), [], path)
  }
})

test('what the worker is for is still kept', () => {
  assert.deepEqual(keptIn('http://localhost:8000/tiles/tal_1/12/1/2.pbf'), ['talus-feature-tiles'], 'a developer\'s own set-up')
  assert.deepEqual(keptIn('/assets/plus/DashboardView-abc.js'), ['talus-plus-files'])
  assert.deepEqual(keptIn('https://basemap.nationalmap.gov/arcgis/tile/1/2/3'), ['talus-basemap'])
  assert.deepEqual(workerCaching(false).map((r) => r.options.cacheName), ['talus-feature-tiles', 'talus-basemap'])
})

test('a pattern leans on nothing outside itself: workbox copies it into the worker as text', () => {
  for (const rule of workerCaching(true)) {
    const alone = new Function(`return (${rule.urlPattern.toString()})`)() as typeof rule.urlPattern
    assert.equal(typeof alone({ url: new URL('/assets/plus/x.js', ORIGIN), request: { method: 'GET' } }), 'boolean')
  }
})

test('a cache this release no longer fills is removed, and never filled again', async () => {
  const removed: string[] = []
  await dropRetiredCaches({ delete: (name: string) => (removed.push(name), Promise.resolve(true)) })
  assert.deepEqual(removed, ['talus-api'])
  for (const rule of workerCaching(true)) assert.ok(!RETIRED_CACHES.includes(rule.options.cacheName))
})

test('a browser that cannot remove it, or has no cache at all, still starts', async () => {
  await dropRetiredCaches({ delete: () => Promise.reject(new Error('blocked')) })
  await dropRetiredCaches()
})

test('the app removes it as it starts, and the worker is built from these rules', () => {
  const here = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8')
  assert.match(here('../../main.tsx'), /^void dropRetiredCaches\(\)/m)
  assert.match(here('../../../vite.config.ts'), /runtimeCaching: workerCaching\(HAS_PAID\)/)
})

test('signing out removes what was kept while the portal was used, and nothing that Talus Field starts from', async () => {
  assert.deepEqual([...SIGN_OUT_CACHES].sort(), ['talus-api', 'talus-basemap', 'talus-feature-tiles', 'talus-plus-files'])
  const left = [`workbox-precache-v2-${ORIGIN}/`, `workbox-precache-v2-${ORIGIN}/field/`, 'field-runtime-config', 'a name it does not know']
  const held = new Set([...SIGN_OUT_CACHES, ...left])
  const store = { delete: async (name: string) => held.delete(name), keys: async () => [...held] }
  await dropSignOutCaches(store)
  assert.deepEqual([...held], left)
  await dropSignOutCaches({ delete: () => Promise.reject(new Error('blocked')) }) // never in the way of signing out
  await dropSignOutCaches()
})

test('the Sign out button removes those caches and asks for no others', () => {
  const navBar = readFileSync(new URL('../../features/shell/NavBar.tsx', import.meta.url), 'utf8')
  assert.match(navBar, /await dropSignOutCaches\(\)\n\s+void auth\.signoutRedirect\(\)/)
  assert.doesNotMatch(navBar, /caches\.(keys|delete|open)/)
})
