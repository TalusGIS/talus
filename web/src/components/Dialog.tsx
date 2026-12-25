import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import CloseButton from './CloseButton'
import { hold, openerOf, type Opener } from './dialogFocus'

/** Where a dialog's buttons are drawn: the right-hand end of its footer, and the place beside Cancel.
 *  And where it says why its button did not do the work: a line of its own above the footer. */
const ActionsSlot = createContext<{ main: HTMLElement | null; lead: HTMLElement | null; alert: HTMLElement | null }>({
  main: null,
  lead: null,
  alert: null,
})

let titles = 0

/**
 * The buttons at the right of a dialog's footer: Back, if there is one, then the one filled button,
 * last. Written wherever in the dialog's content it is natural (inside the branch that decides which
 * buttons there are); drawn in the footer, which stays put while the content scrolls.
 *
 * Cancel is not written here: the dialog draws it, at the left, so that it is the same button doing
 * the same thing in every dialog.
 *
 * `lead` puts the buttons at the left instead, beside Cancel: for the one action that must stand away
 * from the filled button, such as deleting the row a form is editing.
 */
export function DialogActions({ lead = false, children }: { lead?: boolean; children: ReactNode }) {
  const slots = useContext(ActionsSlot)
  const slot = lead ? slots.lead : slots.main
  return slot ? createPortal(children, slot) : null
}

/**
 * Why the dialog's button did not do its work: what the server refused, or what the form itself will
 * not send. Written anywhere in the dialog's content; drawn straight above the footer, outside the
 * content that scrolls, because the button is in the footer and that is where the person is looking
 * however long the form is. Said aloud to a screen reader. Nothing is drawn while there is nothing to say.
 */
export function DialogError({ children }: { children: ReactNode }) {
  const { alert } = useContext(ActionsSlot)
  if (children == null || children === false || children === '') return null
  return alert
    ? createPortal(
        <p className="modal__error" role="alert">
          {children}
        </p>,
        alert,
      )
    : null
}

/** Tells `onAsking` while `asking` is so, and that it is over however it ends, the dialog's own going included. */
// eslint-disable-next-line react-refresh/only-export-components -- the dialog and Manage's frame ask the same question
export function useAsking(asking: boolean, onAsking?: (asking: boolean) => void): void {
  const tell = useRef(onAsking)
  tell.current = onAsking
  useEffect(() => {
    if (!asking) return
    tell.current?.(true)
    return () => tell.current?.(false)
  }, [asking])
}

/**
 * The one dialog. Every dialog in the portal is drawn through this, so that they all open in the same
 * place, close the same way and treat the keyboard the same.
 *
 * - Three widths: `sm` 440px (a question, a short form), `md` 640px (a form with sections), `lg` 880px
 *   (a table or a report). Anchored a fixed distance from the top of the window, so it does not move
 *   when its content grows or shrinks. The title and the buttons stay put; the content scrolls.
 * - A click beside the dialog does nothing: a slip of the pointer must not throw away a form.
 * - Escape, the close button and Cancel all ask the dialog to close. If `dirty` says something was
 *   typed, they first ask "Discard what you entered?". While `busy`, none of them does anything.
 * - `closable={false}` is for the rare dialog that shows something once (a new secret): it has no close
 *   button and Escape does nothing, so the only way out is the button that says the person is done.
 * - The keyboard goes into the dialog when it opens, stays in it, and goes back to the control that
 *   opened it (dialogFocus.ts).
 */
