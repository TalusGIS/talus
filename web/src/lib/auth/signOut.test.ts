import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { User, WebStorageStateStore, type UserManagerSettings } from 'oidc-client-ts'

import { PortalUserManager } from './renewAgain.ts'

const at = 'https://id.example.org/realms/talus'

/** A browser with one person signed in, and the addresses it is sent to. */
async function signedIn(idToken: string | undefined, overrides: Partial<UserManagerSettings> = {}) {
  const held = new Map<string, string>()
  const store = {
    get length() { return held.size }, clear: () => held.clear(), getItem: (k: string) => held.get(k) ?? null,
    key: (i: number) => [...held.keys()][i] ?? null, removeItem: (k: string) => void held.delete(k), setItem: (k: string, v: string) => void held.set(k, v),
  } as Storage
  const went: string[] = []
  const win = { location: { href: 'https://gis.example.org/catalog', assign: (u: string) => void went.push(u) }, stop: () => {}, addEventListener: () => {} }
  Object.assign(globalThis, { window: Object.assign(win, { self: win }) })
  const manager = new PortalUserManager({
    authority: at, client_id: 'talus-portal', redirect_uri: 'https://gis.example.org/', post_logout_redirect_uri: 'https://gis.example.org/',
    automaticSilentRenew: false, requestTimeoutInSeconds: 1,
    metadata: { issuer: at, authorization_endpoint: `${at}/auth`, token_endpoint: `${at}/token`, end_session_endpoint: `${at}/logout` },
    stateStore: new WebStorageStateStore({ store }), userStore: new WebStorageStateStore({ store }), ...overrides,
  })
  await manager.storeUser(new User({
    id_token: idToken, access_token: 'a1', refresh_token: 'r1', token_type: 'Bearer',
    profile: { sub: 'u1', iss: at, aud: 'talus-portal', exp: 0, iat: 0 }, expires_at: Math.floor(Date.now() / 1000) + 300,
  }))
  return { manager, went, stored: () => [...held.keys()].some((k) => k.includes('user:')) }
}
const soon = () => new Promise((r) => setTimeout(r, 20))

test('signing out says who signs out, and takes the sign-in out of the browser', async () => {
  for (const proof of ['HEAD.BODY.SIGN', undefined]) {
    const b = await signedIn(proof)
    void b.manager.signoutRedirect()
    await soon()
    assert.equal(b.stored(), false)
    assert.equal(new URL(b.went[0]).searchParams.get('id_token_hint'), proof ?? null)
    await b.manager.events.unload()
  }
})

test('the sign-in is out of the browser also when the sign-in service cannot be reached', async () => {
  const real = globalThis.fetch
  globalThis.fetch = async () => { throw new TypeError('Failed to fetch') }
  try {
    const b = await signedIn('HEAD.BODY.SIGN', { metadata: undefined })
    await assert.rejects(b.manager.signoutRedirect())
    assert.equal(b.stored(), false)
    await b.manager.events.unload()
  } finally {
    globalThis.fetch = real
  }
})

test('the portal does not remove the person first, which would leave the request without its proof', () => {
  const source = readFileSync(new URL('../../features/shell/NavBar.tsx', import.meta.url), 'utf8')
  assert.match(source, /void auth\.signoutRedirect\(\)/)
  assert.doesNotMatch(source, /auth\.removeUser\(/)
})
