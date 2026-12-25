/// <reference types="node" />
// The keyboard in an open dialog: where it goes in, that Tab cannot leave, and where it goes back.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { dialogIsOpen, enter, focusables, hold, leave, openerOf, regain, rowHeir, wrapTab, type KeyEvent } from './dialogFocus.ts'

/** A made-up element: it records that it took the keyboard. */
function el(name: string, over: Record<string, unknown> = {}) {
  const took: string[] = []
  return { name, took, focus: () => took.push(name), ...over }
}
type El = ReturnType<typeof el>

/** A made-up dialog (or body) holding these controls. */
function box(name: string, inside: El[]) {
  return el(name, { contains: (o: unknown) => inside.includes(o as El), querySelectorAll: () => inside })
}
const tookIt = (...els: El[]): string[] => els.flatMap((e) => e.took)

test('a control that is not laid out cannot take the keyboard', () => {
  const seen = el('seen')
  const hidden = el('hidden', { hidden: true })
  const collapsed = el('collapsed', { getClientRects: () => ({ length: 0 }) })
  assert.deepEqual(focusables(box('d', [hidden, seen, collapsed]) as never), [seen])
})

test('opening: the keyboard goes to the first control of the body, not to the close button', () => {
  const close = el('close')
  const name = el('name')
  const save = el('save')
  const body = box('body', [name])
  const dialog = box('dialog', [close, name, save])
  enter(dialog as never, null, body as never, null)
  assert.deepEqual(tookIt(close, name, save), ['name'])
})

test('opening: a field that already asked for the keyboard keeps it', () => {
  const name = el('name')
  const second = el('second')
  const dialog = box('dialog', [name, second])
  enter(dialog as never, second, dialog as never, null)
  assert.deepEqual(tookIt(name, second), [])
})

test('opening: a dialog that asks before something is lost puts the keyboard on the button it names', () => {
  const discard = el('discard')
  const keep = el('keep')
  const dialog = box('dialog', [keep, discard])
  enter(dialog as never, null, box('body', []) as never, keep)
  assert.deepEqual(tookIt(keep, discard), ['keep'])
})

test('opening: with nothing in the body the first control is taken, and with none the dialog itself', () => {
  const close = el('close')
  const withClose = box('dialog', [close])
  enter(withClose as never, null, box('body', []) as never, null)
  assert.deepEqual(close.took, ['close'])

  const bare = box('bare', [])
  enter(bare as never, null, null, null)
  assert.deepEqual(bare.took, ['bare'])
})

test('Tab at the last control goes to the first; Shift+Tab at the first goes to the last', () => {
  const a = el('a')
  const b = el('b')
  const c = el('c')
  const dialog = box('dialog', [a, b, c])
  assert.equal(wrapTab(dialog as never, c, false), a)
  assert.equal(wrapTab(dialog as never, a, true), c)
  assert.equal(wrapTab(dialog as never, b, false), null, 'in the middle the browser moves it')
  assert.equal(wrapTab(dialog as never, b, true), null)
})

test('Tab from outside the dialog, or from the dialog itself, comes back in', () => {
  const a = el('a')
  const c = el('c')
  const outside = el('outside')
  const dialog = box('dialog', [a, c])
  assert.equal(wrapTab(dialog as never, outside, false), a)
  assert.equal(wrapTab(dialog as never, outside, true), c)
  assert.equal(wrapTab(dialog as never, null, false), a)
  assert.equal(wrapTab(dialog as never, dialog, true), c)
})

test('a dialog with no control keeps the keyboard on itself', () => {
  const dialog = box('dialog', [])
  assert.equal(wrapTab(dialog as never, null, false), dialog)
})

test('closing: the keyboard goes back to what had it, unless that has left the page', () => {
  const opener = el('opener')
  leave(opener)
  assert.deepEqual(opener.took, ['opener'])

  const gone = el('gone', { isConnected: false })
  leave(gone)
  assert.deepEqual(gone.took, [])
  leave(null) // nothing had it: nothing to do, and no fault
})

// ---- a question whose answer removes the row it was asked from ---------------------------------------

/** A made-up list of rows, each with a button that opens it and one that deletes it, in a panel that
 *  has a search field above the list. Taking a row off the page is done by hand, as a delete would. */
