import assert from 'node:assert/strict'
import { test } from 'node:test'

import { User, WebStorageStateStore } from 'oidc-client-ts'

import { renewalUnanswered, sessionEnded, sessionIsOver } from './degraded.ts'
import { PortalUserManager, renewAgainAfterFailure, WAITS_S } from './renewAgain.ts'

const AWAY = () => new TypeError('Failed to fetch')
const OVER = () => Object.assign(new Error('Token is not active'), { error: 'invalid_grant' })

/** A manager whose renewals do what `script` says, and a clock that moves when it is told to. */
function rig(script: (() => unknown)[]) {
  const on: Record<'error' | 'loaded' | 'unloaded', ((e: Error) => void)[]> = { error: [], loaded: [], unloaded: [] }
  const raised: string[] = []
  let asked = 0
  let back = () => {}
  let timer: { ms: number; run: () => void } | null = null
  const waits: number[] = []
  const manager = {
    async signinSilent() {
      const user = (script[asked++] ?? (() => ({})))()
      on.loaded.forEach((f) => f(undefined as never))
      return user
    },
    events: {
      addSilentRenewError: (f: (e: Error) => void) => on.error.push(f),
      addUserLoaded: (f: () => void) => on.loaded.push(f),
      addUserUnloaded: (f: () => void) => on.unloaded.push(f),
      async _raiseSilentRenewError(e: Error) {
        raised.push(e.message)
        on.error.forEach((f) => f(e))
      },
    },
  }
  renewAgainAfterFailure(manager, {
    after(ms, run) {
      const mine = { ms, run }
      timer = mine
      waits.push(ms / 1000)
      return () => {
        if (timer === mine) timer = null
      }
    },
    onReturn: (run) => (back = run),
    random: () => 0,
  })
  const settle = () => new Promise((r) => setTimeout(r, 0))
  return {
    waits, raised,
    asked: () => asked,
    waiting: () => timer !== null,
    async libraryFails(e: Error) { on.error.forEach((f) => f(e)); await settle() },
    async timePasses() { const t = timer; timer = null; t?.run(); await settle() },
    async networkReturns() { back(); await settle() },
    async signedOut() { on.unloaded.forEach((f) => f(undefined as never)); await settle() },
  }
}
const fail = (e: () => Error) => () => { throw e() }

test('one missed renewal is tried again until it gets through, and then no more', async () => {
  const r = rig([fail(AWAY), fail(AWAY), () => ({})])
  await r.libraryFails(AWAY())
  for (let i = 0; i < 6; i++) await r.timePasses()
  assert.equal(r.asked(), 3)
  assert.deepEqual(r.waits, [5, 10, 20])
  assert.equal(r.waiting(), false)
})

test('a service that stays away is asked once a minute, not more', async () => {
  const r = rig(Array(12).fill(fail(AWAY)))
  await r.libraryFails(AWAY())
  for (let i = 0; i < 9; i++) await r.timePasses()
  assert.deepEqual(r.waits.slice(0, 5), [...WAITS_S])
  assert.ok(r.waits.slice(5).every((w) => w === 60))
})

test('the network coming back is tried at once; with nothing to mend it asks nothing', async () => {
  const r = rig([() => ({})])
  await r.networkReturns()
  assert.equal(r.asked(), 0)
  await r.libraryFails(AWAY())
  await r.networkReturns()
  assert.equal(r.asked(), 1)
  assert.equal(r.waiting(), false)
})

test('a session that is over is not asked for again, and the page is told', async () => {
  const straight = rig([])
  await straight.libraryFails(OVER())
  assert.equal(straight.waiting(), false)
  const later = rig([fail(OVER)])
  await later.libraryFails(AWAY())
  await later.timePasses()
  assert.deepEqual(later.raised, ['Token is not active'])
  assert.equal(later.waiting(), false)
})

test('signing out ends the asking', async () => {
  const r = rig([])
  await r.libraryFails(AWAY())
  await r.signedOut()
  await r.networkReturns()
  assert.equal(r.waiting(), false)
  assert.equal(r.asked(), 0)
})

test('what counts as an answer, and what as none', () => {
  // the page's error is a copy that keeps the message and holds the original
  const page = (e: Error, source = 'renewSilent') => ({ name: e.name, message: e.message, innerError: e, source })
  const user = {}
  assert.equal(sessionIsOver(page(OVER())), true)
  assert.equal(sessionIsOver(page(Object.assign(new Error('Session not active'), { error: 'invalid_grant' }))), true)
  assert.equal(sessionIsOver(new Error('login_required')), true)
  assert.equal(sessionIsOver(page(AWAY())), false)
  assert.equal(renewalUnanswered({ user, error: page(AWAY()) }), true)
  assert.equal(renewalUnanswered({ user, error: page(new Error('Network timed out')) }), true)
  assert.equal(renewalUnanswered({ user, error: page(new Error('unknown_error')) }), true, 'a fault of the service itself')
  assert.equal(renewalUnanswered({ user, error: page(OVER()) }), false)
  // a sign-in that failed is shown, not waited for
  assert.equal(renewalUnanswered({ error: page(new Error('No matching state found in storage'), 'signinCallback') }), false)
  assert.equal(renewalUnanswered({ user }), false)
})

