/// <reference types="node" />
// The top bar is one row in a wide window and two or more in a narrow one, and how many depends on what the
// person has in it. The parts drawn under it (a panel fixed to the side, a page that fills what the bar leaves)
// were placed against a height written down for one row, so under a taller bar they lay over its lower rows or
// ran past the foot of the window. The bar now says how tall it is, and says so again whenever that changes.
//
// Here: what is told, when, and that it is taken back when the bar goes. That the parts under the bar then
// stand clear of it is a matter of what is drawn over what, which only a browser shows.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { followBarHeight } from './barHeight.ts'

function page() {
  const told = new Map<string, string>()
  const root = { style: { setProperty: (k: string, v: string) => void told.set(k, v), removeProperty: (k: string) => void told.delete(k) } }
  const bar = { height: 54.6, getBoundingClientRect() { return { height: this.height } } }
  return { told, root, bar }
}

test('the page is told the bar’s height at once, again each time the bar changes size, and not after the bar has gone', () => {
  const watched: unknown[] = []
  let changed: () => void = () => {}
  let stopped = 0
  class Watcher {
    constructor(then: () => void) { changed = then }
    observe(what: unknown): void { watched.push(what) }
    disconnect(): void { stopped++ }
  }
  Object.assign(globalThis, { ResizeObserver: Watcher })
  try {
    const { told, root, bar } = page()
    const stop = followBarHeight(bar as never, root as never)
    assert.equal(told.get('--navbar-height'), '54.6px')
    assert.deepEqual(watched, [bar])
    bar.height = 93 // the window was made narrow: the tabs took a row of their own
    changed()
    assert.equal(told.get('--navbar-height'), '93px')
    stop()
    assert.equal(stopped, 1)
    assert.equal(told.has('--navbar-height'), false, 'a page with no bar falls back to what its rules say')
  } finally {
    delete (globalThis as { ResizeObserver?: unknown }).ResizeObserver
  }
})

test('where the browser cannot watch a size, the height is still told once', () => {
  const { told, root, bar } = page()
  const stop = followBarHeight(bar as never, root as never)
  assert.equal(told.get('--navbar-height'), '54.6px')
  stop()
  assert.equal(told.size, 0)
})

test('the bar is what is measured, and the record drawer reads the height where the bar can be more than one row', () => {
  const nav = readFileSync(new URL('./NavBar.tsx', import.meta.url), 'utf8')
  assert.match(nav, /<header className="navbar" ref=\{bar\}>/)
  assert.match(nav, /followBarHeight\(bar\.current\)/)
  const css = readFileSync(new URL('../../styles/global.css', import.meta.url), 'utf8')
  assert.match(css, /body:has\(\.navbar__user-chip\) \.record-detail \{\s*top: var\(--navbar-height, 5\.75rem\);/)
})

// A browser measures a width in steps of about a sixtieth of a pixel. A range that starts nearer to 700px than
// one step starts at 700px itself, where the phone's range still holds; one that starts at 701px leaves the
// widths between to neither.
test('the two-row range and the phone’s range meet above 700px with no width in both and none in neither', () => {
  const css = readFileSync(new URL('../../styles/global.css', import.meta.url), 'utf8')
  const start = /@media \(min-width: ([\d.]+)px\) and \(max-width: 1110px\)/.exec(css)
  assert.ok(start, 'the two-row range')
  const from = Number(start[1])
  assert.ok(from - 700 > 1 / 60, `${from}px is told apart from 700px`)
  assert.ok(from - 700 < 2 / 64, `and leaves no step between`)
  assert.match(css, /@media \(max-width: 700px\) \{\s*\.navbar \{/)
})
