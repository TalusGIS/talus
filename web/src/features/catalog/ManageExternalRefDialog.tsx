import { useEffect, useRef, useState } from 'react'

import { EXT_KIND_LABEL, EXT_PALETTE, probeExternalUrl } from '@/features/map/addFromUrl'
import {
  ApiError,
  fetchExternalRef,
  fetchExternalRefShares,
  setExternalRefShares,
  updateExternalRef,
} from '@/lib/api'
import type { ExternalRef, ExternalRefSummary, ShareLevel } from '@/lib/api'

import { refEdit, type RefForm } from './externalRefEdit'
import ManageAbout from './ManageAbout'
import ManageFrame, { Saved } from './ManageFrame'
import { sectionsFor, type ManageSectionId } from './manageSections'
import SharingPanel from './SharingPanel'
import { shareBadgeLevel } from './SharingSection'
import TransferOwnershipSection from './TransferOwnershipSection'
import { useSharing } from './useSharing'
import { DialogActions, DialogError } from '@/components/Dialog'

/** Said when the address was edited while it was being checked. */
const ADDRESS_CHANGED = 'The address was changed while it was being checked, so nothing was saved. Press Save details again.'

/**
 * Manage dialog for a reference item (decision-external-catalog-items.md): Sharing (org/group/public,
 * the layer parity set) · Details (title, description, URL, where, color) · Settings (Transfer).
 * Editing the URL/where is the POINT of the hybrid model — a central fix here propagates to every
 * referencing map on its next open (ops fall back to their snapshot only when this item is gone).
 * The kind is immutable (a different protocol is a different reference). No delete-protection —
 * deletion is already harmless (maps heal via snapshot), so the guard-rail would protect nothing.
 * Opened only for canManage rows (CatalogView gates); the server re-enforces every write.
 */
