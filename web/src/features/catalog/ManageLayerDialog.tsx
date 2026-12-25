import { useState } from 'react'

import { fetchLayerShares, setLayerShares } from '@/lib/api'
import type { MyLayer, ShareLevel, WebSource } from '@/lib/api'

import { aboutShare } from './aboutShare'
import AttachmentsToggle from './AttachmentsToggle'
import CreateViewSection from './CreateViewSection'
import CurateSection from './CurateSection'
import CustomFieldsSection from './CustomFieldsSection'
import DeleteProtectionToggle from './DeleteProtectionToggle'
import EditingToggle from './EditingToggle'
import ManageAbout from './ManageAbout'
import ManageFrame from './ManageFrame'
import { openOn, sectionsFor, type ManageSectionId } from './manageSections'
import MetadataSection from './MetadataSection'
import RelatesSection from './RelatesSection'
import SharingPanel, { SharingUnread } from './SharingPanel'
import { shareBadgeLevel } from './SharingSection'
import TransferOwnershipSection from './TransferOwnershipSection'
import UsedInSection from './UsedInSection'
import { UseInContent } from './UseInWizard'
import { useSharing } from './useSharing'

/**
 * Talus 25 — the "Manage" dialog for a catalog layer: Link · Sharing · Delete protection — now
 * identical in shape to ManageMapDialog (the deferred Talus 24 F3, shipped here). A layer
 * owner-or-admin shares the hosted layer to the whole org ("Organization Only"), to specific groups
 * they belong to, and/or to the public ("Public Access"); the catalog row's share-status badge
 * updates live via `onSharesChange`.
 *
 * This dialog is only opened for an owner-or-admin (CatalogView.openManageLayer gates on
 * `layer.canManage`; a non-manager gets a notice), so it assumes management is permitted — the server
 * re-enforces every write regardless. Unlike the map dialog there is **no** Review-sharing cascade: a
 * layer is a leaf (it references nothing), so making it public is a single direct action (decision §F2).
 * The Public tier shows only when the deployment enables it (`publicAnonAccessEnabled`, the F6 switch)
 * and is interactive only for admins or, by org policy, non-admins (`nonadminCanSharePublic`).
 */
