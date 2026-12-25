import type { ReactNode } from 'react'

import Callout from './Callout'
import Dialog, { DialogActions } from './Dialog'

/**
 * The one confirmation dialog: it takes the place of the browser's own confirm box, which cannot
 * state a consequence, cannot be styled and cannot show that work is running. `consequence` is
 * drawn as a callout whose tone follows the button: `danger` only for what destroys something or
 * cannot be undone (a filled red button, a red callout), `primary` for what is broad but can be
 * undone (a warning callout). The keyboard starts on Cancel: the safe choice when the other button
 * destroys something.
 */
export default function ConfirmDialog({
  title,
  children,
  consequence,
  confirmLabel,
  cancelLabel = 'Cancel',
  tone = 'primary',
  onConfirm,
  onCancel,
  busy = false,
}: {
  title: string
  children?: ReactNode
  consequence?: ReactNode
  confirmLabel: string
  cancelLabel?: string
  tone?: 'primary' | 'danger'
  onConfirm: () => void
  onCancel: () => void
  busy?: boolean
}) {
  // The shell gives it Escape, the close button and Cancel (all of them onCancel, none while busy), and
  // starts the keyboard on Cancel because this is a question that guards an action.
  return (
    <Dialog title={title} role="alertdialog" className="modal--confirm" onClose={onCancel} busy={busy} cancelLabel={cancelLabel}>
      {children}
      {consequence != null && <Callout tone={tone === 'danger' ? 'danger' : 'warning'}>{consequence}</Callout>}
      <DialogActions>
        <button
          type="button"
          className={`btn btn--primary${tone === 'danger' ? ' btn--danger' : ''}`}
          onClick={onConfirm}
          disabled={busy}
        >
          {busy ? 'Working…' : confirmLabel}
        </button>
      </DialogActions>
    </Dialog>
  )
}
