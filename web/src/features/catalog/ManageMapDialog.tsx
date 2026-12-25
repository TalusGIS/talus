import { useState } from 'react'

import {
  ApiError,
  fetchWebMapPublicLayerReview,
  fetchWebMapShares,
  setLayerPublicShare,
  setRasterPublicShare,
  setWebMapShares,
} from '@/lib/api'
import type {
  PublicLayerReviewItem,
  PublicRasterReviewItem,
  ShareLevel,
  WebMapSummary,
} from '@/lib/api'
import { copyToClipboard } from '@/lib/clipboard'
import { useIsPublisher } from '@/lib/auth/roles'

import DeleteProtectionToggle from './DeleteProtectionToggle'
import MakeFieldProjectSection from './MakeFieldProjectSection'
import ManageAbout from './ManageAbout'
import ManageFrame from './ManageFrame'
import { sectionsFor, type ManageSectionId } from './manageSections'
import MetadataSection from './MetadataSection'
import SharingPanel from './SharingPanel'
import { shareBadgeLevel } from './SharingSection'
import TransferOwnershipSection from './TransferOwnershipSection'
import { useSharing } from './useSharing'
import { DialogActions, DialogError } from '@/components/Dialog'

/**
 * Talus 21 + 23 + 24 — the "Manage" dialog for a saved web map: Link · Sharing · Delete protection
 * (Talus 24 F2 consolidates an owner's controls into one surface). Sharing audiences: "Organization
 * Only" (everyone signed in to the org), specific groups the caller is a member of, and (Talus 23)
 * "Public Access" — anonymous, public-internet visitors.
 *
 * The Public Access tier is shown only when the deployment enables public access
 * (`publicAnonAccessEnabled`, the F6 switch) and is interactive only when the caller may use it
 * (admins always; non-admin owners only when `nonadminCanSharePublic` is on). The server is the
 * authority on all of this — the dialog is a faithful mirror, not the gate.
 *
 * Sharing has two states:
 *  - "share": the link and who can see the map.
 *  - "review" (the AGO Review-sharing cascade, c3b): if the saved map is public but some of its
 *    layers are NOT public, the map renders blank for the public — so we prompt to publish those
 *    layers too. Layers the caller can't manage (e.g. ownerless system layers, for a non-admin)
 *    are listed as needing an administrator. Each layer is published independently (F5).
 */
