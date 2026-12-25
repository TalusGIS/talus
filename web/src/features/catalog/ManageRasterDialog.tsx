import { useEffect, useRef, useState } from 'react'

import { ApiError, fetchRasterSettings, fetchRasterShares, setRasterSettings, setRasterShares } from '@/lib/api'
import type { RasterSummary, ShareLevel } from '@/lib/api'
import ReadFailed from '@/components/ReadFailed'

import { aboutShare } from './aboutShare'
import CurateSection from './CurateSection'
import DeleteProtectionToggle from './DeleteProtectionToggle'
import ManageAbout from './ManageAbout'
import ManageFrame from './ManageFrame'
import { sectionsFor, type ManageSectionId } from './manageSections'
import MetadataSection from './MetadataSection'
import SettingRow from './SettingRow'
import SharingPanel, { SharingUnread } from './SharingPanel'
import { shareBadgeLevel } from './SharingSection'
import TransferOwnershipSection from './TransferOwnershipSection'
import UsedInSection from './UsedInSection'
import { useSharing } from './useSharing'
import { readFault } from '@/lib/readFault'

/**
 * Manage dialog for a raster (V045+): the FULL four-tier sharing model (org/group/PUBLIC —
 * raster-public slice), metadata, Open Data curation, plus (V050) download governance and delete
 * protection, as the sections Sharing · Open Data · Metadata · Settings.
 */
export default function ManageRasterDialog({
  raster,
  accessToken,
  onSharesChange,
  onProtectionChange,
  onTransferred,
  onClose,
}: {
  raster: RasterSummary
  accessToken: string
  /** null: it changed, and how it stands now is not known. */
  onSharesChange?: (level: ShareLevel | null) => void
  onProtectionChange?: (value: boolean) => void
  onTransferred?: () => void
  onClose: () => void
}) {
  const sections = sectionsFor({ opendata: true, metadata: true })
  const [tab, setTab] = useState<ManageSectionId>('sharing')
  // Told to the row on every read too: after something done in Open Data, that read is the first full answer.
  const sharing = useSharing({
    id: raster.id,
    accessToken,
    read: fetchRasterShares,
    write: setRasterShares,
    onSharesChange,
    tellOnRead: true,
  })
  const { publicEnabled, canTransfer } = sharing
  // Download governance (V050): may /export (and WCS values) serve this raster? Immediate-save.
  const [downloadable, setDownloadable] = useState<boolean | null>(null)
  const [dlSaving, setDlSaving] = useState(false)
  const [dlError, setDlError] = useState<string | null>(null) // why the last change was refused
  const [dlReadError, setDlReadError] = useState<string | null>(null) // why the last read failed; cleared by the next good one
  const [dlAttempt, setDlAttempt] = useState(0) // raised by Try again
  // How Open Data left the raster, if something was done there in this sitting (null: not known).
  const [afterOpenData, setAfterOpenData] = useState<{ public: boolean } | null | undefined>(undefined)

  // Read by itself, not with the sharing: a fault in one must not hide the other.
  const downloadReadFor = useRef<string | null>(null)
  useEffect(() => {
    if (downloadReadFor.current === raster.id) return // a renewed sign-in need not ask again
    let active = true
    fetchRasterSettings(raster.id, accessToken)
      .then((settings) => {
        if (!active) return
        downloadReadFor.current = raster.id
        setDownloadable(settings.downloadable)
        setDlReadError(null)
      })
      .catch((e) => active && setDlReadError(readFault(e)))
    return () => {
      active = false
    }
  }, [raster.id, accessToken, dlAttempt])

  async function toggleDownloadable(next: boolean): Promise<void> {
    setDlSaving(true)
    setDlError(null)
    setDownloadable(next) // optimistic
    try {
      const saved = await setRasterSettings(raster.id, { downloadable: next }, accessToken)
      setDownloadable(saved.downloadable)
    } catch (e) {
      setDownloadable(!next) // revert
      setDlError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setDlSaving(false)
    }
  }

  return (
    <ManageFrame
      title={<>Manage “{raster.title}”</>}
      about={
        <ManageAbout
          kind="Raster"
          ownerName={raster.ownerName}
          sharedAs={aboutShare(sharing.shared ? shareBadgeLevel(sharing.shared) : null, afterOpenData, raster.shareLevel)}
        />
      }
      sections={sections}
      active={tab}
      onChange={setTab}
      onClose={onClose}
      busy={sharing.saving}
      dirty={sharing.dirty}
      onDiscard={sharing.reset}
    >
      {tab === 'sharing' && (
        <SharingPanel
          itemNoun="raster"
          sharing={sharing}
          onSave={() => void sharing.save()}
        />
      )}

      {/* Metadata — required before Open Data curation (T31 gate); type-generic editor. */}
      {tab === 'metadata' && (
        <MetadataSection
          itemType="raster"
          itemId={raster.id}
          accessToken={accessToken}
          // Gated on F6: with no public face there is no Open Data to publish to.
          onPublishToOpenData={publicEnabled ? () => setTab('opendata') : undefined}
        />
      )}

      {/* Open Data — the governed raster publish (raster-public slice). */}
      {tab === 'opendata' && sharing.groups === null && <SharingUnread sharing={sharing} />}
      {tab === 'opendata' && sharing.groups !== null && (
        <CurateSection
          layerId={raster.id}
          itemKind="raster"
          accessToken={accessToken}
          publicEnabled={publicEnabled}
          onGoToMetadata={() => setTab('metadata')}
          // what the Sharing tab holds is no longer so: publishing makes the item public
          onCuratedChange={(now) => {
            // the row's badge at once, as the dialog may be closed before the read below; not known: no badge, not the old one
            if (now === null || now.public) onSharesChange?.(now === null ? null : 'public')
            setAfterOpenData(now === null ? null : { public: now.public }) // for the line under the name, until the read below answers
            sharing.reread()
          }}
        />
      )}

      {tab === 'settings' && (
        <>
          {/* Until the setting is read there is no switch to draw. A read that failed says so in the
              row's place, with a way to ask again, in place of a "Loading…" that would never end. */}
          {downloadable === null && dlReadError !== null ? (
            <ReadFailed
              what="This raster’s download setting"
              why={dlReadError}
              onRetry={() => {
                setDlReadError(null)
                setDlAttempt((n) => n + 1)
              }}
            />
          ) : (
            <SettingRow
              name="Download and export"
              line="While off, this raster can be viewed on maps, but its pixels cannot be downloaded."
              more={
                <p className="modal__muted">
                  It can still be streamed as WMTS; it cannot be read as WCS values. For licensed imagery you may
                  display but not redistribute.
                </p>
              }
              checked={downloadable}
              disabled={dlSaving}
              onChange={(next) => void toggleDownloadable(next)}
              error={dlError}
            />
          )}

          <DeleteProtectionToggle
            itemType="raster"
            itemId={raster.id}
            itemNoun="raster"
            accessToken={accessToken}
            onChange={onProtectionChange}
          />

          {/* Where-used (decision-where-used.md §4.4) — maps referencing this raster. */}
          <UsedInSection kind="raster" itemId={raster.id} accessToken={accessToken} />

          {canTransfer && (
            <TransferOwnershipSection
              itemType="raster"
              itemId={raster.id}
              itemNoun="raster"
              currentOwnerId={raster.ownerId}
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
