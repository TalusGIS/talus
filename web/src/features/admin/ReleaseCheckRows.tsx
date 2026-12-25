import { useState } from 'react'
import { useAuth } from 'react-oidc-context'

import { announceReleaseCheckChanged } from '@/features/shell/releaseCheck'
import { ApiError, updateReleaseCheck, type ReleaseCheck } from '@/lib/api'
import Callout from '@/components/Callout'

/**
 * The release check on Admin → Health: the one-time question, the "newer release" note on the
 * Running line, and the switch. Health is otherwise status only; this switch is its one control,
 * placed beside the version so an administrator finds it where they look to see what they run.
 *
 * Off until an administrator turns it on. While on, the server (not this browser) asks GitHub once a
 * day for the latest Talus release and sends nothing about this server. The two links come from the
 * server, built from fixed addresses and a checked tag.
 */

function useReleaseCheckWrite() {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const send = async (body: { enabled: boolean } | { notNow: true }) => {
    setBusy(true)
    setError(null)
    try {
      await updateReleaseCheck(token, body)
      announceReleaseCheckChanged()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'The change was not saved. Try again.')
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, send }
}

/** Asked once, at the top of Health, until an administrator turns it on or answers "Not now". */
export function ReleaseQuestion({ rc }: { rc: ReleaseCheck | null }) {
  const { busy, error, send } = useReleaseCheckWrite()
  if (!rc?.askToEnable) return null
  return (
    <Callout tone="info" role="region" ariaLabel="Release notices" className="release-question" title="Turn on release notices?">
      <p className="release-question__body">
        Once a day the server asks GitHub for the latest Talus release and sends nothing about this
        server. When a newer release is out, administrators see it here and on the Admin tab.
      </p>
      <div className="release-question__actions">
        <button
          type="button"
          className="btn btn--sm btn--primary"
          disabled={busy}
          onClick={() => void send({ enabled: true })}
        >
          {busy ? 'Checking…' : 'Turn on'}
        </button>
        <button
          type="button"
          className="btn btn--sm btn--ghost"
          disabled={busy}
          onClick={() => void send({ notNow: true })}
        >
          Not now
        </button>
      </div>
      {error ? <p className="sa__error">{error}</p> : null}
    </Callout>
  )
}

/** The "newer release" note appended to the Running line. */
export function NewerRelease({ rc }: { rc: ReleaseCheck | null }) {
  if (!rc?.updateAvailable || !rc.latest) return null
  return (
    <span className="health-flag">
      {' · '}
      {rc.latest} is available{rc.security ? ', with security fixes' : ''}
      {rc.releaseNotesUrl ? (
        <>
          {' — '}
          <a href={rc.releaseNotesUrl} target="_blank" rel="noopener noreferrer">
            release notes
          </a>
        </>
      ) : null}
      {rc.upgradeUrl ? (
        <>
          {' · '}
          <a href={rc.upgradeUrl} target="_blank" rel="noopener noreferrer">
            how to upgrade
          </a>
        </>
      ) : null}
    </span>
  )
}

/** The switch and the last check, as the value of Health's "Release check" row. */
export function ReleaseCheckSwitch({
  rc,
  ago,
}: {
  rc: ReleaseCheck | null
  ago: (iso: string | null) => string
}) {
  const { busy, error, send } = useReleaseCheckWrite()
  if (rc === null) return <>—</>
  if (!rc.checkable) {
    return <span className="sa__muted">not available: this is not a release build</span>
  }

  const failing =
    rc.enabled &&
    rc.attemptedAt !== null &&
    (rc.succeededAt === null || new Date(rc.attemptedAt) > new Date(rc.succeededAt))

  return (
    <>
      <label className="switch release-switch">
        <input
          type="checkbox"
          // The visible label is only "On"/"Off"; a screen reader needs what is on or off.
          aria-label={`Release check ${rc.enabled ? 'on' : 'off'}`}
          checked={rc.enabled}
          disabled={busy}
          onChange={(e) => void send({ enabled: e.target.checked })}
        />
        <span className="switch__track" aria-hidden="true" />
        <span>{rc.enabled ? 'On' : 'Off'}</span>
      </label>
      {busy ? (
        <span className="sa__muted"> · checking…</span>
      ) : !rc.enabled ? (
        <span className="sa__muted">
          {' '}
          · once a day the server would ask GitHub for the latest release; nothing about this server
          is sent
        </span>
      ) : failing ? (
        <span className="health-flag">
          {' '}
          · has not reached GitHub
          {rc.succeededAt ? ` since ${new Date(rc.succeededAt).toLocaleString()}` : ' yet'}
        </span>
      ) : rc.succeededAt ? (
        <span className="sa__muted"> · checked {ago(rc.succeededAt)}</span>
      ) : (
        <span className="sa__muted"> · first check pending</span>
      )}
      {error ? <span className="sa__error"> · {error}</span> : null}
    </>
  )
}