function listOf(count: number) {
  type Part = El & { isConnected: boolean; parentElement: unknown; nextElementSibling: unknown; previousElementSibling: unknown }
  const part = (name: string, controls: () => El[], parentElement: unknown = null): Part =>
    el(name, { isConnected: true, parentElement, nextElementSibling: null, previousElementSibling: null, contains: () => false, querySelectorAll: controls }) as Part
  const search = el('search')
  const rows: { row: Part; open: El; del: El }[] = []
  const here = (): El[] => rows.filter((r) => r.row.isConnected).flatMap((r) => [r.open, r.del])
  const panel = part('panel', () => [search, ...here()])
  const ul = part('ul', here, panel)
  for (let i = 0; i < count; i++) {
    const open = el(`open${i}`)
    const within: { row: Part | null } = { row: null }
    const del = el(`delete${i}`, { closest: (s: string) => (s === 'li, tr' ? within.row : null) })
    const row = part(`row${i}`, () => [open, del], ul)
    within.row = row
    rows.push({ row, open, del })
  }
  rows.forEach((r, i) => {
    r.row.nextElementSibling = rows[i + 1]?.row ?? null
    r.row.previousElementSibling = rows[i - 1]?.row ?? null
  })
  const all = [search, ...rows.flatMap((r) => [r.open, r.del])]
  return { rows, ul, search, took: () => tookIt(...all) }
}

test('after a row is deleted the keyboard goes to the row that followed it', () => {
  const list = listOf(3)
  const doc = { activeElement: list.rows[1].del as unknown, body: {} }
  const afterwards = rowHeir(doc)
  list.rows[1].row.isConnected = false
  doc.activeElement = doc.body // what a browser says once the control that had the keyboard is gone
  afterwards()
  assert.deepEqual(list.took(), ['open2'])
})

test('after the last row is deleted it goes to the row before it', () => {
  const list = listOf(3)
  const doc = { activeElement: list.rows[2].del as unknown, body: {} }
  const afterwards = rowHeir(doc)
  list.rows[2].row.isConnected = false
  doc.activeElement = null
  afterwards()
  assert.deepEqual(list.took(), ['open1'])
})

test('after the only row is deleted it goes to the first control around the list that is still there', () => {
  const list = listOf(1)
  const doc = { activeElement: list.rows[0].del as unknown, body: {} }
  const afterwards = rowHeir(doc)
  list.rows[0].row.isConnected = false
  list.ul.isConnected = false // an empty list is drawn as a sentence, not as a list
  doc.activeElement = doc.body
  afterwards()
  assert.deepEqual(list.took(), ['search'])
})

test('a row that is still there keeps things as they are: the answer was no, or the delete was refused', () => {
  const list = listOf(3)
  const doc = { activeElement: list.rows[1].del as unknown, body: {} }
  const afterwards = rowHeir(doc)
  doc.activeElement = doc.body
  afterwards()
  assert.deepEqual(list.took(), [])
})

test('a question that was not asked from a row moves nothing', () => {
  const button = el('button', { closest: () => null })
  rowHeir({ activeElement: button })()
  rowHeir({ activeElement: null })()
  rowHeir({ activeElement: el('no closest at all') })()
  assert.deepEqual(button.took, [])
})

test('if something has taken the keyboard since, it keeps it', () => {
  const list = listOf(3)
  const doc = { activeElement: list.rows[1].del as unknown, body: {} }
  const afterwards = rowHeir(doc)
  list.rows[1].row.isConnected = false
  doc.activeElement = el('a heading the page moved to')
  afterwards()
  assert.deepEqual(list.took(), [])
})

// ---- one open dialog's hold on the keyboard ----------------------------------------------------------

/** A made-up document: what has the keyboard, and the keys pressed on it. */
function page(active: unknown = null) {
  const listeners: ((e: KeyEvent) => void)[] = []
  const doc = {
    activeElement: active,
    addEventListener: (_t: 'keydown', l: (e: KeyEvent) => void) => void listeners.push(l),
    removeEventListener: (_t: 'keydown', l: (e: KeyEvent) => void) => void listeners.splice(listeners.indexOf(l), 1),
  }
  const press = (key: string, over: Partial<KeyEvent> = {}) => {
    const e = { key, shiftKey: false, defaultPrevented: false, stopped: false, preventDefault() { this.defaultPrevented = true }, stopPropagation() { this.stopped = true }, ...over }
    for (const l of [...listeners]) l(e)
    return e
  }
  return { doc, press, listening: () => listeners.length }
}

test('a dialog takes the keyboard when it opens and gives it back when it closes', () => {
  const opener = el('opener')
  const name = el('name')
  const dialog = box('dialog', [name])
  const p = page(opener)
  const close = hold(p.doc, () => ({ dialog: dialog as never, body: dialog as never, first: null }), () => {})
  assert.deepEqual(name.took, ['name'], 'in')
  assert.equal(dialogIsOpen(), true)
  close()
  assert.deepEqual(opener.took, ['opener'], 'and back')
  assert.equal(dialogIsOpen(), false)
  assert.equal(p.listening(), 0, 'no key is listened for after it closes')
})

