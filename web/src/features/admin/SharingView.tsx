import { useEffect, useRef, useState } from 'react'
import { useAuth } from 'react-oidc-context'

import ConfirmDialog from '@/components/ConfirmDialog'
import Fold from '@/components/Fold'
import {
  ApiError,
  fetchOrgSettings,
  fetchPublicSharing,
  updateOrgSettings,
  updatePublicSharing,
  type OrgSettings,
  type PublicSharingState,
} from '@/lib/api'
import AdminHead from '@/features/admin/AdminHead'

/** The two policies this page owns, or some of them. */
type Policy = Partial<Pick<OrgSettings, 'nonadminCanSharePublic' | 'nonadminCanTransferOwnership'>>

/** What is chosen and is not, as far as is known, what is stored. */
function unsaved(chosen: Policy, stored: Policy): Policy {
  const keys = (Object.keys(chosen) as (keyof Policy)[]).filter((k) => chosen[k] !== stored[k])
  return Object.fromEntries(keys.map((k) => [k, chosen[k]]))
}

/**
 * Admin → Sharing & access (handoff-admin-1a §3.2, split out of the Settings catch-all).
 * Two concerns, both about who may expose what, with two deliberately different save models:
 *
 * The MASTER switch (decision-public-sharing-reachable.md) — whether this organization
 * offers public access at all. Its own endpoint, committing the moment it is confirmed and
 * never batched behind a Save button: enabling internet-facing publication is a separate
 * deliberate act, and turning it OFF stops serving already-public items immediately.
 *
 * The POLICY checkboxes (Talus 23/26) — may non-admin owners share publicly / transfer
 * ownership themselves. Batched under one "Save policy" button via PUT /org-settings. The
 * PUT body requires the banner fields, so the save reads them just before and echoes them — the
 * governance keys are what this page owns; Notices owns the banner.
 *
 * Everything admin-gated server-side; behind RequireAdmin.
 */