export default function ManageLayerDialog({
  layer,
  accessToken,
  defaultTab,
  openImport,
  onProtectionChange,
  onSharesChange,
  onTransferred,
  onViewCreated,
  webSource,
  onOpenDataSources,
  onClose,
}: {
  layer: MyLayer
  accessToken: string
  /** The caller's own web source that keeps this layer up to date, when there is one: the Editing
   * section then says why editing cannot be turned on, and where the source is managed. */
  webSource?: WebSource | null
  /** Closes this dialog and shows the catalog's Data sources tab. */
  onOpenDataSources?: () => void
  /** Which section to open on (default 'sharing'). The create flow opens on 'fields' so a new layer lands
   * straight on schema setup. */
  defaultTab?: ManageSectionId
  /** When opening on the Fields tab, auto-expand the schema import panel (the create→import path). */
  openImport?: boolean
  onProtectionChange?: (value: boolean) => void
  /** null: it changed, and how it stands now is not known. */
  onSharesChange?: (level: ShareLevel | null) => void
  onTransferred?: () => void
  /** Talus 38 — a view was authored from this layer in the Views tab; refresh the catalog so the new
   * view row appears (the dialog stays open). */
  onViewCreated?: () => void
  onClose: () => void
}) {
  const name = layer.displayName ?? layer.id
  // Owner-defined custom fields apply only to claimed publisher slots (assets.tal_<8hex>); view
  // layers can't carry them (their schema derives from the source slot). The API re-enforces (slot regex).
  const isSlot = /^tal_[0-9a-f]{8}$/.test(layer.id)
  // Relates originate from SPATIAL layers only (v1 one-way, layer → table); tables and views
  // (which carry no geomType) don't get the tab. The API re-enforces the same rule.
  const isSpatial = layer.geomType === 'point' || layer.geomType === 'line' || layer.geomType === 'polygon'
  // Deep-link to the layer's Data view (the layer analog of the map's /map/:id link).
  const layerUrl = `${window.location.origin}/catalog/${layer.id}`

  // The sharing is told to the row on every read too: after something done in Open Data, that read is
  // the first full answer.
  const sharing = useSharing({
    id: layer.id,
    accessToken,
    read: fetchLayerShares,
    write: setLayerShares,
    onSharesChange,
    tellOnRead: true,
  })
  const { shared, publicEnabled, canTransfer } = sharing

  // Views is hidden when the layer is itself a view (no view of a view); Fields and Relates as above.
  const isView = layer.renderMode === 'features'
  const sections = sectionsFor({
    opendata: true,
    metadata: true,
    fields: isSlot,
    relates: isSpatial,
    views: !isView,
    usein: true,
  })
  // The dialog mounts fresh per open (CatalogView renders it only while a layer is selected), so the
  // initial value honors defaultTab without needing to react to later prop changes.
  const [tab, setTab] = useState<ManageSectionId>(() => openOn(sections, defaultTab))

  // How Open Data left the layer, if something was done there in this sitting (null: not known).
  const [afterOpenData, setAfterOpenData] = useState<{ public: boolean } | null | undefined>(undefined)

  // The line under the name. The sharing is the row's own until this dialog has read it, then what it read;
  // while it is read again after something done in Open Data, what Open Data left.
  const kind = isView
    ? 'View'
    : layer.geomType === 'none'
      ? 'Table'
      : layer.geomType === 'point'
        ? 'Point layer'
        : layer.geomType === 'line'
          ? 'Line layer'
          : layer.geomType === 'polygon'
            ? 'Polygon layer'
            : 'Layer'
  const about = (
    <ManageAbout
      kind={kind}
      mine={layer.owner}
      ownerName={layer.ownerName}
      sharedAs={aboutShare(shared ? shareBadgeLevel(shared) : null, afterOpenData, layer.shareLevel)}
    >
      {/* Geometry kept exactly in the layer's own coordinate system, with no datum round trip. */}
      {layer.nativeStorage && (
        <span title="Geometry is stored exactly in this projected coordinate system, for survey-grade accuracy.">
          Stored in EPSG:{layer.workingSrid}
        </span>
      )}
    </ManageAbout>
  )

  return (
    <ManageFrame
      title={<>Manage “{name}”</>}
      about={about}
      sections={sections}
      active={tab}
      onChange={setTab}
      onClose={onClose}
      busy={sharing.saving}
      dirty={sharing.dirty}
      onDiscard={sharing.reset}
    >
      {/* A layer is a leaf: making it public is one act, with nothing to review after it. */}
      {tab === 'sharing' && (
        <SharingPanel
          itemNoun="layer"
          sharing={sharing}
          link={layerUrl}
          onSave={() => void sharing.save()}
        />
      )}

      {/* Metadata — ISO-cored required-core editor; its own fetch/PUT (Talus 31). */}
      {tab === 'metadata' && (
        <MetadataSection
          itemType="layer"
          itemId={layer.id}
          accessToken={accessToken}
          // Gated on F6: with no public face there is no Open Data to publish to.
          onPublishToOpenData={publicEnabled ? () => setTab('opendata') : undefined}
        />
      )}

      {/* Fields — define owner-defined custom attribute fields for this slot layer; own fetch/CRUD. */}
      {tab === 'fields' && (
        <CustomFieldsSection layer={layer} accessToken={accessToken} openImport={openImport} />
      )}

      {/* Relates — connect this layer to a table on a key (decision-relates-and-join-views.md
          PR A); navigation metadata only, surfaced in the record-detail drawer. */}
      {tab === 'relates' && <RelatesSection layer={layer} accessToken={accessToken} />}

      {/* Views — author a sanitized lens of this layer; its own fetch/POST (Talus 38). */}
      {tab === 'views' && (
        <CreateViewSection
          source={layer}
          accessToken={accessToken}
          onCreated={() => onViewCreated?.()}
        />
      )}

      {/* Open Data — the governed curate/publish control; its own fetch/POST (Talus 33). The
          metadata-incomplete path jumps to the Metadata tab above. */}
      {tab === 'opendata' && sharing.groups === null && <SharingUnread sharing={sharing} />}
      {tab === 'opendata' && sharing.groups !== null && (
        <CurateSection
          layerId={layer.id}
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

      {/* Use in… — the desktop/script connection assistant (Interop I-1); shared with the
          catalog-row wizard entry point. */}
      {tab === 'usein' && (
        <UseInContent layer={layer} accessToken={accessToken} isTable={layer.geomType === 'none'} />
      )}

      {tab === 'settings' && (
        <>
          {/* Delete protection — independent of sharing; toggles immediately (own PUT). */}
          <DeleteProtectionToggle
            itemType="layer"
            itemId={layer.id}
            itemNoun="layer"
            accessToken={accessToken}
            onChange={onProtectionChange}
          />

          {/* Editing — the owner-controlled read-only switch (decision-editing-toggle.md); own PUT. When
              off, editors lose affordances + writes 403, while admins still edit via the existing notice. */}
          <EditingToggle
            layerId={layer.id}
            accessToken={accessToken}
            note={webSource ? (
              <>
                This layer is kept up to date from {webSource.host}, so it cannot be edited in Talus.{' '}
                {onOpenDataSources ? (
                  <button type="button" className="import-dlg__link" onClick={onOpenDataSources}>Open Data sources</button>
                ) : 'Open Catalog → Data sources'}{' '}
                to change its schedule or detach it.
              </>
            ) : undefined}
          />

          {/* Attachments — the owner-controlled "allow attachments" switch (decision-attachments.md A-1);
              own PUT. Default off (opt-in); a HARD gate — attachment uploads 403 while off, no admin override. */}
          <AttachmentsToggle layerId={layer.id} accessToken={accessToken} />

          {/* Where-used (decision-where-used.md §4.4) — what depends on this layer, beside the
              delete-protection it motivates. Viewer-filtered server-side; disclaimer inside. */}
          <UsedInSection kind="layer" itemId={layer.id} accessToken={accessToken} />

          {canTransfer && (
            <TransferOwnershipSection
              itemType="layer"
              itemId={layer.id}
              itemNoun="layer"
              currentOwnerId={layer.ownerId}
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
