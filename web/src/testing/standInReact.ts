// A stand-in for React in a test that has no browser: state and refs are kept in order of use, as React
// keeps them, an effect runs after the drawing in which what it depends on changed, and drawing a
// component gives back its tree of elements to look through. One component at a time; nothing is ever
// taken off the screen, so no effect is cleaned up. Everything else is React's own.
import type { ReactElement, ReactNode } from 'react'

// @ts-expect-error -- React's types are one object, which TypeScript will not pass on name by name
export * from 'react'
export { default } from 'react'

let slots: unknown[] = []
let at = 0
let effects: (() => void)[] = []

export function useState<T>(initial: T | (() => T)): [T, (next: T | ((now: T) => T)) => void] {
  const i = at++
  if (!(i in slots)) slots[i] = typeof initial === 'function' ? (initial as () => T)() : initial
  return [slots[i] as T, (next) => { slots[i] = typeof next === 'function' ? (next as (now: T) => T)(slots[i] as T) : next }]
}

export function useRef<T>(initial: T): { current: T } {
  const i = at++
  if (!(i in slots)) slots[i] = { current: initial }
  return slots[i] as { current: T }
}

export function useEffect(effect: () => void, deps?: unknown[]): void {
  const i = at++
  const before = slots[i] as unknown[] | undefined
  if (before && deps && deps.every((d, n) => Object.is(d, before[n]))) return
  slots[i] = deps ?? []
  effects.push(effect)
}

let ids = 0
/** A name of its own for each part each time it is started, the same from drawing to drawing. */
export const useId = (): string => useState(() => `:id${++ids}:`)[0]

/** Worked out afresh at each drawing, which a test cannot tell from a kept one. */
export const useMemo = <T>(work: () => T): T => work()
export const useCallback = <T>(f: T): T => f

export type Drawn = ReactElement<Record<string, unknown> & { children?: ReactNode }>

/** Start a component afresh. Each call of what comes back draws it as its state is at that moment. */
export function mount<P>(component: (props: P) => unknown, props: P): () => Drawn {
  slots = []
  effects = []
  return () => {
    at = 0
    const drawn = component(props) as Drawn
    effects.splice(0).forEach((run) => run())
    return drawn
  }
}

const isElement = (n: unknown): n is Drawn => typeof n === 'object' && n !== null && 'props' in n

/** Every element of the tree that `wanted` picks, in the order drawn. */
export function findAll(node: unknown, wanted: (n: Drawn) => boolean, out: Drawn[] = []): Drawn[] {
  if (Array.isArray(node)) for (const n of node) findAll(n, wanted, out)
  else if (isElement(node)) {
    if (wanted(node)) out.push(node)
    findAll(node.props.children, wanted, out)
  }
  return out
}

/** The text of a part of the tree, as a person reads it. */
export function textOf(node: unknown): string {
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (isElement(node)) return textOf(node.props.children)
  return typeof node === 'string' || typeof node === 'number' ? String(node) : ''
}
