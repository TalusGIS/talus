/// <reference types="node" />
// Draws a signed-in screen in a test run by `node --test`, with no browser, no server and no sign-in. This one
// module stands in for what a screen gets from outside: React (as standInReact.ts does, and here an effect is
// also cleaned up, a kept value stays kept, and an element's ref is filled), the sign-in, the address bar, and
// `fetch`, so nothing is ever asked of a real address. Import this first, then the screen with
// `await import(...)`. Nothing here is part of the portal.
import { existsSync, readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

import { setDrive } from './portalModules.ts'
import * as base from './standInReact.ts'
import type { Drawn } from './standInReact.ts'

export * from './standInReact.ts'

// ---- which modules a screen is given ----------------------------------------------------------------------

const standIns = new Map<string, string>([
  ['react', import.meta.url],
  ['react-oidc-context', import.meta.url],
  ['react-router', import.meta.url],
  ['@paid', new URL('../paid-stub.tsx', import.meta.url).href],
])
const folders: string[] = []

/** Give every module that asks for `specifier` this source instead. */
export function standIn(specifier: string, source: string): void {
  standIns.set(specifier, `data:text/javascript,${encodeURIComponent(source)}`)
}

/** Load the modules of another source folder as the portal's own are loaded. */
export function alsoFrom(folder: URL): void {
  folders.push(folder.href)
}

setDrive(true)
registerHooks({
  resolve(specifier, context, next) {
    if (specifier.endsWith('.css')) return { url: 'data:text/javascript,', shortCircuit: true }
    const url = context.parentURL?.includes('/testing/') ? undefined : standIns.get(specifier)
    if (url) return { url, shortCircuit: true }
    if (specifier.startsWith('.') && folders.some((f) => context.parentURL?.startsWith(f))) {
      for (const end of ['', '.ts', '.tsx']) {
        const file = new URL(specifier + end, context.parentURL)
        if (/\.tsx?$/.test(file.href) && existsSync(file)) return { url: file.href, shortCircuit: true }
      }
    }
    return next(specifier, context)
  },
  load(url, context, next) {
    if (!folders.some((f) => url.startsWith(f)) || !/\.tsx?$/.test(url) || /\.test\.ts$/.test(url)) return next(url, context)
    const { outputText } = ts.transpileModule(readFileSync(fileURLToPath(url), 'utf8'), {
      fileName: fileURLToPath(url),
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX },
    })
    return { format: 'module', shortCircuit: true, source: `import.meta.env ??= {};${outputText}` }
  },
})

// ---- React ------------------------------------------------------------------------------------------------

const same = (a: unknown[] | undefined, b: unknown[] | undefined): boolean =>
  !!a && !!b && a.length === b.length && a.every((x, i) => Object.is(x, b[i]))

export function useEffect(effect: () => void | (() => void), deps?: unknown[]): void {
  const last = base.useRef<void | (() => void)>(undefined)
  base.useEffect(() => {
    if (last.current) last.current()
    last.current = effect()
  }, deps)
}
export const useLayoutEffect = useEffect
/** What a part hands to whoever holds its ref, there once the part is drawn. */
export function useImperativeHandle<T>(ref: { current: T | null } | null, make: () => T, deps?: unknown[]): void {
  base.useEffect(() => { if (ref) ref.current = make() }, deps)
}

function kept<T>(work: () => T, deps?: unknown[]): T {
  const last = base.useRef<{ deps?: unknown[]; value: T } | null>(null)
  if (!last.current || !same(last.current.deps, deps)) last.current = { deps, value: work() }
  return last.current.value
}
export const useMemo = kept
export const useCallback = <T>(f: T, deps?: unknown[]): T => kept(() => f, deps)
export const useSyncExternalStore = <T>(_subscribe: unknown, now: () => T): T => now()

let keyboardOn: object | null = null
/** Is the keyboard on this part, which has a ref of its own? */
export const hasKeyboard = (part: Drawn | undefined): boolean => {
  const el = (part?.props.ref as { current: unknown } | undefined)?.current
  return el != null && el === keyboardOn
}

const elementAt = (place: string): object => {
  const el = { place, focus: () => { keyboardOn = el } }
  return el
}

/** The keyboard goes somewhere else on the page. */
export const leaveKeyboard = (): void => {
  keyboardOn = null
}

/** Start a screen afresh. Each call of what comes back draws it once, as its state is at that moment. */
export function mount<P>(component: (props: P) => unknown, props: P): () => Drawn {
  keyboardOn = null
  startOnAPage()
  let there = new Map<string, object>() // the elements on the page that a ref holds, by their place in it
  let filled: { current: unknown }[] = []
  return base.mount((p: P) => {
    const drawn = component(p)
    const now = new Map<string, object>()
    const refs: { current: unknown }[] = []
    const walk = (n: unknown, place: string): void => {
      if (Array.isArray(n)) return n.forEach((x, i) => walk(x, `${place}/${i}`))
      if (typeof n !== 'object' || n === null || !('props' in n)) return
      const { props: given, type } = n as Drawn
      const ref = given.ref as { current: unknown } | undefined
      if (ref && typeof ref === 'object' && typeof type === 'string') {
        const el = there.get(place) ?? elementAt(place)
        now.set(place, el)
        ref.current = el
        refs.push(ref)
      }
      walk(given.children, `${place}/${String(type)}`)
    }
    walk(drawn, '')
    for (const ref of filled) if (!refs.includes(ref)) ref.current = null
    there = now
    filled = refs
    return drawn
  }, props)
}

