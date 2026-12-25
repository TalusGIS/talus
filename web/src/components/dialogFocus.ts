// Where the keyboard is while a dialog is open. Kept apart from the dialog's drawing so that the rules
// can be read, and tested, without a browser: every function takes the elements it works on.

/** What can take the keyboard inside a dialog, in the order Tab visits it. */
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), ' +
  'textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'

/** The part of an element this module needs; an HTMLElement is one. */
export interface Focusable {
  focus: () => void
}

export interface Root extends Focusable {
  // Written as methods so that an HTMLElement, whose own take a Node and a typed selector, is one.
  contains(other: unknown): boolean
  querySelectorAll(selector: string): Iterable<unknown>
}

const shown = (el: unknown): boolean => {
  const e = el as { hidden?: boolean; getClientRects?: () => { length: number } }
  if (e.hidden) return false
  // Nothing laid out (display: none, or inside something that is) cannot take the keyboard.
  return e.getClientRects ? e.getClientRects().length > 0 : true
}

export function focusables(root: Root): Focusable[] {
  return [...root.querySelectorAll(FOCUSABLE)].filter(shown) as Focusable[]
}

/**
 * Where the keyboard goes when a dialog opens. If something inside already has it (a field that asked
 * for it), it stays there. Otherwise the first control of the body, so that a person can start
 * typing; a dialog with no control in its body takes the first control it has, and one with none at
 * all takes the keyboard itself, so that Tab and Escape still belong to it.
 *
 * `first` names a control to prefer: a dialog that asks before something is lost puts the keyboard on
 * the button that loses nothing.
 */
export function enter(root: Root, active: unknown, body: Root | null, first: Focusable | null): void {
  if (active && root.contains(active)) return
  if (first) return first.focus()
  const inBody = body ? focusables(body) : []
  const target = inBody[0] ?? focusables(root)[0] ?? root
  target.focus()
}

/**
 * Tab at the last control goes to the first, and Shift+Tab at the first goes to the last, so the
 * keyboard cannot walk out of an open dialog into the page behind it. Gives the element to move to,
 * or null when the browser's own Tab is already right.
 */
export function wrapTab(root: Root, active: unknown, backwards: boolean): Focusable | null {
  const all = focusables(root)
  if (all.length === 0) return root
  const first = all[0]
  const last = all[all.length - 1]
  if (!active || !root.contains(active)) return backwards ? last : first
  if (!backwards && active === last) return first
  if (backwards && (active === first || active === root)) return last
  return null
}

/** Give the keyboard back to what had it before the dialog opened, if that is still on the page. Says whether it was. */
export function leave(before: unknown): boolean {
  const el = before as (Focusable & { isConnected?: boolean }) | null
  if (!el || typeof el.focus !== 'function' || el.isConnected === false) return false
  el.focus()
  return true
}

// ---- a question whose answer removes the row it was asked from ---------------------------------------

/** A place on the page, as far as the rule below asks; an Element is one. */
interface Placed extends Root {
  isConnected?: boolean
  parentElement?: Placed | null
  nextElementSibling?: Placed | null
  previousElementSibling?: Placed | null
  closest?(selector: string): unknown
}

/**
 * For a question asked from a row of a list or a table: Delete, on the row of the thing to delete. When
 * the answer removes the row, what opened the question has left the page, `leave` has nothing to give
 * the keyboard back to, and it is left on the page itself: a person working by keyboard starts again
 * from the top, and a screen reader says nothing of where they are.
 *
 * Call this when the question is asked, while the row is still there. What it gives back is called once
 * the question has closed and the page is drawn again. It puts the keyboard on the first control of the
 * row that followed the one removed; if that was the last, of the one before it; if the list is now
 * empty, of the nearest part of the page around it that is still there and has a control.
 *
 * It moves nothing when the question was not asked from a row, when the row is still on the page (the
 * answer was no, or the delete was refused), or when something already has the keyboard.
 */
export function rowHeir(doc: { activeElement: unknown; body?: unknown }): () => void {
  const asker = doc.activeElement as Placed | null
  const row = (asker?.closest?.('li, tr') ?? null) as Placed | null
  if (!row) return () => {}
  const beside = [row.nextElementSibling, row.previousElementSibling]
  const around: Placed[] = []
  for (let up = row.parentElement; up; up = up.parentElement) around.push(up)
  const there = (el: Placed | null | undefined): el is Placed => el != null && el.isConnected !== false
  return () => {
    if (there(row)) return
    const has = doc.activeElement
    if (has && has !== doc.body) return
    for (const el of [...beside, ...around]) {
      const to = there(el) ? focusables(el)[0] : undefined
      if (to) return to.focus()
    }
  }
}

// ---- one open dialog's hold on the keyboard ----------------------------------------------------------

