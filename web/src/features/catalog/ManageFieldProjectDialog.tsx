import { type ChangeEvent, useState } from 'react'

import {
  ApiError,
  fetchFieldProjectShares,
  patchFieldProject,
  regenerateFieldProject,
  replaceFieldProject,
  setFieldProjectShares,
} from '@/lib/api'
import type { FieldProjectSummary, ShareLevel } from '@/lib/api'

import DeleteProtectionToggle from './DeleteProtectionToggle'
import ManageAbout from './ManageAbout'
import ManageFrame, { Saved } from './ManageFrame'
import { sectionsFor, type ManageSectionId } from './manageSections'
import SharingPanel from './SharingPanel'
import { shareBadgeLevel } from './SharingSection'
import TransferOwnershipSection from './TransferOwnershipSection'
import { useSharing } from './useSharing'
import { DialogActions, DialogError } from '@/components/Dialog'
import FilePicker from '@/components/FilePicker'
import Fold from '@/components/Fold'

/**
 * Manage dialog for a field project (V085, decision-field-projects.md). No Metadata or Open Data
 * for this type in v1. Its sections: Sharing (org/groups — NO public tier: the artifact may embed
 * access credentials and the server refuses publicAccess), Details (rename/describe), Project file
 * (regenerate, and the F4 replace-in-place update path), Settings (delete protection, transfer).
 */