test('Escape asks the dialog to close and is not passed on to the page behind', () => {
  const dialog = box('dialog', [el('a')])
  const p = page()
  let asked = 0
  const close = hold(p.doc, () => ({ dialog: dialog as never, body: null, first: null }), () => asked++)
  const e = p.press('Escape')
  assert.equal(asked, 1)
  assert.equal(e.stopped, true)
  close()
  p.press('Escape')
  assert.equal(asked, 1, 'a closed dialog hears nothing')
})

test('an Escape that a control inside already used does not also close the dialog', () => {
  const dialog = box('dialog', [el('a')])
  const p = page()
  let asked = 0
  const close = hold(p.doc, () => ({ dialog: dialog as never, body: null, first: null }), () => asked++)
  p.press('Escape', { defaultPrevented: true })
  assert.equal(asked, 0)
  close()
})

test('with one dialog open over another, only the one on top hears Escape', () => {
  const p = page()
  const heard: string[] = []
  const under = hold(p.doc, () => ({ dialog: box('under', [el('u')]) as never, body: null, first: null }), () => heard.push('under'))
  const over = hold(p.doc, () => ({ dialog: box('over', [el('o')]) as never, body: null, first: null }), () => heard.push('over'))
  p.press('Escape')
  assert.deepEqual(heard, ['over'])
  over()
  p.press('Escape')
  assert.deepEqual(heard, ['over', 'under'])
  under()
})

test('Tab at the end of the dialog is turned back to its start', () => {
  const a = el('a')
  const z = el('z')
  const dialog = box('dialog', [a, z])
  const p = page()
  const close = hold(p.doc, () => ({ dialog: dialog as never, body: null, first: a }), () => {})
  a.took.length = 0
  p.doc.activeElement = z
  const e = p.press('Tab')
  assert.deepEqual(a.took, ['a'])
  assert.equal(e.defaultPrevented, true, 'the browser does not also move it')
  p.doc.activeElement = a
  const back = p.press('Tab', { shiftKey: true })
  assert.deepEqual(z.took, ['z'])
  assert.equal(back.defaultPrevented, true)
  close()
})

test('a field that took the keyboard as the dialog appeared does not hide who opened it', () => {
  const opener = el('opener')
  const name = el('name') // it asked for the keyboard itself, and has it before the dialog takes hold
  const dialog = box('dialog', [name])
  const p = page(name)
  const close = hold(p.doc, () => ({ dialog: dialog as never, body: dialog as never, first: null }), () => {}, { had: opener, under: null })
  assert.deepEqual(name.took, [], 'it keeps what it took')
  close()
  assert.deepEqual(opener.took, ['opener'], 'and the opener gets the keyboard back')
})

test('taken down while the dialog is still on the page, it moves the keyboard nowhere', () => {
  const opener = el('opener')
  const name = el('name')
  const dialog = Object.assign(box('dialog', [name]), { isConnected: true })
  const p = page(opener)
  const close = hold(p.doc, () => ({ dialog: dialog as never, body: dialog as never, first: null }), () => {})
  close()
  assert.deepEqual(opener.took, [], 'the dialog has not closed')
  assert.equal(dialogIsOpen(), false)
})

// ---- a dialog opened from another dialog --------------------------------------------------------------

/** A made-up control that is on the page until a test takes it off. */
const onThePage = (name: string) => el(name, { isConnected: true }) as El & { isConnected: boolean }

test('opened by a button of a dialog that closes in the same step, it gives the keyboard to what opened that one', () => {
  // "Create token" on the page opens a form; the form's own button makes the token and the form gives way to
  // "Token created". When that closes, the form's button is long gone: the page's button is where a person was.
  const onPage = onThePage('on the page')
  const submit = onThePage('submit')
  const form = box('form', [submit])
  const p = page(onPage)
  const closeForm = hold(p.doc, () => ({ dialog: form as never, body: form as never, first: null }), () => {})
  p.doc.activeElement = submit
  const noted = openerOf(p.doc) // while the second dialog is first drawn, the form is still open
  closeForm()
  submit.isConnected = false
  const done = el('done')
  const shown = box('shown once', [done])
  const closeShown = hold(p.doc, () => ({ dialog: shown as never, body: shown as never, first: null }), () => {}, noted)
  onPage.took.length = 0
  submit.took.length = 0
  closeShown()
  assert.deepEqual(submit.took, [], 'not to a button that has left the page')
  assert.deepEqual(onPage.took, ['on the page'])
})

test('and through a third dialog opened the same way', () => {
  const onPage = onThePage('on the page')
  const p = page(onPage)
  const a = onThePage('a')
  const closeA = hold(p.doc, () => ({ dialog: box('A', [a]) as never, body: null, first: null }), () => {})
  p.doc.activeElement = a
  const forB = openerOf(p.doc)
  closeA()
  a.isConnected = false
  const b = onThePage('b')
  const closeB = hold(p.doc, () => ({ dialog: box('B', [b]) as never, body: null, first: null }), () => {}, forB)
  p.doc.activeElement = b
  const forC = openerOf(p.doc)
  closeB()
  b.isConnected = false
  const closeC = hold(p.doc, () => ({ dialog: box('C', [el('c')]) as never, body: null, first: null }), () => {}, forC)
  onPage.took.length = 0
  closeC()
  assert.deepEqual(onPage.took, ['on the page'])
})

