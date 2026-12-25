import { useState, type ReactNode } from 'react'

import { DialogActions, DialogError } from '@/components/Dialog'
import ReadFailed from '@/components/ReadFailed'
import { copyToClipboard } from '@/lib/clipboard'

import { Saved } from './ManageFrame'
import SharingSection from './SharingSection'
import type { Sharing } from './useSharing'

type ItemNoun = 'map' | 'layer' | 'raster' | 'reference' | 'field project'

/** What stands in the place of the sharing, and of whatever rests on it, until it has been read. */
export function SharingUnread({ sharing }: { sharing: Sharing }) {
  return sharing.loadError !== null ? (
    <ReadFailed what="The sharing" why={sharing.loadError} onRetry={sharing.retry} />
  ) : (
    <p className="modal__muted">Loading sharing…</p>
  )
}

/**
 * Manage's Sharing section, the same for every kind of item: the link to give to the people it is
 * shared with, who can see it, and Save in the dialog's footer.
 *
 * It draws what `useSharing` holds and changes nothing itself; `onSave` is the owner's, which knows
 * what follows a save for this kind of item.
 */
export default function SharingPanel({
  itemNoun,
  sharing,
  link,
  onSave,
  children,
}: {
  itemNoun: ItemNoun
  sharing: Sharing
  /** The item's own address in the portal, for the kinds that have one. */
  link?: string
  onSave: () => void
  /** Anything more this kind of item shows with its sharing (a map's embed code). */
  children?: ReactNode
}) {
  const [copied, setCopied] = useState(false)

  async function copyLink(): Promise<void> {
    // Only say "Copied" when it was: on a plain http address the browser's clipboard may refuse.
    if (link && (await copyToClipboard(link))) {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    }
  }

  return (
    <>
      <section className="modal__section">
        {link && (
          <div className="share-dialog__link">
            <label className="share-dialog__link-label" htmlFor="manage-link">
              Link to this {itemNoun}
            </label>
            <div className="share-dialog__link-row">
              <input
                id="manage-link"
                className="share-dialog__link-input"
                type="text"
                readOnly
                value={link}
                onFocus={(e) => e.currentTarget.select()}
              />
              <button type="button" className="btn btn--sm" onClick={() => void copyLink()}>
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}

        {/* No choices until the sharing has been read: shown without, they would be untrue. */}
        {sharing.groups === null || sharing.shared === null ? (
          <SharingUnread sharing={sharing} />
        ) : (
          <SharingSection
            itemNoun={itemNoun}
            groups={sharing.groups}
            sharedWith={sharing.shared.groups}
            busy={sharing.saving}
            level={sharing.level}
            onLevelChange={sharing.setLevel}
            selected={sharing.selected}
            onToggleGroup={sharing.toggleGroup}
            publicEnabled={sharing.publicEnabled}
            mayTogglePublic={sharing.mayTogglePublic}
          />
        )}
        {children}
        <DialogError>{sharing.error}</DialogError>
      </section>

      <DialogActions>
        {sharing.saved && <Saved />}
        <button type="button" className="btn btn--primary" onClick={onSave} disabled={sharing.saving || !sharing.ready}>
          {sharing.saving ? 'Saving…' : 'Save'}
        </button>
      </DialogActions>
    </>
  )
}