export default function SharingView() {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''

  // The policies as they are stored, as far as is known (one left out: it is not known), and what was chosen here and is
  // not stored yet. Only what is chosen can be sent: a box nobody touched follows what is stored and is never a change.
  const [saved, setSaved] = useState<Policy | null>(null)
  const [chosen, setChosen] = useState<Policy>({})
  const nonadminPublic = chosen.nonadminCanSharePublic ?? saved?.nonadminCanSharePublic ?? false
  const nonadminTransfer = chosen.nonadminCanTransferOwnership ?? saved?.nonadminCanTransferOwnership ?? false
  const [publicSharing, setPublicSharing] = useState<PublicSharingState | null>(null)
  const [sharingBusy, setSharingBusy] = useState(false)
  const [sharingError, setSharingError] = useState<string | null>(null)
  // The master switch's pending direction while its ConfirmDialog is open (null = closed).
  const [confirmNext, setConfirmNext] = useState<boolean | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [justSaved, setJustSaved] = useState(false)

  const loadedFor = useRef<string | null>(null)
  /** The settings have been read: what was chosen here stays chosen, unless it is what is stored. */
  function known(s: OrgSettings): void {
    loadedFor.current = 'settings'
    setSaved(s)
    setChosen((c) => unsaved(c, s))
  }
  useEffect(() => {
    if (!token || loadedFor.current === 'settings') return // read once; a save and the switch read them again
    let active = true
    const overtaken = () => !active || loadedFor.current === 'settings' // the switch may have read them since
    fetchOrgSettings(token)
      .then((s) => {
        if (overtaken()) return
        known(s)
        setError(null)
      })
      .catch((e) => {
        if (!overtaken()) setError(e instanceof ApiError ? e.message : 'Failed to load settings')
      })
    return () => {
      active = false
    }
  }, [token])

  // Its own endpoint, so its own read, tried again at each renewal until it has been read. Failure here
  // must not blank the page: an admin who cannot read the master switch can still set the policy.
  const switchRead = useRef(false)
  useEffect(() => {
    if (!token || switchRead.current) return
    let active = true
    fetchPublicSharing(token)
      .then((ps) => {
        if (!active) return
        switchRead.current = true
        setPublicSharing(ps)
        setSharingError(null)
      })
      .catch(
        (e) =>
          active &&
          setSharingError(e instanceof ApiError ? e.message : 'Failed to load public sharing'),
      )
    return () => {
      active = false
    }
  }, [token])

  /**
   * Flip the master switch (after its ConfirmDialog is confirmed). Both directions confirm,
   * for different reasons.
   *
   * ON is the blunt one: this is the moment a municipal deployment starts publishing to the open
   * internet, and it should never happen by a stray click on a checkbox.
   *
   * OFF names the consequence with a number, because the switch gates the anonymous READ path and
   * not merely the write path: items that are already public STOP BEING SERVED the instant it
   * flips. That is the right behaviour — the alternative leaves data exposed after an admin
   * believes they closed the door — but it must be stated, not discovered.
   */
  async function toggleSharing(next: boolean): Promise<void> {
    setSharingBusy(true)
    setSharingError(null)
    try {
      setPublicSharing(await updatePublicSharing(next, token))
    } catch (e) {
      if (e instanceof ApiError && e.status < 500) setSharingError(e.message) // refused, so it is as it was
      else {
        // It can have been changed though the answer was lost, so it is read. Until it has been, the switch is not
        // shown: it would say Off of a server that is public.
        setConfirmNext(null)
        setPublicSharing(null)
        const now = await fetchPublicSharing(token).catch(() => null)
        setPublicSharing(now)
        switchRead.current = now !== null // if not, it is asked for at the next renewal of the sign-in
        if (now === null) setSharingError('The server did not answer. Public sharing may or may not have been changed. Open this page again to see.')
        else if (now.enabled !== next) setSharingError(e instanceof ApiError ? e.message : 'Could not change public sharing')
      }
    }
    try {
      // The share dialogs read the master switch out of the org-settings projection, so re-read it
      // here — otherwise this page and the rest of the portal would disagree until a reload.
      known(await fetchOrgSettings(token))
      setError(null)
    } catch {
      // the policies stay as they were read; a save reads them again
    }
    setSharingBusy(false)
    setConfirmNext(null)
  }

  // One at a time: the switch and a save both read the settings again, and an older answer would take the newer one's place.
  const working = busy || sharingBusy

  /** The master switch's confirmation copy — the well-written browser-alert prompt, re-housed (§5). */
  function sharingConfirm(next: boolean) {
    const n = publicSharing?.publicItemCount ?? null
    if (next) {
      return (
        <ConfirmDialog
          title="Turn on public sharing?"
          confirmLabel="Turn on public sharing"
          busy={working}
          onConfirm={() => void toggleSharing(true)}
          onCancel={() => setConfirmNext(null)}
          consequence="Turn this on only if this server is meant to be reachable by the public."
        >
          <p>
            Layers, maps and Open Data datasets shared to Public Access become readable by{' '}
            <strong>anyone on the internet</strong>, with no sign-in. Nothing becomes public on
            its own — you choose what to share — but the capability is live from the moment you
            confirm.
          </p>
        </ConfirmDialog>
      )
    }
    return (
      <ConfirmDialog
        title="Turn off public sharing?"
        confirmLabel="Turn off public sharing"
        busy={working}
        onConfirm={() => void toggleSharing(false)}
        onCancel={() => setConfirmNext(null)}
        consequence={
          n === 0 ? undefined : (
            <>
              {n === null
                ? 'Anything currently shared publicly (the number could not be read just now) stops being served'
                : `${n} item${n === 1 ? ' is' : 's are'} currently shared publicly. Turning this off stops serving ${n === 1 ? 'it' : 'them'}`}{' '}
              immediately — public maps, embedded maps, and the Open Data / DCAT-US feed all go
              dark right away.
            </>
          )
        }
      >
        {n === 0 ? (
          <p>
            Nothing is shared publicly right now, so nothing stops being served. Public sharing,
            the public map embed and the Open Data feed become unavailable until you turn this
            back on.
          </p>
        ) : (
          <p>
            Map tiles a visitor’s browser has already fetched may linger for up to a minute.
            Each item keeps its sharing setting, so turning this back on restores{' '}
            {n === 1 ? 'it' : 'them'}.
          </p>
        )}
      </ConfirmDialog>
    )
  }

  const dirty = Object.keys(chosen).length > 0

  function choose(policy: Policy): void {
    setChosen((c) => unsaved({ ...c, ...policy }, saved ?? {}))
    setJustSaved(false)
  }

  async function savePolicy(): Promise<void> {
    setBusy(true)
    setError(null)
    let sent: Policy | null = null
    try {
      // The PUT body requires the banner fields (Notices owns them). They are read now, not echoed from when
      // this page was opened: a notice taken down since would go up again. Of the policies only what was chosen
      // here is sent, so that another administrator's change to the other one stands too.
      const now = await fetchOrgSettings(token)
      known(now)
      const change = unsaved(chosen, now)
      if (Object.keys(change).length > 0) {
        sent = change
        known(
          await updateOrgSettings(
            { bannerEnabled: now.bannerEnabled, bannerMessage: now.bannerMessage, bannerLevel: now.bannerLevel, ...change },
            token,
          ),
        )
      }
      setJustSaved(true)
    } catch (e) {
      // A save can be stored though its answer was lost. What is stored is read; until it can be, the policies that were
      // sent are not known, and whatever is chosen for them can be saved.
      const now = sent && (await fetchOrgSettings(token).catch(() => null))
      if (now) known(now)
      else if (sent) {
        const notKnown = Object.fromEntries(Object.keys(sent).map((k) => [k, undefined]))
        setSaved((s) => ({ ...s, ...notKnown }))
      }
      if (now && sent && Object.keys(unsaved(sent, now)).length === 0) setJustSaved(true)
      else setError(e instanceof ApiError ? e.message : 'Save failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="admin">
      <AdminHead
        page="sharing"
        intro="Who may expose what: whether this organization publishes to the open internet at all, and what non-admin owners may do on their own."
      />

      <section className="org-settings__card">
        <h2 className="org-settings__heading">Public access</h2>
        <Fold lead="Whether this organization publishes anything to the open internet.">
          <p>
            This one switch governs three things: sharing a layer or map to <strong>Public Access</strong>,{' '}
            <strong>embedding</strong> a public map in another website, and the <strong>Open Data</strong> catalog
            and its DCAT-US feed (what a site like data.gov harvests). While it is off, all three are unavailable —
            nothing is served to anonymous visitors, whatever an item&rsquo;s own sharing says.
          </p>
        </Fold>

        {sharingError !== null && <p className="sa__error">{sharingError}</p>}

        {publicSharing === null ? (
          sharingError === null && <p className="sa__muted">Loading…</p>
        ) : (
          <>
            {/* Saves on its own endpoint the moment it is confirmed — deliberately NOT part of
                the Save policy batch below. */}
            <label className="switch">
              <input
                type="checkbox"
                checked={publicSharing.enabled}
                disabled={working}
                onChange={(e) => setConfirmNext(e.target.checked)}
              />
              <span className="switch__track" aria-hidden="true" />
              <span>
                <strong>Offer public access from this organization</strong>
              </span>
            </label>
            {publicSharing.enabled ? (
              <p className="sa__muted">
                On — content shared to Public Access is readable by anyone on the internet.{' '}
                {publicSharing.publicItemCount === null ? (
                  '(The number of publicly shared items is unavailable right now.)'
                ) : publicSharing.publicItemCount === 0 ? (
                  'Nothing is shared publicly yet.'
                ) : (
                  <>
                    <span className="mono-num">{publicSharing.publicItemCount}</span> item
                    {publicSharing.publicItemCount === 1 ? ' is' : 's are'} shared publicly
                    right now.
                  </>
                )}
              </p>
            ) : (
              <p className="sa__muted">
                Off (the default): public sharing, map embeds, and Open Data are all unavailable.
                Turning this on takes effect immediately — no restart, and no server access
                needed.
              </p>
            )}
          </>
        )}
      </section>

      {error !== null && <p className="sa__error">{error}</p>}

      {saved === null && error === null ? (
        <p className="sa__muted">Loading…</p>
      ) : saved === null ? null : (
        <section className="org-settings__card">
          <h2 className="org-settings__heading">Non-admin policy</h2>

          <p className="admin__note">
            Once public access is on, admins can always share content publicly. This setting
            controls whether non-admin owners (publishers who own the item) may do it too.
          </p>
          <label className="sa-check">
            <input
              type="checkbox"
              checked={nonadminPublic}
              disabled={working}
              onChange={(e) => choose({ nonadminCanSharePublic: e.target.checked })}
            />
            <span>Allow non-admin owners to share their layers and maps to Public Access</span>
          </label>
          {!nonadminPublic && (
            <p className="sa__muted">Off (recommended): only admins can make content public.</p>
          )}
          {publicSharing !== null && !publicSharing.enabled && nonadminPublic && (
            <p className="sa__muted">This has no effect while public access is off above.</p>
          )}

          <hr className="org-settings__rule" />

          <Fold lead="Transferring ownership hands an item to another member, who becomes its owner.">
            <p>
              Admins can always do this (e.g. to reassign a departing employee’s content); this setting controls
              whether owners may also transfer their <strong>own</strong> items to a colleague without an admin.
            </p>
          </Fold>
          <label className="sa-check">
            <input
              type="checkbox"
              checked={nonadminTransfer}
              disabled={working}
              onChange={(e) => choose({ nonadminCanTransferOwnership: e.target.checked })}
            />
            <span>Allow members to transfer ownership of their own items</span>
          </label>
          {!nonadminTransfer && <p className="sa__muted">Off: only admins can transfer ownership.</p>}

          <div className="sign-form__actions">
            {justSaved && !dirty && <span className="org-settings__saved">Saved.</span>}
            <button
              type="button"
              className="btn btn--sm btn--primary"
              onClick={() => void savePolicy()}
              disabled={working || !dirty}
            >
              {busy ? 'Saving…' : 'Save policy'}
            </button>
          </div>
        </section>
      )}

      {confirmNext !== null && publicSharing !== null && sharingConfirm(confirmNext)}
    </div>
  )
}
