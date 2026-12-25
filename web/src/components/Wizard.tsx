import { Check } from 'lucide-react'
import { useEffect, type MouseEvent, type ReactNode } from 'react'

import Dialog, { DialogActions } from './Dialog'
import { regain } from './dialogFocus'

/**
 * A wizard's steps, in a line with their names: what is done, where the person is, what is coming.
 * In a narrow window the line gives way to "Step 2 of 4 · File".
 *
 * `current` past the last step means the steps are behind the person: every one is ticked.
 */
export function StepTrail({ steps, current }: { steps: string[]; current: number }) {
  const over = current >= steps.length
  return (
    <div className="steps">
      <ol className="steps__trail">
        {steps.map((name, i) => (
          <li
            key={name}
            className={`steps__step${i < current ? ' is-done' : i === current ? ' is-current' : ''}`}
            aria-current={i === current ? 'step' : undefined}
          >
            <span className="steps__badge">{i < current ? <Check size={12} aria-label="Done:" /> : i + 1}</span>
            <span className="steps__name">{name}</span>
          </li>
        ))}
      </ol>
      <p className="steps__short" aria-hidden="true">
        {over ? `All ${steps.length} steps done` : `Step ${current + 1} of ${steps.length} · ${steps[current]}`}
      </p>
    </div>
  )
}

/**
 * The second click of a double-click does nothing. The last step's button is drawn where Next was, so
 * without this a double-click on Next would also press the button that does the work, before the last
 * step had been seen. A press from the keyboard is never a double-click and always counts.
 */
const once = (act: () => void) => (e: MouseEvent) => {
  if (e.detail > 1) return
  act()
}

/**
 * A dialog with steps. The shell owns the row of buttons, so every wizard has the same one: Cancel at
 * the left; at the right Back, then Next, and on the last step the button that does the work, named
 * for what it does ("Create layer", "Import") and filled like Next.
 *
 * The caller keeps the step number and draws the current step's content as `children`.
 *
 * Three things a wizard may ask for beyond that:
 * - `nextLabel`, where going on is itself an act the person should read ("Continue: ask these servers").
 * - `early`, where the wizard can do its work with the later steps left as they are: the last step's
 *   button is then offered from this step on, plain, beside the filled Next.
 * - `actions`, once the work has started or ended: the steps are over, and the row holds what the
 *   caller gives it (Stop, Open the layer) in place of Back and Next. Pass `step` past the last step
 *   and the trail shows every step done.
 *
 * `busy` turns the row off while the work runs, and by itself also holds the dialog open. Where the
 * work goes on whether or not the dialog is there (a file being sent to the server), pass
 * `locked={false}` and the dialog can still be closed.
 */
export default function Wizard({
  title,
  steps,
  step,
  onBack,
  onNext,
  canNext = true,
  nextLabel = 'Next',
  finishLabel,
  busyLabel,
  onFinish,
  canFinish = true,
  early = false,
  extra,
  actions,
  onClose,
  dirty = false,
  busy = false,
  locked = busy,
  cancelLabel,
  size = 'md',
  className,
  children,
}: {
  title: ReactNode
  /** The steps' names, in order. */
  steps: string[]
  /** The current step, from 0. */
  step: number
  onBack: () => void
  onNext: () => void
  /** The current step is filled in well enough to leave. */
  canNext?: boolean
  /** The forward button's words on this step, when "Next" would hide what pressing it does. */
  nextLabel?: string
  /** The last step's button: what the wizard does. */
  finishLabel: string
  /** The same button while the work runs ("Creating…"). */
  busyLabel?: string
  onFinish: () => void
  canFinish?: boolean
  /** Offer the last step's button on this step too, plain, before Next. */
  early?: boolean
  /** Buttons that belong to this step and are neither Back nor forward ("Save the report"); drawn first. */
  extra?: ReactNode
  /** The whole right-hand row, in place of Back and Next, once the steps are over. */
  actions?: ReactNode
  onClose: () => void
  dirty?: boolean
  busy?: boolean
  /** The dialog cannot be closed just now. As `busy`, unless said otherwise. */
  locked?: boolean
  /** The quiet button at the left; "Close" once there is nothing left to cancel. */
  cancelLabel?: string | null
  size?: 'sm' | 'md' | 'lg'
  className?: string
  children?: ReactNode
}) {
  const last = step >= steps.length - 1
  // The button that was pressed may not be drawn on the step it led to: Next gives way to the last
  // step's button, Back is gone on the first step, and the caller's buttons replace the whole row.
  // The keyboard would then be on nothing; it goes to the step's first control instead.
  const over = actions != null
  useEffect(() => regain(document), [step, over])
  const finish = (filled: boolean) => (
    <button
      type="button"
      className={filled ? 'btn btn--primary' : 'btn'}
      onClick={once(onFinish)}
      disabled={busy || !canFinish}
    >
      {busy ? (busyLabel ?? finishLabel) : finishLabel}
    </button>
  )
  return (
    <Dialog
      title={title}
      size={size}
      onClose={onClose}
      dirty={dirty}
      busy={locked}
      cancelLabel={cancelLabel}
      className={className}
      subhead={<StepTrail steps={steps} current={step} />}
    >
      {children}
      <DialogActions>
        {/* The whole row takes no second click of a double-click, whichever button is under it: once
            the work has started the caller's buttons stand where the last button stood, and if the work
            answers between the two clicks the second would press one of them. Heard on the way down,
            before the button; it lays nothing out of its own. */}
        <span
          style={{ display: 'contents' }}
          onClickCapture={(e) => {
            if (e.detail > 1) e.stopPropagation()
          }}
        >
        {actions != null ? (
          actions
        ) : (
          <>
            {extra}
            {step > 0 && (
              <button type="button" className="btn" onClick={once(onBack)} disabled={busy}>
                Back
              </button>
            )}
            {last ? (
              finish(true)
            ) : (
              <>
                {early && finish(false)}
                <button type="button" className="btn btn--primary" onClick={once(onNext)} disabled={busy || !canNext}>
                  {nextLabel}
                </button>
              </>
            )}
          </>
        )}
        </span>
      </DialogActions>
    </Dialog>
  )
}
