import { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Check } from 'lucide-react'

import Dialog, { DialogActions, useAsking } from '@/components/Dialog'

import { startsGroup, type ManageSection, type ManageSectionId } from './manageSections'

/** What a section tells the frame, and asks of it. */
interface Watch {
  /** Something was typed in this form of the open section. */
  touch: (form: string) => void
  /** This form's work is done or it was put away: nothing in it is left to lose. Always one form, by the name
   *  its `FormWatch` has: a slow save can answer when the person is already typing in another section. */
  settle: (form: string) => void
  /** Move to another section, asking first if something here is unsaved. Null outside Manage. */
  go: ((id: ManageSectionId) => void) | null
}
const Unsaved = createContext<Watch>({ touch: () => {}, settle: () => {}, go: null })

/**
 * For a section whose form saves with a button of its own. `settle` is called with the form's name when
 * what was typed has been saved, or the form put away.
 */
// eslint-disable-next-line react-refresh/only-export-components -- the frame and the hooks into it are one thing
export const useUnsaved = (): Watch => useContext(Unsaved)

/**
 * Around a form inside a section: anything typed or chosen in it counts as not yet saved, until the
 * section says it is settled. Not for controls that save as they are used (a switch), which have
 * nothing to lose. It is counted for this form: a section with several forms open (Fields has five)
 * names each, so that saving one does not hide what is typed in another. When the form is put away
 * it is counted no longer.
 */
export function FormWatch({ name, onTouch, children }: { name?: string; onTouch?: () => void; children: ReactNode }) {
  const { touch, settle } = useUnsaved()
  const own = useId()
  const form = name ?? own
  useEffect(() => () => settle(form), [form, settle])
  return (
    <div
      className="manage__form"
      onChange={() => {
        touch(form)
        onTouch?.()
      }}
    >
      {children}
    </div>
  )
}

/** Said beside a Save that kept the dialog open, so that it is seen to have worked. */
export function Saved({ children = 'Saved' }: { children?: ReactNode }) {
  return (
    <span className="manage__saved" role="status">
      <Check size={14} aria-hidden="true" />
      {children}
    </span>
  )
}

/**
 * The frame every Manage is drawn in: the item's name, one quiet line about it, its sections listed
 * down the left and the open section at the right. The list stays where it is while the section
 * scrolls, and the dialog keeps its height from one section to the next, so nothing moves under the
 * pointer.
 *
 * The frame knows nothing about what a section does. A section is given the item, reads and saves for
 * itself, and puts its Save in the footer with `DialogActions`; it never closes the frame.
 *
 * Closing the frame, or opening another section, while something typed is unsaved asks first. What is
 * unsaved is known two ways: `dirty`, where the owner can compare what is shown with what is stored;
 * and `FormWatch`, for a section's own form.
 *
 * In a narrow window the list gives way to a select above the section.
 */
export default function ManageFrame({
  title,
  about,
  sections,
  active,
  onChange,
  onClose,
  dirty = false,
  onDiscard,
  onAsking,
  busy = false,
  children,
}: {
  title: ReactNode
  /** One line under the title: what kind of item this is, whose it is, how it is shared. */
  about?: ReactNode
  sections: ManageSection[]
  active: ManageSectionId
  onChange: (id: ManageSectionId) => void
  onClose: () => void
  /** Something chosen or typed in the open section is not what is stored. */
  dirty?: boolean
  /** The person chose to lose it and stay in Manage: put back what is stored. */
  onDiscard?: () => void
  /** Told while either question is on screen: about closing, or about leaving the section (see `Dialog`). */
  onAsking?: (asking: boolean) => void
  busy?: boolean
  children?: ReactNode
}) {
  // The forms of the open section that hold something typed, by name.
  const [touched, setTouched] = useState<ReadonlySet<string>>(() => new Set())
  const [leavingFor, setLeavingFor] = useState<ManageSectionId | null>(null)
  const unsaved = dirty || touched.size > 0
  const touch = useCallback((form: string): void => setTouched((now) => (now.has(form) ? now : new Set(now).add(form))), [])
  const settle = useCallback((form: string): void => {
    setTouched((now) => {
      if (!now.has(form)) return now
      const left = new Set(now)
      left.delete(form)
      return left
    })
  }, [])
  const open = sections.find((s) => s.id === active)

  // Every section is drawn in the one part that scrolls, and that part stays on the page from one
  // section to the next: a section opened after a long scroll down another starts at its top.
  const panel = useRef<HTMLDivElement>(null)
  const shownSection = useRef(active)
  useLayoutEffect(() => {
    if (shownSection.current === active) return
    shownSection.current = active
    if (panel.current) panel.current.scrollTop = 0
  }, [active])

  function go(id: ManageSectionId): void {
    if (id === active) return
    if (unsaved) setLeavingFor(id)
    else onChange(id)
  }

  // A button inside a section that leads to another section goes through `go`, as the list does.
  // What the sections are handed stays the same object from draw to draw (a form's clean-up depends
  // on it), so it reaches `go` as it is now, which knows what is unsaved now.
  const goNow = useRef(go)
  goNow.current = go
  const watch = useMemo<Watch>(() => ({ touch, settle, go: (id) => goNow.current(id) }), [touch, settle])

  // As the dialog's own question does: if what is asked about is saved while the question is on
  // screen, the question goes, and the person stays on the section, which says it was saved.
  useEffect(() => {
    if (leavingFor !== null && !unsaved) setLeavingFor(null)
  }, [leavingFor, unsaved])
  useAsking(leavingFor !== null && unsaved, onAsking)

  function discardAndGo(): void {
    const id = leavingFor
    setLeavingFor(null)
    setTouched((now) => (now.size === 0 ? now : new Set())) // every form of the section being left
    onDiscard?.()
    if (id !== null) onChange(id)
  }

  return (
    <>
      <Dialog
        title={title}
        size="lg"
        className="manage"
        subhead={about}
        cancelLabel="Close"
        onClose={onClose}
        dirty={unsaved}
        busy={busy}
        onAsking={onAsking}
      >
        <nav className="manage__nav" aria-label="Sections">
          {sections.map((s, i) => (
            <button
              key={s.id}
              type="button"
              className={`manage__link${s.id === active ? ' is-open' : ''}${startsGroup(sections, i) ? ' manage__link--rule' : ''}`}
              aria-current={s.id === active ? 'true' : undefined}
              disabled={busy}
              onClick={() => go(s.id)}
            >
              {s.label}
            </button>
          ))}
        </nav>
        <label className="manage__pick">
          <span className="manage__pick-label">Section</span>
          <select value={active} disabled={busy} onChange={(e) => go(e.target.value as ManageSectionId)}>
            {sections.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        <div className="manage__panel" role="group" aria-label={open?.label} ref={panel}>
          <Unsaved.Provider value={watch}>
            {children}
          </Unsaved.Provider>
        </div>
      </Dialog>
      {leavingFor !== null && unsaved && (
        <Dialog
          title="Discard what you entered?"
          role="alertdialog"
          cancelLabel="Keep editing"
          onClose={() => setLeavingFor(null)}
        >
          <p className="modal__lede">What you typed or chose in {open?.label ?? 'this section'} has not been saved.</p>
          <DialogActions>
            <button type="button" className="btn btn--primary" onClick={discardAndGo}>
              Discard
            </button>
          </DialogActions>
        </Dialog>
      )}
    </>
  )
}