/** The part of the document this module needs; `document` is one. */
export interface Doc {
  activeElement: unknown
  addEventListener: (type: 'keydown', listener: (e: KeyEvent) => void) => void
  removeEventListener: (type: 'keydown', listener: (e: KeyEvent) => void) => void
}

export interface KeyEvent {
  key: string
  shiftKey: boolean
  defaultPrevented: boolean
  preventDefault: () => void
  stopPropagation: () => void
}

type Parts = () => { dialog: Root | null; body: Root | null; first: Focusable | null }

/** One open dialog: how to find its elements, and what it will give the keyboard back to. */
interface Held {
  parts: Parts
  opener: Opener
}

/**
 * What a dialog gives the keyboard back to when it closes. `had` is what had the keyboard as the dialog
 * was first drawn. `under` is the dialog that was open at that moment, if the keyboard was in it or on
 * nothing: when `had` has left the page by the time this dialog closes, the keyboard goes back into
 * that dialog if it is still open, and otherwise to what that dialog would have given it back to.
 */
export interface Opener {
  had: unknown
  under: Held | null
}

/** The dialogs that are open, the one on top last. A dialog opened over another takes the keys. */
const open: Held[] = []

/** True while any dialog built on the shared shell is open: a screen with its own Escape key asks. */
export const dialogIsOpen = (): boolean => open.length > 0

/**
 * Note, while a dialog is first drawn, what it will give the keyboard back to. A dialog is often opened
 * by a button of another dialog that closes in the same step (a form that gives way to its result):
 * that button is gone when the second dialog closes, so the first dialog is noted too.
 */
export function openerOf(doc: { activeElement: unknown; body?: unknown }): Opener {
  const active = doc.activeElement ?? null
  const had = active === doc.body ? null : active
  const top = open[open.length - 1] ?? null
  const under = had === null ? top : ([...open].reverse().find((d) => d.parts().dialog?.contains(had)) ?? null)
  return { had, under }
}

function giveBack(doc: { activeElement: unknown }, opener: Opener): void {
  if (leave(opener.had)) return
  const under = opener.under
  if (!under) return
  if (!open.includes(under)) return giveBack(doc, under.opener)
  // Still open under this one: the keyboard belongs inside it, not on the page behind it.
  const { dialog, body } = under.parts()
  if (dialog) enter(dialog, doc.activeElement, body, null)
}

/**
 * For a dialog whose content changes while it is open (a wizard moving to its next step): if the control
 * that had the keyboard was taken away or turned off by the change, the keyboard is on nothing. (The page
 * still names a button that was just turned off; it lets go of it a moment later.) Put it on the first
 * control of the content as it is now, or on the dialog itself if the content has none. Not on a button
 * outside the content: a key still held down from the press that changed the step would press it.
 */
export function regain(doc: { activeElement: unknown }): void {
  const top = open[open.length - 1]
  const { dialog, body } = top?.parts() ?? { dialog: null, body: null }
  if (!dialog) return
  const active = doc.activeElement
  if (active && dialog.contains(active) && (active as { disabled?: boolean }).disabled !== true) return
  const inBody = body ? focusables(body) : []
  ;(inBody[0] ?? dialog).focus()
}

/**
 * Called when a dialog opens; what it gives back is called when the dialog closes.
 *
 * While open, and while no other dialog is over it: Escape asks the dialog to close (unless a control
 * inside already used that Escape, a list that closes on it for one), and Tab stays inside. Escape is
 * not passed on to the page behind, which may have an Escape of its own.
 *
 * `opener` is what had the keyboard before the dialog was drawn (`openerOf`). The caller notes it while
 * drawing, because a field that asks for the keyboard as it appears has already taken it by the time
 * this runs.
 */
export function hold(doc: Doc, parts: Parts, onEscape: () => void, opener: Opener = openerOf(doc)): () => void {
  const me: Held = { parts, opener }
  open.push(me)
  const now = parts()
  const element = now.dialog as (Root & { isConnected?: boolean }) | null
  if (now.dialog) enter(now.dialog, doc.activeElement, now.body, now.first)

  const onKey = (e: KeyEvent): void => {
    if (open[open.length - 1] !== me) return
    if (e.key === 'Escape') {
      if (e.defaultPrevented) return
      e.stopPropagation()
      onEscape()
    } else if (e.key === 'Tab') {
      const { dialog } = parts()
      const to = dialog ? wrapTab(dialog, doc.activeElement, e.shiftKey) : null
      if (to) {
        e.preventDefault()
        to.focus()
      }
    }
  }
  doc.addEventListener('keydown', onKey)
  return () => {
    doc.removeEventListener('keydown', onKey)
    open.splice(open.indexOf(me), 1)
    // Only a dialog that has left the page gives the keyboard back. In development React takes every
    // effect down and puts it up again once, with the dialog still on the page: moving the keyboard
    // out and in again there would make each field think the person had left it.
    if (!element?.isConnected) giveBack(doc, opener)
  }
}