export default function ManageMapDialog({
  map,
  accessToken,
  onProtectionChange,
  onSharesChange,
  onItemPublic,
  onTransferred,
  onFieldProjectGenerated,
  onClose,
}: {
  map: WebMapSummary
  accessToken: string
  onProtectionChange?: (value: boolean) => void
  onSharesChange?: (level: ShareLevel) => void
  /** A layer or raster of the map was made public from the review step, so its own row's badge can follow. */
  onItemPublic?: (kind: 'layer' | 'raster', id: string) => void
  onTransferred?: () => void
  onFieldProjectGenerated?: () => void
  onClose: () => void
}) {
  const isPublisher = useIsPublisher()
  const sharing = useSharing({ id: map.id, accessToken, read: fetchWebMapShares, write: setWebMapShares, onSharesChange })
  const { level, publicEnabled, canTransfer } = sharing
  const setError = sharing.setError
  const [embedCopied, setEmbedCopied] = useState(false) // embed-snippet copy flash (decision-map-embed.md F5)

  // Review phase (the make-public cascade). Rasters joined the review (raster-public slice);
  // the checked set keys raster ids with a 'raster:' prefix so one set serves both lists.
  const [phase, setPhase] = useState<'share' | 'review'>('share')
  const [reviewLayers, setReviewLayers] = useState<PublicLayerReviewItem[]>([])
  const [reviewRasters, setReviewRasters] = useState<PublicRasterReviewItem[]>([])
  const [reviewChecked, setReviewChecked] = useState<Set<string>>(new Set())
  const [publishing, setPublishing] = useState(false)
  const sections = sectionsFor({ metadata: true })
  const [tab, setTab] = useState<ManageSectionId>('sharing')

  // A direct deep-link to open this map in the portal (respects the recipient's access — they open
  // it only if it's shared to them or public). Lets an owner drop the link into Teams/email.
  const mapUrl = `${window.location.origin}/map/${map.id}`
  function toggleReview(id: string): void {
    setReviewChecked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  async function save(): Promise<void> {
    await sharing.save(async (_stored, tier) => {
      // Cascade: a public map whose layers aren't public renders blank for the public. Always
      // prompt when public + any non-public layer (decision §F3b — surface the gap every time).
      if (tier !== 'public') return
      try {
        const review = await fetchWebMapPublicLayerReview(map.id, accessToken)
        const nonPublic = review.layers.filter((l) => !l.isPublic)
        const nonPublicRasters = review.rasters.filter((r) => !r.isPublic)
        if (nonPublic.length > 0 || nonPublicRasters.length > 0) {
          setReviewLayers(nonPublic)
          setReviewRasters(nonPublicRasters)
          setReviewChecked(new Set([
            ...nonPublic.filter((l) => l.canManage).map((l) => l.layerId),
            ...nonPublicRasters.filter((r) => r.canManage).map((r) => `raster:${r.rasterId}`),
          ]))
          setPhase('review')
        }
      } catch {
        // The map IS saved and public; the review is a help, and failing to offer it is not a fault to tell.
      }
    })
  }

  /** The review is over: back to the sharing, which is as it was saved. */
  function endReview(): void {
    setPublishing(false)
    // What a layer in the review was refused was about that layer; it is not said under the map's
    // own sharing, which was saved.
    setError(null)
    setPhase('share')
  }

  async function updateLayerSharing(): Promise<void> {
    setPublishing(true)
    setError(null)
    const done = new Set<string>()
    try {
      for (const key of reviewChecked) {
        if (key.startsWith('raster:')) {
          const id = key.slice('raster:'.length)
          await setRasterPublicShare(id, true, accessToken)
          onItemPublic?.('raster', id)
        } else {
          await setLayerPublicShare(key, true, accessToken)
          onItemPublic?.('layer', key)
        }
        done.add(key)
      }
      endReview()
    } catch (e) {
      // The ones before it are public now, and so is the one that failed if only its answer was lost. Read which
      // are, so that none of them stays listed as not. If that fails too, the ones before it are known all the same.
      try {
        const now = await fetchWebMapPublicLayerReview(map.id, accessToken)
        for (const { layerId } of now.layers.filter((l) => l.isPublic)) {
          onItemPublic?.('layer', layerId)
          done.add(layerId)
        }
        for (const { rasterId } of now.rasters.filter((r) => r.isPublic)) {
          onItemPublic?.('raster', rasterId)
          done.add(`raster:${rasterId}`)
        }
      } catch {
        /* the failure below is the one to tell */
      }
      if ([...reviewChecked].every((key) => done.has(key))) return endReview() // all of it is done
      setReviewLayers((prev) => prev.filter((l) => !done.has(l.layerId)))
      setReviewRasters((prev) => prev.filter((r) => !done.has(`raster:${r.rasterId}`)))
      setReviewChecked((prev) => new Set([...prev].filter((key) => !done.has(key))))
      setError(e instanceof ApiError ? e.message : String(e))
      setPublishing(false)
    }
  }

  const updatable = reviewLayers.filter((l) => l.canManage)
  const needsAdmin = reviewLayers.filter((l) => !l.canManage)
  const updatableRasters = reviewRasters.filter((r) => r.canManage)
  const needsAdminRasters = reviewRasters.filter((r) => !r.canManage)

  const embed = `<iframe src="${window.location.origin}/embed/map/${map.id}" width="800" height="500" style="border:0" loading="lazy" allowfullscreen></iframe>`

  return (
    <ManageFrame
      title={<>Manage “{map.title}”</>}
      about={
        <ManageAbout
          kind="Map"
          ownerName={map.ownerName}
          sharedAs={sharing.shared ? shareBadgeLevel(sharing.shared) : (map.shareLevel ?? null)}
        />
      }
      sections={sections}
      active={tab}
      onChange={setTab}
      onClose={onClose}
      busy={sharing.saving || publishing}
      dirty={sharing.dirty}
      onDiscard={sharing.reset}
    >
      {tab === 'sharing' && phase === 'share' && (
        <SharingPanel itemNoun="map" sharing={sharing} link={mapUrl} onSave={() => void save()}>
          {/* Embed snippet (decision-map-embed.md F5): shown only at the Public tier. The
              map's PUBLIC STATE is the whole gate — flipping it private kills every embed.
              No tokens, no options; the /embed route is the chrome-less frameable viewer. */}
          {level === 'public' && publicEnabled && (
            <div className="modal__field" style={{ marginTop: '0.6rem' }}>
              <span className="modal__label">Embed on another website</span>
              <textarea
                className="sign-form__input"
                readOnly
                rows={3}
                style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: '0.75rem' }}
                value={embed}
                onFocus={(e) => e.currentTarget.select()}
              />
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => {
                    void copyToClipboard(embed).then((ok) => {
                      setEmbedCopied(ok)
                      window.setTimeout(() => setEmbedCopied(false), 2000)
                    })
                  }}
                >
                  Copy embed code
                </button>
                {embedCopied && <span className="modal__muted">Copied ✓</span>}
              </div>
              <p className="modal__muted">
                Anyone can view this map while it is shared publicly (save sharing first if
                you just changed it).
              </p>
            </div>
          )}
        </SharingPanel>
      )}

      {/* The map is public and saved; what it shows may not be. Drawn here, in this component, so that
          the list of what is left is one with the state that keeps it. */}
      {tab === 'sharing' && phase === 'review' && (
        <>
          <section className="modal__section">
            <p className="modal__section-title">Review sharing</p>
            <p className="share-dialog__hint">
              “{map.title}” is now public, but these items aren’t — they won’t be visible to the
              public until they’re shared publicly too.
            </p>

            {(updatable.length > 0 || updatableRasters.length > 0) && (
              <>
                <p className="modal__section-title share-dialog__groups-title">Make these public too</p>
                {updatable.map((l) => (
                  <label key={l.layerId} className="share-dialog__row">
                    <input
                      type="checkbox"
                      checked={reviewChecked.has(l.layerId)}
                      onChange={() => toggleReview(l.layerId)}
                    />
                    <span className="share-dialog__text">
                      <span className="share-dialog__name">{l.title}</span>
                    </span>
                  </label>
                ))}
                {updatableRasters.map((r) => (
                  <label key={r.rasterId} className="share-dialog__row">
                    <input
                      type="checkbox"
                      checked={reviewChecked.has(`raster:${r.rasterId}`)}
                      onChange={() => toggleReview(`raster:${r.rasterId}`)}
                    />
                    <span className="share-dialog__text">
                      <span className="share-dialog__name">{r.title}</span>
                      <span className="share-dialog__hint">Raster</span>
                    </span>
                  </label>
                ))}
              </>
            )}

            {(needsAdmin.length > 0 || needsAdminRasters.length > 0) && (
              <>
                <p className="modal__section-title share-dialog__groups-title">Needs an administrator</p>
                {needsAdmin.map((l) => (
                  <div key={l.layerId} className="share-dialog__row share-dialog__row--disabled">
                    <span className="share-dialog__text">
                      <span className="share-dialog__name">{l.title}</span>
                      <span className="share-dialog__hint">
                        You can’t make this layer public — ask an administrator.
                      </span>
                    </span>
                  </div>
                ))}
                {needsAdminRasters.map((r) => (
                  <div key={r.rasterId} className="share-dialog__row share-dialog__row--disabled">
                    <span className="share-dialog__text">
                      <span className="share-dialog__name">{r.title}</span>
                      <span className="share-dialog__hint">
                        You can’t make this raster public — ask an administrator.
                      </span>
                    </span>
                  </div>
                ))}
              </>
            )}
            <DialogError>{sharing.error}</DialogError>
          </section>

          <DialogActions>
            <button type="button" className="btn" onClick={endReview} disabled={publishing}>
              Don’t update sharing
            </button>
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => void updateLayerSharing()}
              disabled={publishing || reviewChecked.size === 0}
            >
              {publishing ? 'Updating…' : 'Update sharing'}
            </button>
          </DialogActions>
        </>
      )}

      {/* Metadata — ISO-cored required-core editor; its own fetch/PUT (Talus 31). */}
      {tab === 'metadata' && <MetadataSection itemType="web_map" itemId={map.id} accessToken={accessToken} />}

      {tab === 'settings' && (
        <>
          {/* Make field project (decision-generate-field-project.md F5) — publisher-gated;
              the server re-enforces (_require_publisher), this is UI gating only. */}
          {isPublisher && (
            <MakeFieldProjectSection map={map} accessToken={accessToken} onGenerated={onFieldProjectGenerated} />
          )}

          {/* Delete protection — independent of sharing; toggles immediately (own PUT). */}
          <DeleteProtectionToggle
            itemType="web_map"
            itemId={map.id}
            itemNoun="map"
            accessToken={accessToken}
            onChange={onProtectionChange}
          />

          {canTransfer && (
            <TransferOwnershipSection
              itemType="web_map"
              itemId={map.id}
              itemNoun="map"
              currentOwnerId={map.ownerId}
              accessToken={accessToken}
              onTransferred={() => {
                onTransferred?.()
                onClose()
              }}
            />
          )}
        </>
      )}
    </ManageFrame>
  )
}