export default function ManageExternalRefDialog({
  refItem,
  accessToken,
  onUpdated,
  onSharesChange,
  onTransferred,
  onClose,
}: {
  refItem: ExternalRefSummary
  accessToken: string
  /** Details saved: what the server answered, for the Catalog to lay over its row as that row is now.
   *  Never the row this was opened with, which may be older than a change made here since. */
  onUpdated?: (r: ExternalRef) => void
  onSharesChange?: (level: ShareLevel) => void
  onTransferred?: () => void
  onClose: () => void
}) {
  const isVector = refItem.externalKind === 'arcgis-feature' || refItem.externalKind === 'geojson'

  // Details (the mutable spec surface).
  const [opened, setOpened] = useState<RefForm>(() => ({
    title: refItem.title,
    description: refItem.description ?? '',
    url: refItem.url,
    where: refItem.where ?? '',
    color: refItem.color ?? EXT_PALETTE[0],
  }))
  const [title, setTitle] = useState(opened.title)
  const [description, setDescription] = useState(opened.description)
  const [url, setUrl] = useState(opened.url)
  const [where, setWhere] = useState(opened.where)
  const [color, setColor] = useState(opened.color)
  const [detailsSaving, setDetailsSaving] = useState(false)
  // A save first asks the reference's own server whether the new address answers, and that server may
  // take as long as it likes. Nothing is written while it is asked, so Manage is not held meanwhile:
  // it can be closed, or the change discarded, and an answer that comes after that saves nothing.
  // Nor is anything written while Manage is asking "Discard what you entered?": the question says the
  // change has not been saved, so the save waits for the person's answer. And if the address in the
  // form is by then not the one that was checked, it is not the one to save.
  const [checking, setChecking] = useState(false)
  const saveNo = useRef(0)
  const here = useRef(true)
  useEffect(() => {
    here.current = true
    return () => {
      here.current = false
    }
  }, [])
  const asking = useRef(false)
  const waiting = useRef<(() => void)[]>([]) // more than one: a check given up may still be waiting too
  function onAsking(now: boolean): void {
    asking.current = now
    if (!now) waiting.current.splice(0).forEach((go) => go())
  }
  // The form and the sign-in as they are when a slow check is over, not as they were at the press.
  const latest = useRef({ title, description, url, where, color, accessToken })
  latest.current = { title, description, url, where, color, accessToken }
  const [detailsError, setDetailsError] = useState<string | null>(null)
  const [detailsSaved, setDetailsSaved] = useState(false)
  const detailsDirty =
    title !== opened.title || description !== opened.description || url !== opened.url || where !== opened.where || color !== opened.color

  const sharing = useSharing({
    id: refItem.id,
    accessToken,
    read: fetchExternalRefShares,
    write: setExternalRefShares,
    onSharesChange,
  })
  const sections = sectionsFor({ details: true })
  const [tab, setTab] = useState<ManageSectionId>('sharing')

  async function saveDetails(): Promise<void> {
    setDetailsSaving(true)
    setDetailsSaved(false)
    setDetailsError(null)
    const mine = ++saveNo.current
    const givenUp = (): boolean => !here.current || mine !== saveNo.current
    const form: RefForm = { title, description, url, where, color }
    const addressMoved = (): boolean =>
      latest.current.url.trim() !== url.trim() || latest.current.where.trim() !== where.trim()
    // The address that was checked is not the one in the form any more: nothing is saved. That is said
    // while something in the form is still unsaved; if all of it was put back there is nothing to say.
    function stopForNewAddress(): void {
      setDetailsSaving(false)
      const left = (Object.keys(form) as (keyof RefForm)[]).some((k) => latest.current[k] !== opened[k])
      if (left) setDetailsError(ADDRESS_CHANGED)
    }
    try {
      // The reference as it stands now, not as the Catalog's list had it (externalRefEdit says why).
      const now = await fetchExternalRef(refItem.id, accessToken)
      let next = refEdit(opened, form, now, isVector)
      // Re-probe when the CONNECTION spec changed — the same honest paste-time check create runs
      // (browser-side only, the no-proxy fence), so a typo'd URL/where fails HERE instead of
      // silently blanking every referencing map. The kind is immutable (a different protocol is a
      // different reference), so a URL that probes as another kind is an error, not a repoint.
      // For arcgis-feature the where rides the probe as a /query URL, validating the PAIR against
      // the live service; geometryType refreshes from the probe (a repointed layer may differ).
      if (next.url !== now.url || (next.where ?? '') !== (now.where ?? '')) {
        const probeInput =
          refItem.externalKind === 'arcgis-feature' && next.where
            ? `${next.url}/query?where=${encodeURIComponent(next.where)}`
            : next.url
        setChecking(true)
        let probe
        let since = now
        try {
          probe = await probeExternalUrl(probeInput)
          // The check, and the person's answer, may take minutes: what others changed meanwhile stays, so
          // the reference is read again, last. A question that comes up during that read is waited for too.
          do {
            if (asking.current) await new Promise<void>((go) => waiting.current.push(go))
            if (givenUp()) return
            since = await fetchExternalRef(refItem.id, latest.current.accessToken)
          } while (asking.current && !givenUp())
        } catch (e) {
          // What is wrong with an address the person has since taken away is of no use to them.
          if (!givenUp() && addressMoved()) return stopForNewAddress()
          throw e
        } finally {
          if (!givenUp()) setChecking(false)
        }
        if (givenUp()) return
        if (addressMoved()) return stopForNewAddress()
        if (probe.externalKind !== refItem.externalKind) {
          throw new Error(
            `That URL is a ${EXT_KIND_LABEL[probe.externalKind]}, but this reference is a ` +
              `${EXT_KIND_LABEL[refItem.externalKind]} — create a new reference for a different service kind.`,
          )
        }
        // Somebody else changed the half of the address that was not changed here: the two together are not
        // what was checked.
        const checked = next
        next = refEdit(opened, form, since, isVector)
        if (next.url !== checked.url || (next.where ?? '') !== (checked.where ?? '')) return stopForNewAddress()
        if (probe.geometryType) next.geometryType = probe.geometryType
      }
      const updated = await updateExternalRef(refItem.id, next, latest.current.accessToken)
      onUpdated?.(updated)
      setOpened(form) // what a later save, and "unsaved", are measured from
      setDetailsSaved(true)
      setDetailsSaving(false)
    } catch (e) {
      if (givenUp()) return
      setDetailsError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e))
      setDetailsSaving(false)
    }
  }

  return (
    <ManageFrame
      // The name as last saved here: what this was opened with is older once a rename is saved.
      title={<>Manage “{opened.title}”</>}
      about={
        <ManageAbout
          kind={EXT_KIND_LABEL[refItem.externalKind]}
          mine={refItem.owner}
          ownerName={refItem.ownerName}
          sharedAs={sharing.shared ? shareBadgeLevel(sharing.shared) : (refItem.shareLevel ?? null)}
        />
      }
      sections={sections}
      active={tab}
      onChange={setTab}
      onClose={onClose}
      busy={sharing.saving || (detailsSaving && !checking)}
      dirty={sharing.dirty || detailsDirty}
      onAsking={onAsking}
      onDiscard={() => {
        saveNo.current += 1 // a check still out no longer leads to a save
        setDetailsSaving(false)
        setChecking(false)
        sharing.reset()
        setTitle(opened.title)
        setDescription(opened.description)
        setUrl(opened.url)
        setWhere(opened.where)
        setColor(opened.color)
        setDetailsError(null)
      }}
    >
      {tab === 'sharing' && (
        <SharingPanel
          itemNoun="reference"
          sharing={sharing}
          onSave={() => void sharing.save()}
        />
      )}

      {tab === 'details' && (
        <section className="modal__section">
          <p className="modal__muted">
            A read-only pointer to a remote service. Fixing the URL here updates every map that references
            this item.
          </p>
          <label className="sign-form__field">
            <span>Title</span>
            <input
              type="text"
              value={title}
              maxLength={80}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label className="sign-form__field">
            <span>Description</span>
            <textarea
              value={description}
              maxLength={2000}
              rows={2}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <label className="sign-form__field">
            <span>Service URL</span>
            <input
              type="url"
              value={url}
              maxLength={2000}
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
          {refItem.externalKind === 'arcgis-feature' && (
            <label className="sign-form__field">
              <span>Filter</span>
              <input
                type="text"
                value={where}
                maxLength={2000}
                onChange={(e) => setWhere(e.target.value)}
                />
            </label>
          )}
          {isVector && (
            <div className="modal__swatches">
              {EXT_PALETTE.map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`modal__swatch${color === c ? ' is-selected' : ''}`}
                  style={{ background: c }}
                  aria-label={`Color ${c}`}
                  aria-pressed={color === c}
                  onClick={() => setColor(c)}
                />
              ))}
            </div>
          )}
          <DialogError>{detailsError}</DialogError>
          <DialogActions>
            {detailsSaved && !detailsDirty && <Saved />}
            <button
              type="button"
              className="btn btn--primary"
              disabled={detailsSaving || !title.trim() || !url.trim()}
              onClick={() => void saveDetails()}
            >
              {checking ? 'Checking the address…' : detailsSaving ? 'Saving…' : 'Save details'}
            </button>
          </DialogActions>
        </section>
      )}

      {/* A reference has no delete protection: deleting one is harmless, as maps keep their own copy. */}
      {tab === 'settings' &&
        (sharing.canTransfer ? (
          <section className="modal__section">
            <TransferOwnershipSection
              itemType="external"
              itemId={refItem.id}
              itemNoun="reference"
              currentOwnerId={refItem.ownerId}
              accessToken={accessToken}
              onTransferred={() => {
                onTransferred?.()
                onClose()
              }}
            />
          </section>
        ) : (
          // Whether a member may transfer is the organization's rule, read with the sharing: not said
          // of this person until it is known.
          sharing.ready && <p className="modal__muted">An administrator can transfer this reference to another owner.</p>
        ))}
    </ManageFrame>
  )
}
