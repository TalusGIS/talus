/// <reference types="node" />
// What the portal shows before any of its pages: who gets the shell, who a sign-in page, and when that changes.
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { afterEach, mock, test } from 'node:test'

import { setDrive } from './testing/portalModules.ts'

setDrive(true)
const inTheirPlace: Record<string, string> = {
  'react-oidc-context': 'export const useAuth = () => globalThis.signedIn',
  'react-router': 'export const useLocation = () => ({ pathname: "/open-data" })',
  '@/features/map/EmbedMapView': 'export default function Embed() {}',
  '@/features/shell/PortalShell': 'export default function Portal() {}',
  '@/features/shell/SignInScreen': 'export default function SignIn() {}',
}
registerHooks({
  resolve: (specifier, context, next) =>
    specifier in inTheirPlace
      ? { url: `data:text/javascript,${encodeURIComponent(inTheirPlace[specifier])}`, format: 'module', shortCircuit: true }
      : next(specifier, context),
})
const visitor = { isLoading: false, isAuthenticated: false, user: null, error: undefined, settings: {}, signinRedirect: async () => {} }
const win = { addEventListener: () => {}, removeEventListener: () => {} }
Object.assign(globalThis, { window: Object.assign(win, { self: win, top: win }), signedIn: visitor })
Object.defineProperty(globalThis.navigator, 'onLine', { value: true })
const { mount } = await import('./testing/standInReact.ts')
const { default: App } = await import('./App.tsx')

// --- a visitor without an account, while the server starts --------------------------------------------------
// The portal's own files can be there before the API answers; a public page opened at that moment must not stay
// a sign-in page that needs a reload.

/** Opens the portal; `answers` are what /public/config says, one after the other, the last one for good. */
async function open(...answers: (number | boolean)[]) {
  mock.timers.enable({ apis: ['setTimeout'] })
  let asked = 0
  globalThis.fetch = (async () => {
    const a = answers[Math.min(asked++, answers.length - 1)]
    return typeof a === 'number' ? new Response('', { status: a }) : new Response(JSON.stringify({ publicAnonAccessEnabled: a, home: {} }))
  }) as typeof fetch
  const draw = mount(App, {})
  const settle = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); await new Promise((r) => setImmediate(r)) }
  const shown = () => { const d = draw(); return `${(d.type as { name: string }).name} ${String(d.props.state ?? d.key)}` }
  shown()
  await settle()
  return {
    shown,
    asked: () => asked,
    after: async (seconds: number) => { for (; seconds > 0; seconds--) { mock.timers.tick(1000); await settle() } },
  }
}
afterEach(() => mock.timers.reset())

test('a public page opened while the API restarts becomes the page by itself', async () => {
  const p = await open(502, 502, true)
  assert.equal(p.shown(), 'SignIn signin', 'until it is known, as for a server with no public face')
  await p.after(5)
  assert.equal(p.shown(), 'SignIn signin')
  await p.after(10)
  assert.match(p.shown(), /^Portal/)
  const asked = p.asked()
  await p.after(300)
  assert.equal(p.asked(), asked, 'answered: not asked again')
})

test('a server with no public face shows its sign-in page at once, and is asked once', async () => {
  const p = await open(false)
  assert.equal(p.shown(), 'SignIn signin')
  await p.after(300)
  assert.equal(p.asked(), 1)
})

test('a server that stays away is asked less and less often, down to once a minute', async () => {
  const p = await open(502)
  await p.after(35)
  assert.equal(p.asked(), 4)
  await p.after(600)
  assert.equal(p.asked(), 14)
})

// --- a signed-in person, and when their pages leave the screen ----------------------------------------------
// A page keeps what it has read while the sign-in service is away (lib/lastAnswer.ts). That is only right because
// everything goes when the sign-in has ended or is somebody else's.

test('pages stay while a renewal is not answered, and go when the session is over, on signing out, or for another person', async () => {
  const p = await open(true) // a visitor gets the shell here too, which must not be the same one
  const as = (auth: object): string => {
    Object.assign(globalThis, { signedIn: { ...visitor, ...auth } })
    p.shown()
    return p.shown()
  }
  const ana = { isAuthenticated: true, user: { profile: { sub: 'ana' } } }
  const renewal = (message: string) => Object.assign(new Error(message), { source: 'renewSilent' })
  const pages = as(ana)
  assert.match(pages, /^Portal/)
  assert.equal(as({ ...ana, error: renewal('Failed to fetch') }), pages, 'the same pages, not new ones')
  assert.equal(as(ana), pages)
  assert.equal(as({ ...ana, error: renewal('invalid_grant: Session not active') }), 'SignIn expired')

  as(ana)
  assert.equal(as({ ...ana, isLoading: true }), 'SignIn loading', 'the library says it is busy from the click on Sign out')

  const bo = as({ isAuthenticated: true, user: { profile: { sub: 'bo' } } })
  assert.match(bo, /^Portal/)
  assert.notEqual(bo, pages, 'the shell starts afresh')
  as({})
})