/** Draw until what was asked has been answered and drawn. Gives the last drawing. */
export async function settle(draw: () => Drawn, rounds = 6): Promise<Drawn> {
  let drawn = draw()
  for (let i = 0; i < rounds; i++) {
    await new Promise((r) => setTimeout(r, 1))
    drawn = draw()
  }
  return drawn
}

/** The parts of this kind: an element by its tag, a component by its name. */
export const parts = (drawn: unknown, kind: string): Drawn[] =>
  base.findAll(drawn, (n) => (typeof n.type === 'string' ? n.type : (n.type as { name?: string }).name) === kind)

/** Do what a person does to a part: call its handler, if it is there and not turned off. */
export function act(part: Drawn | undefined, handler: string, event: unknown = {}): void {
  if (!part) throw new Error(`nothing to ${handler}`)
  if (part.props.disabled) return
  ;(part.props[handler] as (e: unknown) => void)(event)
}

// ---- the sign-in ------------------------------------------------------------------------------------------

const encoded = (o: unknown): string => Buffer.from(JSON.stringify(o)).toString('base64url')
let signIn = { sub: 'ana', n: 1, roles: ['talus-admin', 'talus-publisher', 'talus-data-editor'] }

export function useAuth() {
  const { sub, n, roles } = signIn
  const access_token = `a.${encoded({ sub, n, realm_access: { roles } })}.s`
  return { isAuthenticated: true, isLoading: false, user: { access_token, profile: { sub, name: sub } } }
}
/** What a renewal of the sign-in does: a new token for the same person, whose roles may have changed. */
export function renew(roles = signIn.roles): void {
  signIn = { ...signIn, n: signIn.n + 1, roles }
}

// ---- the address bar --------------------------------------------------------------------------------------

let params: Record<string, string> = {}
export const useParams = (): Record<string, string> => params
export const goTo = (next: Record<string, string>): void => {
  params = next
}
export const Link = ({ children }: { children?: unknown }): unknown => children
export const NavLink = Link

// ---- leaving the page -------------------------------------------------------------------------------------
// A screen may hold a move to another page while it asks whether unsaved work may be lost. Here a move is
// `leaveFor(path)`, whoever makes it: a person following a link, or the screen itself after a save.

interface Place {
  pathname: string
}
type Holds = (move: { currentLocation: Place; nextLocation: Place }) => boolean

let holds: Holds | null = null
let waiting: string | null = null
let here = '/'
/** The pages gone to since the screen was started, in order. */
export const wentTo: string[] = []
const blocker = {
  state: 'unblocked' as 'unblocked' | 'blocked',
  /** "Leave": the held move goes ahead. */
  proceed(): void {
    if (waiting === null) return
    here = waiting.split('?')[0]
    wentTo.push(waiting)
    waiting = null
    blocker.state = 'unblocked'
  },
  /** "Stay": the held move is dropped. */
  reset(): void {
    waiting = null
    blocker.state = 'unblocked'
  },
}
function startOnAPage(): void {
  holds = null
  waiting = null
  here = '/'
  wentTo.length = 0
  blocker.state = 'unblocked'
}

export function useBlocker(should: Holds): typeof blocker {
  holds = should
  return blocker
}
/** Head for another page. True if the screen let go; false if it held the move, to ask. */
export function leaveFor(path: string): boolean {
  const next = path.split('?')[0]
  if (holds?.({ currentLocation: { pathname: here }, nextLocation: { pathname: next } })) {
    waiting = path
    blocker.state = 'blocked'
    return false
  }
  here = next
  wentTo.push(path)
  return true
}
export const useNavigate = () => (to: string): void => void leaveFor(String(to))

// ---- the server -------------------------------------------------------------------------------------------

export interface Asked {
  method: string
  path: string
  body: Record<string, unknown>
}
export const asked: Asked[] = []
let answer: (r: Asked) => unknown = () => 503

/** What the server answers from now on: an object, a number for a refusal with that status, 'lost' for no
 *  answer at all, or a promise of one of these. */
export function server(next: (r: Asked) => unknown): void {
  answer = next
}

globalThis.fetch = (async (address: string | URL, init: RequestInit = {}) => {
  const path = decodeURIComponent(String(address).replace(/^https?:\/\/[^/]+/, '').replace(/^.*\/api\/v1/, ''))
  const body = typeof init.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : {}
  const r: Asked = { method: init.method ?? 'GET', path, body }
  asked.push(r)
  const a = await answer(r)
  if (init.signal?.aborted) throw new DOMException('aborted', 'AbortError')
  if (a === 'lost') throw new TypeError('Failed to fetch')
  const status = typeof a === 'number' ? a : 200
  return new Response(JSON.stringify(typeof a === 'number' ? { detail: `status ${a}` } : a), { status })
}) as typeof fetch

/** An answer the test gives when it wants to. */
export function held<T = unknown>(): { answer: Promise<T>; give: (value: T) => void } {
  let give!: (value: T) => void
  const promise = new Promise<T>((r) => (give = r))
  return { answer: promise, give }
}
