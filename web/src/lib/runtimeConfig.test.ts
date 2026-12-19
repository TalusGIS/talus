import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'

import { loadPortalConfig, loadRuntimeConfig } from './runtimeConfig.ts'

const realFetch = globalThis.fetch
const realNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')!

/** A browser that is online or not, and a server that gives these answers to /config.json, one after another. */
function browser(online: boolean, answers: (() => Response | Promise<Response>)[], kept?: object) {
  let asked = 0
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { onLine: online } })
  globalThis.fetch = async () => answers[Math.min(asked++, answers.length - 1)]()
  Object.defineProperty(globalThis, 'caches', { configurable: true, value: { match: async () => kept && Response.json(kept) } })
  return { asked: () => asked }
}
afterEach(() => {
  globalThis.fetch = realFetch
  Object.defineProperty(globalThis, 'navigator', realNavigator)
  delete (globalThis as { caches?: unknown }).caches
})

const INSTALLED = { apiBase: '/api/v1', oidcAuthority: 'https://auth.example.org/realms/talus' }
const good = () => Response.json(INSTALLED)
const dropped = () => Promise.reject(new TypeError('Failed to fetch'))
const fault = () => new Response('', { status: 502 })

test('the portal asks again when config.json does not come, and says that it is waiting', async () => {
  const b = browser(true, [dropped, fault, good])
  const waits: number[] = []
  let said = 0
  assert.deepEqual(await loadPortalConfig(() => said++, async (ms) => void waits.push(ms)), INSTALLED)
  assert.equal(b.asked(), 3)
  assert.equal(said, 2)
  assert.deepEqual(waits, [1000, 2000])
})

test('a server without a config.json is answered once, and the fallbacks apply', async () => {
  for (const none of [() => new Response('', { status: 404 }), () => new Response('<!doctype html>', { status: 200 })]) {
    const b = browser(true, [none])
    assert.equal(await loadPortalConfig(() => assert.fail('it answered')), null)
    assert.equal(b.asked(), 1)
  }
})

test('offline, the portal starts as Talus Field does: from a kept copy, or with none, and without waiting', async () => {
  const b = browser(false, [dropped], INSTALLED)
  assert.deepEqual(await loadPortalConfig(() => assert.fail('it must not wait')), INSTALLED)
  assert.equal(b.asked(), 0)
  browser(false, [dropped])
  assert.equal(await loadPortalConfig(() => assert.fail('it must not wait')), null)
})

test('Talus Field’s start is one request, whatever comes of it', async () => {
  const b = browser(true, [fault, good])
  assert.equal(await loadRuntimeConfig(), null)
  assert.equal(b.asked(), 1)
})

test('the API’s address is a plain path on this server, or it is not used', async () => {
  for (const apiBase of ['/api/v1', '/talus/api/v1', '/']) {
    browser(true, [() => Response.json({ apiBase })])
    assert.deepEqual(await loadRuntimeConfig(), { apiBase })
  }
  for (const apiBase of ['//other.example/api/v1', '/\\other.example/api/v1', '/\t/other.example/api/v1', '/\n/other.example', '/\\', '/api\u0000', 'https://other.example/api/v1', '', 7]) {
    browser(true, [() => Response.json({ apiBase })])
    assert.deepEqual(await loadRuntimeConfig(), {}, JSON.stringify(apiBase))
  }
})