test('only a refused renewal ends the session; a refused sign-in is a sign-in that failed', () => {
  const error = (source: string, e: Error) => ({ error: { name: e.name, message: e.message, innerError: e, source } })
  assert.equal(sessionEnded(error('renewSilent', OVER())), true)
  assert.equal(sessionEnded(error('renewSilent', AWAY())), false)
  assert.equal(sessionEnded(error('signinCallback', OVER())), false)
  assert.equal(sessionEnded({}), false)
})

/** The real manager over a store in memory; `answers` is what the sign-in service does with a renewal. */
async function realManager(answers: () => Promise<Response>) {
  const held = new Map<string, string>()
  const store = {
    get length() { return held.size },
    clear: () => held.clear(),
    getItem: (k: string) => held.get(k) ?? null,
    key: (i: number) => [...held.keys()][i] ?? null,
    removeItem: (k: string) => void held.delete(k),
    setItem: (k: string, v: string) => void held.set(k, v),
  }
  const at = 'https://id.example.org/realms/talus'
  const manager = new PortalUserManager({
    authority: at, client_id: 'talus-portal', redirect_uri: 'https://gis.example.org/', automaticSilentRenew: false,
    metadata: { issuer: at, authorization_endpoint: `${at}/auth`, token_endpoint: `${at}/token` },
    stateStore: new WebStorageStateStore({ store }), userStore: new WebStorageStateStore({ store }),
  })
  const user = new User({
    access_token: 'a1', refresh_token: 'r1', token_type: 'Bearer', profile: { sub: 'u1', iss: at, aud: 'talus-portal', exp: 0, iat: 0 },
    expires_at: Math.floor(Date.now() / 1000) + 300,
  } as ConstructorParameters<typeof User>[0])
  await manager.storeUser(user)
  const real = globalThis.fetch
  globalThis.fetch = answers as typeof fetch
  // The library's timers run as long as the made-up sign-in lasts, and would keep the test waiting for them.
  const done = async () => {
    globalThis.fetch = real
    await manager.events.unload()
  }
  return { manager, held, done }
}
const renewed = () => Response.json({ access_token: 'a2', refresh_token: 'r2', token_type: 'Bearer', expires_in: 300 })

test('signed out in another tab: the session is over here too, and nobody is asked', async () => {
  let asked = 0
  const r = await realManager(async () => (asked++, renewed()))
  try {
    r.held.clear()
    await assert.rejects(r.manager.signinSilent(), (e) => sessionIsOver(e))
    assert.equal(asked, 0)
  } finally { await r.done() }
})

test('signing out while a renewal is out does not sign the person back in', async () => {
  let answer: (r: Response) => void = () => {}
  const r = await realManager(() => new Promise((resolve) => (answer = resolve)))
  try {
    const out = r.manager.signinSilent().catch(() => null)
    await new Promise((done) => setTimeout(done, 20))
    await r.manager.removeUser()
    answer(renewed())
    await out
    assert.equal([...r.held.keys()].some((k) => k.includes('user:')), false)
  } finally { await r.done() }
})

test('another tab signed out, or somebody else signed in there, while this one renews: theirs stands', async () => {
  for (const theirs of [null, 'somebody else']) {
    let answer: (r: Response) => void = () => {}
    const r = await realManager(() => new Promise((resolve) => (answer = resolve)))
    try {
      const out = r.manager.signinSilent().then(() => 'renewed', (e) => (sessionIsOver(e) ? 'over' : 'failed'))
      await new Promise((done) => setTimeout(done, 20))
      const key = [...r.held.keys()].find((k) => k.includes('user:'))!
      if (theirs === null) r.held.delete(key)
      else r.held.set(key, theirs)
      answer(renewed())
      assert.equal(await out, theirs === null ? 'over' : 'renewed')
      assert.equal(r.held.get(key) ?? null, theirs)
    } finally { await r.done() }
  }
})

test('an ordinary renewal is stored', async () => {
  const r = await realManager(async () => renewed())
  try {
    await r.manager.signinSilent()
    assert.match([...r.held.values()].join(), /"a2"/)
  } finally { await r.done() }
})
