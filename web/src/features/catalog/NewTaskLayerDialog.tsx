/**
 * New task layer (forms-and-tasks ft5): one step makes an ordinary point layer set up for tasks — its fields, the
 * status and priority pick lists, a pick list of the organization's people for Assigned to, a form with an inbox
 * "Assigned to me" and one "Unassigned", and the times a task became Assigned and Completed. Who sees and edits the
 * tasks is the layer's sharing, as for any layer.
 */
import { useState } from 'react'

import CloseButton from '@/components/CloseButton'
import { ApiError, createTaskLayer } from '@/lib/api'

export default function NewTaskLayerDialog({
  accessToken,
  onClose,
  onCreated,
}: {
  accessToken: string
  onClose: () => void
  onCreated: (layerId: string) => void
}) {
  const [name, setName] = useState('Tasks')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const create = async () => {
    setBusy(true)
    setError(null)
    try {
      const r = await createTaskLayer(name.trim(), accessToken)
      onCreated(r.layer_id)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'The task layer could not be made.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal__backdrop" role="presentation" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="New task layer" onClick={(e) => e.stopPropagation()}>
        <div className="modal__header">
          <h2 className="modal__title">New task layer</h2>
          <CloseButton onClick={onClose} />
        </div>
        <p className="modal__muted" style={{ marginTop: 0 }}>
          A point layer set up for tasks: Task, Status, Assigned to, Due date, Priority, Notes, a Reason when a task is
          declined, the asset a task is for, and the times it was assigned and completed. Assigned to lists your
          organization's people by name and username, a picklist everyone signed in can see; add people who join later
          on the Domains page. Talus Field shows each person the tasks
          assigned to them. Share the layer with the crew, with editing on, as you would any layer.
        </p>
        <label className="sign-form__field">
          <span>Name</span>
          <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} aria-label="Name" />
        </label>
        {error && <p className="sign-form__error">{error}</p>}
        <div className="sign-form__actions">
          <button type="button" className="btn btn--sm" disabled={busy || name.trim() === ''} onClick={() => void create()}>
            {busy ? 'Making…' : 'Make task layer'}
          </button>
          <button type="button" className="btn btn--sm" disabled={busy} onClick={onClose}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  )
}