test('a question over a dialog that stays gives the keyboard back into that dialog, never to the page behind it', () => {
  const onPage = onThePage('on the page')
  const remove = onThePage('remove')
  const name = onThePage('name')
  const form = box('form', [name, remove])
  const p = page(onPage)
  const closeForm = hold(p.doc, () => ({ dialog: form as never, body: form as never, first: null }), () => {})
  // The usual case: the button that asked is still there.
  p.doc.activeElement = remove
  const closeQuestion = hold(p.doc, () => ({ dialog: box('question', [el('cancel')]) as never, body: null, first: null }), () => {}, openerOf(p.doc))
  closeQuestion()
  assert.deepEqual(remove.took, ['remove'])
  // The button that asked is gone when the question closes (the answer removed its row), and the form is not.
  p.doc.activeElement = remove
  const again = hold(p.doc, () => ({ dialog: box('question', [el('cancel')]) as never, body: null, first: null }), () => {}, openerOf(p.doc))
  remove.isConnected = false
  Object.assign(form, { querySelectorAll: () => [name] })
  onPage.took.length = 0
  name.took.length = 0
  p.doc.activeElement = null
  again()
  assert.deepEqual(onPage.took, [], 'the page behind an open dialog does not get the keyboard')
  assert.deepEqual(name.took, ['name'], 'the dialog that is still open does')
  closeForm()
})

test('a browser that does not put the keyboard on a pressed button: the question still gives it back to the dialog under it', () => {
  const onPage = onThePage('on the page')
  const name = onThePage('name')
  const form = box('form', [name])
  const body = {}
  const p = page(onPage)
  const doc = Object.assign(p.doc, { body })
  const closeForm = hold(doc, () => ({ dialog: form as never, body: form as never, first: null }), () => {})
  doc.activeElement = body // nothing has it
  const closeQuestion = hold(doc, () => ({ dialog: box('question', [el('cancel')]) as never, body: null, first: null }), () => {}, openerOf(doc))
  onPage.took.length = 0
  name.took.length = 0
  doc.activeElement = body
  closeQuestion()
  assert.deepEqual(onPage.took, [])
  assert.deepEqual(name.took, ['name'])
  closeForm()
  assert.equal(dialogIsOpen(), false)
})

// ---- a dialog whose content changes under the keyboard -------------------------------------------------

test('when the control that had the keyboard is taken away, the keyboard goes to the first control of the content', () => {
  const close = el('close')
  const field = el('field')
  const content = box('body', [field])
  const dialog = box('dialog', [close, field])
  const p = page()
  const done = hold(p.doc, () => ({ dialog: dialog as never, body: content as never, first: null }), () => {})
  field.took.length = 0
  p.doc.activeElement = field
  regain(p.doc)
  assert.deepEqual(tookIt(close, field, dialog as never), [], 'something in the dialog has it: nothing moves')
  p.doc.activeElement = null // the button that was pressed is no longer drawn
  regain(p.doc)
  assert.deepEqual(tookIt(close, field, dialog as never), ['field'])
  done()
})

test('with no control in the content it goes to the dialog itself, not to a button a held key would press', () => {
  const close = el('close')
  const dialog = box('dialog', [close])
  const p = page()
  const done = hold(p.doc, () => ({ dialog: dialog as never, body: box('body', []) as never, first: null }), () => {})
  close.took.length = 0
  p.doc.activeElement = null
  regain(p.doc)
  assert.deepEqual(close.took, [])
  assert.deepEqual(dialog.took, ['dialog'])
  done()
  regain(p.doc) // no dialog open: nothing to do, and no fault
})

// The button that was pressed may stay in its place and be turned off by the new step (Import's Next, until a
// file is chosen). The page still names it for a moment, and then the keyboard is on nothing.
test('a button the change turned off does not keep the keyboard: it goes into the content', () => {
  const next: El & { disabled?: boolean } = el('next', { disabled: true })
  const field = el('field')
  const dialog = box('dialog', [next, field])
  const p = page()
  const done = hold(p.doc, () => ({ dialog: dialog as never, body: box('body', [field]) as never, first: null }), () => {})
  field.took.length = 0
  p.doc.activeElement = next
  regain(p.doc)
  assert.deepEqual(tookIt(next, field, dialog as never), ['field'])
  field.took.length = 0
  next.disabled = false
  regain(p.doc)
  assert.deepEqual(tookIt(next, field), [], 'left on, it keeps it')
  done()
})