export default function Dialog({
  title,
  size = 'sm',
  onClose,
  dirty = false,
  busy = false,
  cancelLabel = 'Cancel',
  closable = true,
  onAsking,
  role = 'dialog',
  subhead,
  footer = true,
  className,
  children,
}: {
  title: ReactNode
  size?: 'sm' | 'md' | 'lg'
  /** The dialog should go away. Called at once when nothing would be lost, or after "Discard". */
  onClose: () => void
  /** Something was typed or chosen here that closing would lose. `'auto'`: the dialog works it out, from
   *  any field in its content having been changed; for a form with too many parts to compare one by one. */
  dirty?: boolean | 'auto'
  /** A request is running: the dialog stays until it settles. */
  busy?: boolean
  /** The quiet button at the left of the footer. `null` for a dialog with nothing to cancel ("Done"). */
  cancelLabel?: string | null
  /** `false`: no close button and no Escape. The content's own button is the only way out. */
  closable?: boolean
  /** Told true when "Discard what you entered?" comes on screen and false when it goes, for an owner
   *  that has a save still to send: sent behind the question, it would make the question untrue. */
  onAsking?: (asking: boolean) => void
  /** `alertdialog` for a question that guards an action: the keyboard starts on Cancel. */
  role?: 'dialog' | 'alertdialog'
  /** A fixed row under the title: a wizard's steps. */
  subhead?: ReactNode
  /** `false` for content that brings its own row of buttons and cannot hand it over. */
  footer?: boolean
  className?: string
  children?: ReactNode
}) {
  const [asking, setAsking] = useState(false)
  const [touched, setTouched] = useState(false)
  const wouldLose = dirty === 'auto' ? touched : dirty
  const [main, setMain] = useState<HTMLElement | null>(null)
  const [lead, setLead] = useState<HTMLElement | null>(null)
  const [alert, setAlert] = useState<HTMLElement | null>(null)
  const dialog = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const titleId = useRef('')
  if (!titleId.current) titleId.current = `dialog-title-${++titles}`

  function requestClose(): void {
    if (busy || !closable) return
    if (wouldLose) setAsking(true)
    else onClose()
  }

  // The question is about something typed and not saved. A save already on its way can answer while
  // the question is on screen (a dialog that may be closed while it waits on a slow service): then
  // nothing is unsaved, and the question would say what is no longer so. It goes; the dialog stays,
  // to show what became of the save, and nothing is closed for the person. Nor does the question
  // come back by itself if something is typed later.
  useEffect(() => {
    if (asking && !wouldLose) setAsking(false)
  }, [asking, wouldLose])
  useAsking(asking && wouldLose, onAsking)

  // Noted while drawing for the first time: a field inside that asks for the keyboard takes it as it
  // appears, before any effect runs, and after that the document no longer says who opened the dialog.
  // Which dialog was open then is noted with it: a dialog opened by a button of another dialog that closes
  // in the same step gives the keyboard back to what opened that one.
  const opener = useRef<Opener | undefined>(undefined)
  if (opener.current === undefined) opener.current = openerOf(document)

  // The key listener lives as long as the dialog; it always asks the dialog as it is now.
  const now = useRef({ requestClose, role })
  now.current = { requestClose, role }

  useEffect(
    () =>
      hold(
        document,
        () => ({
          dialog: dialog.current,
          body: body.current,
          first: now.current.role === 'alertdialog' ? cancel.current : null,
        }),
        () => now.current.requestClose(),
        opener.current,
      ),
    [],
  )

  return (
    <>
      {/* A press that starts in a dialog is the dialog's: it must not reach a handler of the page behind
          (one that closes a menu or starts a drag on any press outside it). Nothing here closes anything. */}
      <div className="modal__backdrop" role="presentation" onMouseDown={(e) => e.stopPropagation()}>
        <div
          ref={dialog}
          className={`modal modal--shell modal--${size}${className ? ` ${className}` : ''}`}
          role={role}
          aria-modal="true"
          aria-labelledby={titleId.current}
          tabIndex={-1}
        >
          <div className="modal__head">
            <h2 id={titleId.current} className="modal__title">
              {title}
            </h2>
            {closable && <CloseButton onClick={requestClose} disabled={busy} />}
          </div>
          {subhead != null && <div className="modal__subhead">{subhead}</div>}
          {/* A field's change passes through here on its way up. */}
          <div ref={body} className="modal__body" onChange={dirty === 'auto' ? () => setTouched(true) : undefined}>
            <ActionsSlot.Provider value={{ main, lead, alert }}>{children}</ActionsSlot.Provider>
          </div>
          {/* DialogError is drawn here: between the content, which scrolls, and the buttons. */}
          <div ref={setAlert} className="modal__alerts" />
          {footer && (
            <div className="modal__foot">
              {cancelLabel !== null && (
                <button ref={cancel} type="button" className="btn btn--ghost" onClick={requestClose} disabled={busy}>
                  {cancelLabel}
                </button>
              )}
              <div ref={setLead} className="modal__foot-lead" />
              <span className="modal__foot-space" />
              <div ref={setMain} className="modal__foot-actions" />
            </div>
          )}
        </div>
      </div>
      {asking && wouldLose && (
        <Dialog
          title="Discard what you entered?"
          role="alertdialog"
          cancelLabel="Keep editing"
          onClose={() => setAsking(false)}
        >
          <p className="modal__lede">What you typed or chose in this dialog has not been saved.</p>
          <DialogActions>
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => {
                setAsking(false)
                onClose()
              }}
            >
              Discard
            </button>
          </DialogActions>
        </Dialog>
      )}
    </>
  )
}