export default function ManageFieldProjectDialog({
  project,
  accessToken,
  onSharesChange,
  onProtectionChange,
  onChanged,
  onTransferred,
  onClose,
}: {
  project: FieldProjectSummary
  accessToken: string
  onSharesChange?: (level: ShareLevel) => void
  onProtectionChange?: (value: boolean) => void
  /** Details saved or artifact replaced — parent refetches the list. */
  onChanged?: () => void
  onTransferred?: () => void
  onClose: () => void
}) {
  const [title, setTitle] = useState(project.title)
  const [description, setDescription] = useState(project.description ?? '')
  const [saved, setSaved] = useState({ title, description }) // as opened, then as last saved here
  const [detailsSaving, setDetailsSaving] = useState(false)
  const [detailsError, setDetailsError] = useState<string | null>(null)
  const [detailsSaved, setDetailsSaved] = useState(false)
  const detailsDirty = title.trim() !== saved.title.trim() || description.trim() !== saved.description.trim()

  const [replaceFile, setReplaceFile] = useState<File | null>(null)
  const [replaceBusy, setReplaceBusy] = useState(false)
  const [replaceError, setReplaceError] = useState<string | null>(null)
  const [replaceDone, setReplaceDone] = useState(false)

  const [regenBusy, setRegenBusy] = useState(false)
  const [regenError, setRegenError] = useState<string | null>(null)
  const [regenDone, setRegenDone] = useState(false)

  const sharing = useSharing({
    id: project.id,
    accessToken,
    read: fetchFieldProjectShares,
    write: setFieldProjectShares,
    onSharesChange,
    noPublic: true, // the artifact may embed access credentials (F3)
  })
  const sections = sectionsFor({ details: true, file: true })
  const [tab, setTab] = useState<ManageSectionId>('sharing')

  async function saveDetails(): Promise<void> {
    // Only what was changed here: the list this was opened from may be older than somebody else's change.
    const patch = {
      ...(title.trim() !== saved.title.trim() ? { title: title.trim() } : {}),
      ...(description.trim() !== saved.description.trim() ? { description: description.trim() } : {}),
    }
    if (Object.keys(patch).length === 0) return
    setDetailsSaving(true)
    setDetailsError(null)
    try {
      await patchFieldProject(project.id, patch, accessToken)
      setSaved({ title, description })
      setDetailsSaved(true)
      onChanged?.()
    } catch (e) {
      setDetailsError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setDetailsSaving(false)
    }
  }

  function onPickReplacement(e: ChangeEvent<HTMLInputElement>): void {
    setReplaceFile(e.target.files?.[0] ?? null)
    setReplaceDone(false)
    setReplaceError(null)
  }

  async function replaceArtifact(): Promise<void> {
    if (!replaceFile) return
    setReplaceBusy(true)
    setReplaceError(null)
    try {
      await replaceFieldProject(project.id, replaceFile, accessToken)
      setReplaceDone(true)
      setReplaceFile(null)
      onChanged?.()
    } catch (e) {
      setReplaceError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setReplaceBusy(false)
    }
  }

  async function regenerate(): Promise<void> {
    setRegenBusy(true)
    setRegenError(null)
    setRegenDone(false)
    try {
      await regenerateFieldProject(project.id, accessToken)
      setRegenDone(true)
      onChanged?.()
    } catch (e) {
      setRegenError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setRegenBusy(false)
    }
  }

  return (
    <ManageFrame
      // The name as last saved here: what this was opened with is older once a rename is saved.
      title={<>Manage “{saved.title.trim()}”</>}
      about={
        <ManageAbout
          kind="Field project"
          ownerName={project.ownerName}
          sharedAs={sharing.shared ? shareBadgeLevel(sharing.shared) : (project.shareLevel ?? null)}
        />
      }
      sections={sections}
      active={tab}
      onChange={setTab}
      onClose={onClose}
      busy={sharing.saving || detailsSaving || replaceBusy || regenBusy}
      // A file chosen and not yet sent is something to lose as well.
      dirty={sharing.dirty || detailsDirty || replaceFile !== null}
      onDiscard={() => {
        sharing.reset()
        setTitle(saved.title)
        setDescription(saved.description)
        setDetailsError(null)
        setReplaceFile(null)
      }}
    >
      {tab === 'sharing' && (
        <SharingPanel
          itemNoun="field project"
          sharing={sharing}
          onSave={() => void sharing.save()}
        />
      )}

      {tab === 'details' && (
        <section className="modal__section">
          {project.sourceWebMapId ? (
            <Fold lead="Generated from a web map: the map is the source of truth.">
              <p className="modal__muted">
                When the map changes, use Regenerate under Project file (Talus never edits the .qgz; it
                recompiles it). Renaming does not change the served file.
              </p>
            </Fold>
          ) : (
            <Fold lead="A stored .qgz served to QField’s Import URL.">
              <p className="modal__muted">
                Talus never opens or edits it — replace the file under Project file to publish an update.
                Renaming does not change the served file.
              </p>
            </Fold>
          )}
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
          <DialogError>{detailsError}</DialogError>
          <DialogActions>
            {detailsSaved && !detailsDirty && <Saved />}
            <button
              type="button"
              className="btn btn--primary"
              disabled={detailsSaving || !title.trim()}
              onClick={() => void saveDetails()}
            >
              {detailsSaving ? 'Saving…' : 'Save details'}
            </button>
          </DialogActions>
        </section>
      )}

      {tab === 'file' && (
        <>
          {project.sourceWebMapId && (
            <section className="modal__section">
              <p className="modal__section-title">Regenerate from the web map</p>
              <Fold lead="Recompiles this project from the source map as it is now.">
                <p className="modal__muted">
                  New layers, colors and extent ride in; the embedded access token is reused, so
                  already-imported copies keep working. Crews still delete the old copy on the phone and
                  re-import to get the new version. It can be regenerated only while the person who generated
                  it owns it.
                </p>
              </Fold>
              {regenDone && <p className="modal__muted">Regenerated — crews get the new file on next import.</p>}
              {regenError && <p className="modal__field-error">{regenError}</p>}
              <div className="sign-form__actions">
                <button type="button" className="btn btn--sm" disabled={regenBusy} onClick={() => void regenerate()}>
                  {regenBusy ? 'Regenerating…' : 'Regenerate'}
                </button>
              </div>
            </section>
          )}

          <section className="modal__section">
            <p className="modal__section-title">Replace project file</p>
            <Fold lead="Uploads a new .qgz in place; the Import URL stays the same.">
              <p className="modal__muted">
                Crews pick up the new version on their next import. Remind them to delete the old copy on
                the phone first, or the import lands as a duplicate.
              </p>
            </Fold>
            <FilePicker accept=".qgz" onChange={onPickReplacement} ariaLabel="replacement field project file" />
            {replaceDone && <p className="modal__muted">Replaced — crews get the new file on next import.</p>}
            {replaceError && <p className="modal__field-error">{replaceError}</p>}
            <div className="sign-form__actions">
              <button
                type="button"
                className="btn btn--sm"
                disabled={replaceBusy || replaceFile === null}
                onClick={() => void replaceArtifact()}
              >
                {replaceBusy ? 'Uploading…' : 'Replace'}
              </button>
            </div>
          </section>
        </>
      )}

      {tab === 'settings' && (
        <>
          <DeleteProtectionToggle
            itemType="field_project"
            itemId={project.id}
            itemNoun="field project"
            accessToken={accessToken}
            onChange={onProtectionChange}
          />

          {sharing.canTransfer && (
            <TransferOwnershipSection
              itemType="field_project"
              itemId={project.id}
              itemNoun="field project"
              currentOwnerId={project.ownerId}
              accessToken={accessToken}
              alsoSay={
                project.sourceWebMapId
                  ? () =>
                      'It signs its crews in as whoever generated it, so it can be regenerated only while that person owns it. For anybody else, a new one is generated from its map and crews get the new file.'
                  : undefined
              }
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
