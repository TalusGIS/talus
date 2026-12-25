import Dialog, { DialogActions } from './Dialog'

/**
 * The question an editor asks before unsaved work is lost by leaving it: "Leave this dashboard?", with
 * Stay as the safe answer (Escape and the close button mean Stay, and the keyboard starts on it).
 */
export default function LeaveDialog({ what, onStay, onLeave }: { what: string; onStay: () => void; onLeave: () => void }) {
  return (
    <Dialog title={`Leave this ${what}?`} role="alertdialog" onClose={onStay} cancelLabel="Stay">
      <section className="modal__section">
        <p>Your changes are not saved. They will be lost if you leave.</p>
      </section>
      <DialogActions>
        <button type="button" className="btn btn--primary btn--danger" onClick={onLeave}>
          Leave
        </button>
      </DialogActions>
    </Dialog>
  )
}
