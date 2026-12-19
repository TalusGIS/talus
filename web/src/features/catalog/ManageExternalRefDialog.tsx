import { useEffect, useRef, useState } from 'react'

import { EXT_KIND_LABEL, EXT_PALETTE, probeExternalUrl } from '@/features/map/addFromUrl'
import {
  ApiError,
  fetchExternalRef,
  fetchExternalRefShares,
  fetchOrgSettings,
  fetchShareableGroups,
  setExternalRefShares,
  updateExternalRef,
} from '@/lib/api'
import type { ExternalRefSummary, ShareGroup, ShareLevel } from '@/lib/api'
import { useIsAdmin } from '@/lib/auth/roles'

import { refEdit, type RefForm } from './externalRefEdit'
import SharingSection, { shareBadgeLevel } from './SharingSection'
import { asShown, groupsOf, SHARING_MOVED, sharingMoved, tierOf, type StoredShares } from './sharesEdit'
import TransferOwnershipSection from './TransferOwnershipSection'
import CloseButton from '@/components/CloseButton'
import ReadFailed from '@/components/ReadFailed'
import { readFault } from '@/lib/readFault'

/**
 * Manage dialog for a reference item (decision-external-catalog-items.md): Details (title,
 * description, URL, where, color) · Sharing (org/group/public, the layer parity set) · Transfer.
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
  /** Details saved — patch the catalog row live (title/description/color/url/where). */
  onUpdated?: (r: ExternalRefSummary) => void
  onSharesChange?: (level: ShareLevel) => void
  onTransferred?: () => void
  onClose: () => void
}) {
  const isAdmin = useIsAdmin()
  const isVector = refItem.externalKind === 'arcgis-feature' || refItem.externalKind === 'geojson'

  // Details (the mutable spec surface).
  const [opened] = useState<RefForm>(() => ({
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
  const [detailsError, setDetailsError] = useState<string | null>(null)

  // Sharing (the ManageLayerDialog pattern: level radio + additive groups + gated public tier).
  const [groups, setGroups] = useState<ShareGroup[] | null>(null)
  const [level, setLevel] = useState<'owner' | 'org' | 'public'>('owner')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [publicEnabled, setPublicEnabled] = useState(false) // F6 deploy switch
  const [nonadminMayPublic, setNonadminMayPublic] = useState(false)
  const [nonadminMayTransfer, setNonadminMayTransfer] = useState(false)
  const [shareError, setShareError] = useState<string | null>(null)
  const [shared, setShared] = useState<StoredShares | null>(null) // the sharing as it stood when this dialog read it
  const [loadError, setLoadError] = useState<string | null>(null) // why that read failed; cleared by the next good one
  const [attempt, setAttempt] = useState(0) // raised by Try again
  const [shareSaving, setShareSaving] = useState(false)

  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    if (loadedFor.current === refItem.id) return // a renewed sign-in must not undo a choice not yet saved
    let active = true
    Promise.all([
      fetchExternalRefShares(refItem.id, accessToken),
      fetchShareableGroups(accessToken),
      fetchOrgSettings(accessToken),
    ])
      .then(([shares, available, org]) => {
        if (!active) return
        loadedFor.current = refItem.id
        setLoadError(null)
        setShared(shares)
        setLevel(shares.publicAccess ? 'public' : shares.organizationOnly ? 'org' : 'owner')
        setSelected(new Set(shares.groups.map((g) => g.group_id)))
        setGroups(available)
        setPublicEnabled(org.publicAnonAccessEnabled)
        setNonadminMayPublic(org.nonadminCanSharePublic)
        setNonadminMayTransfer(org.nonadminCanTransferOwnership)
      })
      .catch((e) => active && setLoadError(readFault(e)))
    return () => {
      active = false
    }
  }, [refItem.id, accessToken, attempt])

  const mayTogglePublic = isAdmin || nonadminMayPublic
  const canTransfer = isAdmin || nonadminMayTransfer

  function toggleGroup(id: string): void {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  async function saveDetails(): Promise<void> {
    setDetailsSaving(true)
    setDetailsError(null)
    try {
      // The reference as it stands now, not as the Catalog's list had it (externalRefEdit says why).
      const now = await fetchExternalRef(refItem.id, accessToken)
      const next = refEdit(opened, { title, description, url, where, color }, now, isVector)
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
        const probe = await probeExternalUrl(probeInput)
        if (probe.externalKind !== refItem.externalKind) {
          throw new Error(
            `That URL is a ${EXT_KIND_LABEL[probe.externalKind]}, but this reference is a ` +
              `${EXT_KIND_LABEL[refItem.externalKind]} — create a new reference for a different service kind.`,
          )
        }
        if (probe.geometryType) next.geometryType = probe.geometryType
      }
      const updated = await updateExternalRef(refItem.id, next, accessToken)
      onUpdated?.({ ...refItem, ...updated })
      onClose()
    } catch (e) {
      setDetailsError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e))
      setDetailsSaving(false)
    }
  }

  function showSharing(shares: StoredShares): void {
    setShared(shares)
    setLevel(tierOf(shares))
    setSelected(groupsOf(shares))
  }

  async function saveShares(): Promise<void> {
    if (shared === null) return
    setShareSaving(true)
    setShareError(null)
    try {
      const now = await fetchExternalRefShares(refItem.id, accessToken)
      if (sharingMoved(shared, level, selected, now)) {
        showSharing(now)
        onSharesChange?.(shareBadgeLevel(now))
        setShareError(SHARING_MOVED)
        setShareSaving(false)
        return
      }
      const updated = await setExternalRefShares(refItem.id, asShown(level, selected), accessToken)
      onSharesChange?.(shareBadgeLevel(updated))
      onClose()
    } catch (e) {
      setShareError(e instanceof ApiError ? e.message : String(e))
      setShareSaving(false)
    }
  }

  return (
    <div className="modal__backdrop" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label="Manage reference"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal__header">
          <h2 className="modal__title">Manage “{refItem.title}”</h2>
          <CloseButton onClick={onClose} />
        </div>

        <section className="modal__section">
          <p className="modal__section-title">Details</p>
          <p className="modal__muted">
            {EXT_KIND_LABEL[refItem.externalKind]} — a read-only pointer to a remote service.
            Fixing the URL here updates every map that references this item.
          </p>
          <input
            type="text"
            value={title}
            maxLength={80}
            onChange={(e) => setTitle(e.target.value)}
            aria-label="Reference title"
          />
          <textarea
            value={description}
            maxLength={2000}
            rows={2}
            placeholder="Description (optional)"
            onChange={(e) => setDescription(e.target.value)}
            aria-label="Description"
          />
          <input
            type="url"
            value={url}
            maxLength={2000}
            onChange={(e) => setUrl(e.target.value)}
            aria-label="Service URL"
          />
          {refItem.externalKind === 'arcgis-feature' && (
            <input
              type="text"
              value={where}
              maxLength={2000}
              placeholder="Filter (ArcGIS where-clause, optional)"
              onChange={(e) => setWhere(e.target.value)}
              aria-label="Where-clause filter"
            />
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
          {detailsError && <p className="modal__field-error">{detailsError}</p>}
          <div className="sign-form__actions">
            <button
              type="button"
              className="btn btn--sm"
              disabled={detailsSaving || !title.trim() || !url.trim()}
              onClick={() => void saveDetails()}
            >
              {detailsSaving ? 'Saving…' : 'Save details'}
            </button>
          </div>
        </section>

        <section className="modal__section">
          {/* No choices until the sharing has been read: shown without, they would be untrue. */}
          {groups === null ? (
            loadError !== null ? (
              <ReadFailed
                what="The sharing"
                why={loadError}
                onRetry={() => {
                  setLoadError(null)
                  setAttempt((n) => n + 1)
                }}
              />
            ) : (
              <p className="modal__muted">Loading sharing…</p>
            )
          ) : (
            <SharingSection
              itemNoun="reference"
              groups={groups}
              sharedWith={shared?.groups}
              busy={shareSaving}
              level={level}
              onLevelChange={setLevel}
              selected={selected}
              onToggleGroup={toggleGroup}
              publicEnabled={publicEnabled}
              mayTogglePublic={mayTogglePublic}
            />
          )}
          {shareError && <p className="modal__field-error">{shareError}</p>}
          <div className="sign-form__actions">
            <button type="button" className="btn btn--sm" onClick={onClose} disabled={shareSaving}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn--sm"
              onClick={() => void saveShares()}
              disabled={shareSaving || groups === null}
            >
              {shareSaving ? 'Saving…' : 'Save sharing'}
            </button>
          </div>
        </section>

        {canTransfer && (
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
        )}
      </div>
    </div>
  )
}
