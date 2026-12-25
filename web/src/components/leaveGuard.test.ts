/// <reference types="node" />
// The guard on an editor's unsaved work: a move to another page is held, and asked about, only while a save would
// write something; the editor's own move after a save goes through; and the browser's warning on closing the tab
// is there only while there is something to lose. Drawn with no browser and no server.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { afterEach, test } from 'node:test'

import { findAll, leaveFor, mount, parts, textOf, wentTo, type Drawn } from '../testing/screen.ts'

const { default: useLeaveGuard } = await import('./useLeaveGuard.tsx')
const { default: LeaveDialog } = await import('./LeaveDialog.tsx')
const { default: Dialog } = await import('./Dialog.tsx')

// An editor reduced to what the guard needs: whether a save would write anything, and the guard's two things.
let changed = false
let letGo: () => void = () => {}
function Editor(): Drawn {
  const guard = useLeaveGuard(changed, 'dashboard')
  letGo = guard.letGo
  return { type: 'div', props: { children: guard.leaveDialog } } as Drawn
}
const question = (d: Drawn): Drawn | undefined => parts(d, 'LeaveDialog')[0]

// The browser's own warning: what is listening for the tab being closed.
const listening = new Set<(e: unknown) => void>()
Object.assign(globalThis, {
  window: {
    addEventListener: (name: string, f: (e: unknown) => void) => name === 'beforeunload' && listening.add(f),
    removeEventListener: (name: string, f: (e: unknown) => void) => name === 'beforeunload' && listening.delete(f),
  },
})
afterEach(() => {
  changed = false
  listening.clear()
})

test('an editor with nothing to save lets go at once, and asks nothing', () => {
  const draw = mount(Editor, {} as never)
  draw()
  assert.equal(leaveFor('/catalog?tab=dashboards'), true)
  assert.equal(question(draw()), undefined)
  assert.deepEqual(wentTo, ['/catalog?tab=dashboards'])
})

test('with something to save, a move is held and the question names what would be left', () => {
  const draw = mount(Editor, {} as never)
  changed = true
  draw()
  assert.equal(leaveFor('/catalog'), false, 'held')
  const q = question(draw())
  assert.ok(q)
  assert.equal(q.props.what, 'dashboard')
  assert.deepEqual(wentTo, [], 'nowhere yet')
})

test('Stay drops the move and the question; Leave goes where the person was heading', () => {
  const draw = mount(Editor, {} as never)
  changed = true
  draw()
  leaveFor('/groups')
  ;(question(draw())?.props.onStay as () => void)()
  assert.equal(question(draw()), undefined)
  assert.deepEqual(wentTo, [])
  leaveFor('/groups')
  ;(question(draw())?.props.onLeave as () => void)()
  assert.equal(question(draw()), undefined)
  assert.deepEqual(wentTo, ['/groups'])
})

test('the editor’s own move after a save goes through, and only that one', () => {
  const draw = mount(Editor, {} as never)
  changed = true
  draw()
  letGo()
  assert.equal(leaveFor('/dashboard/abc/edit'), true, 'not asked about work just saved')
  draw()
  assert.equal(leaveFor('/catalog'), false, 'the next move is asked about again, if there is still something to save')
})

test('a change of the address within the same page is not leaving it', () => {
  const draw = mount(Editor, {} as never)
  changed = true
  draw()
  assert.equal(leaveFor('/?tab=two'), true)
  assert.equal(question(draw()), undefined)
})

test('closing the tab is warned about only while there is something to lose', () => {
  const draw = mount(Editor, {} as never)
  draw()
  assert.equal(listening.size, 0, 'nothing to lose, nothing listening')
  changed = true
  draw()
  assert.equal(listening.size, 1)
  let stopped = 0
  for (const warn of listening) warn({ preventDefault: () => void stopped++ })
  assert.equal(stopped, 1, 'the browser is asked to warn')
  changed = false
  draw()
  assert.equal(listening.size, 0, 'saved: the warning is taken away')
})

test('the question: Stay is the safe answer, Leave the one that loses the work', () => {
  const said: string[] = []
  const d = mount(LeaveDialog, { what: 'report', onStay: () => void said.push('stay'), onLeave: () => void said.push('leave') } as never)()
  const dialog = (d.type as unknown) === Dialog ? d : findAll(d, (n) => (n.type as unknown) === Dialog)[0]
  assert.equal(dialog.props.title, 'Leave this report?')
  assert.equal(dialog.props.role, 'alertdialog', 'the keyboard starts on Stay')
  assert.equal(dialog.props.cancelLabel, 'Stay')
  assert.match(textOf(d), /Your changes are not saved\. They will be lost if you leave\./)
  ;(dialog.props.onClose as () => void)()
  const [leave] = findAll(d, (n) => n.type === 'button')
  assert.equal(textOf(leave).trim(), 'Leave')
  assert.match(String(leave.props.className), /btn--danger/)
  ;(leave.props.onClick as () => void)()
  assert.deepEqual(said, ['stay', 'leave'])
})

test('a map drawn inside a story or a dashboard registers no guard of its own', () => {
  // The router asks one guard, the one registered last. A map inside an editor is drawn after the editor,
  // so a guard of the map's would be the one asked, and the editor's unsaved work would go unasked about.
  const source = readFileSync(new URL('../features/map/AssetMap.tsx', import.meta.url), 'utf8')
  const map = source.slice(source.indexOf('export default function AssetMap('), source.indexOf('function MapLeaveGuard('))
  assert.ok(map.length > 1000, 'the map, up to its guard')
  assert.doesNotMatch(map, /\buseBlocker\(/, 'the map itself holds no move')
  assert.match(map, /\{!embed && <MapLeaveGuard /, 'its guard is drawn only where the map is the page')
})
