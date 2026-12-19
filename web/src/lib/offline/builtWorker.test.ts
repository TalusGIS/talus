/// <reference types="node" />
// The portal's service worker as the build writes it, run here. Talus Field, where a deployment has it, is
// a second app on the same address, with a worker and kept files of its own, and a browser keeps both apps'
// files in one store. So the portal's worker may take away only its own: after somebody has opened the
// portal, Field must still start with no signal in that browser.
//
// The real vite.config.ts builds a page of one line. The worker that comes out is installed and activated
// over a store that already holds the files of both apps, as a browser does after an upgrade.
import assert from 'node:assert/strict'
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import vm from 'node:vm'
import { build, type InlineConfig } from 'vite'

const HOST = 'https://gis.example.org'
const PORTAL = `workbox-precache-v2-${HOST}/`
const FIELD = `workbox-precache-v2-${HOST}/field/`

/** The scripts the portal's own configuration builds at the top of its folder: the worker and its library. */
async function builtScripts(): Promise<Map<string, string>> {
  const { default: config } = (await import(new URL('../../../vite.config.ts', import.meta.url).href)) as { default: InlineConfig }
  const root = mkdtempSync(join(tmpdir(), 'talus-worker-'))
  const outDir = join(root, 'dist')
  try {
    writeFileSync(join(root, 'index.html'), '<!doctype html><html><head></head><body><script type="module" src="/main.js"></script></body></html>')
    writeFileSync(join(root, 'main.js'), 'document.title = "a portal"')
    await build({ ...config, configFile: false, root, logLevel: 'silent', build: { ...config.build, outDir } })
    return new Map(readdirSync(outDir).filter((f) => f.endsWith('.js')).map((f) => [`${HOST}/${f}`, readFileSync(join(outDir, f), 'utf8')]))
  } finally {
    rmSync(root, { recursive: true, force: true })
  }
}

/** A browser's store of kept files: each set by its name, each file by its address. */
function storeOf(sets: Record<string, string[]>) {
  const held = new Map(Object.entries(sets).map(([name, files]) => [name, new Map(files.map((f) => [f, new Response('')]))]))
  const address = (r: string | { url: string }): string => new URL(typeof r === 'string' ? r : r.url, HOST).href
  const open = async (name: string) => {
    if (!held.has(name)) held.set(name, new Map())
    const set = held.get(name)!
    return {
      keys: async () => [...set.keys()].map((url) => new Request(url)),
      match: async (r: string | Request) => set.get(address(r)),
      put: async (r: string | Request, answer: Response) => void set.set(address(r), answer),
      delete: async (r: string | Request) => set.delete(address(r)),
    }
  }
  const caches = { open, keys: async () => [...held.keys()], has: async (n: string) => held.has(n), delete: async (n: string) => held.delete(n), match: async () => undefined }
  return { caches, kept: () => Object.fromEntries([...held].map(([name, set]) => [name, [...set.keys()].sort()])) }
}

/** Installs and activates a built worker, as a browser does when it finds a new one. */
async function start(scripts: Map<string, string>, caches: object): Promise<void> {
  const heard: Record<string, ((event: object) => void)[]> = {}
  const scope = vm.createContext({
    caches, URL, Request, Response, Headers, console, setTimeout, FetchEvent: class {},
    location: new URL('/sw.js', HOST), registration: { scope: `${HOST}/` },
    addEventListener: (kind: string, listener: (event: object) => void) => void (heard[kind] ??= []).push(listener),
    skipWaiting: async () => {}, clients: { claim: async () => {} },
    fetch: async () => new Response('file'),
    importScripts: (url: string) => void vm.runInContext(scripts.get(url)!, scope),
  })
  scope.self = scope
  vm.runInContext(scripts.get(`${HOST}/sw.js`)!, scope)
  await new Promise((done) => setTimeout(done, 20)) // the worker's parts are put together in promises
  for (const kind of ['install', 'activate']) {
    const until: unknown[] = []
    const event = { type: kind, waitUntil: (p: unknown) => void until.push(p) }
    assert.ok(heard[kind]?.length, `the worker does something at ${kind}`)
    for (const listener of heard[kind]) listener(event)
    await Promise.all(until)
  }
}

test('a new portal worker leaves Talus Field’s files alone, and takes away the portal’s own old ones', async () => {
  const scripts = await builtScripts()
  const fieldFiles = [`${HOST}/field/assets/index-a1.js`, `${HOST}/field/index.html?__WB_REVISION__=1`]
  const store = storeOf({
    [PORTAL]: [`${HOST}/assets/index-of-the-last-release.js`, `${HOST}/index.html?__WB_REVISION__=of-the-last-release`],
    [FIELD]: fieldFiles,
    'field-runtime-config': [`${HOST}/config.json`],
  })
  await start(scripts, store.caches)

  const kept = store.kept()
  assert.deepEqual(kept[FIELD], fieldFiles)
  assert.deepEqual(kept['field-runtime-config'], [`${HOST}/config.json`])
  // One name from release to release: a browser never collects a set of portal files for each. If a new
  // Workbox ever names the set differently, this fails: add the old name to RETIRED_CACHES then.
  assert.deepEqual(Object.keys(kept).sort(), ['field-runtime-config', PORTAL, FIELD])
  assert.ok(kept[PORTAL].some((f) => f.startsWith(`${HOST}/index.html?`)))
  assert.deepEqual(kept[PORTAL].filter((f) => f.includes('of-the-last-release')), [])
})
