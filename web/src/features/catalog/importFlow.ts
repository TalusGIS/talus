import type { ReactNode } from 'react'

/**
 * What the Import wizard calls its source for addresses. The server names the same source when it
 * refuses a KML that holds addresses and no coordinates, and the file source looks for these words in
 * that refusal to offer the way across. Kept once so the card and the look-up cannot drift apart.
 */
export const ADDRESSES_SOURCE = 'A list of addresses'

/**
 * One source of the Import wizard, as the wizard sees it: the steps that follow the question of
 * source, where the person is among them, what that step shows, and what its buttons do.
 *
 * Each source keeps its own state and makes its own calls. The wizard draws one dialog for all of
 * them, so the frame (the title, the trail, the row of buttons, closing) is the same whatever is
 * being brought in, and going back to the question of source does not lose what a source was told.
 */
export interface ImportFlow {
  /** The names of this source's steps, in order, after "Source". */
  steps: string[]
  /** The step the person is on, from 0. `steps.length` once the work has started or ended. */
  step: number
  /** What the current step shows. */
  body: ReactNode
  /** Back, from any step but this source's first; the wizard itself goes back from there. */
  back: () => void
  next: () => void
  canNext: boolean
  /** The forward button's words on this step, when "Next" would hide what pressing it does. */
  nextLabel?: string
  /** The last step's button, and the same button while its work runs. */
  finishLabel: string
  busyLabel?: string
  finish: () => void
  canFinish: boolean
  /** Buttons that belong to the current step and are neither Back nor forward. */
  extra?: ReactNode
  /** The row of buttons once the steps are over: what can be done with a running or finished job. */
  actions?: ReactNode
  /** The quiet button's word once there is nothing left to cancel ("Close"); null for none at all. */
  cancelLabel?: string | null
  /** Something was entered that closing would lose. */
  dirty: boolean
  /** Work is running: the row of buttons is off. */
  busy: boolean
  /** The dialog cannot be closed just now: the browser itself is doing work that closing would break. */
  locked: boolean
  /** The dialog's width on this step; large for a report. */
  size?: 'md' | 'lg'
  /** What closing means for this source just now (telling the Catalog a layer exists, for one). */
  close: () => void
}
