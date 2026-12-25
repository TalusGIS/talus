import type { ReactNode } from 'react'
import { Pencil, Share2 } from 'lucide-react'

import type { ShareLevel } from '@/lib/api'

import { SHARE_LABEL } from './catalogFilters'
import { GlobeIcon, GroupIcon, OrgIcon, PersonIcon, PlugIcon } from './ItemTypeIcons'

/** Share level → glyph (Talus 36). Precedence is computed server-side (broadest tier wins), so this
 * is a straight 1:1 map: private→person, groups→people, org→building, public→globe. */
const SHARE_GLYPH: Record<ShareLevel, (p: { className?: string }) => ReactNode> = {
  owner: PersonIcon,
  groups: GroupIcon,
  organization: OrgIcon,
  public: GlobeIcon,
}

/** The at-a-glance share-status icon for a catalog row (Talus 36, replacing the text pill). The
 * glyph is decorative; the meaning rides on the labeled span (title tooltip + aria-label) so it's
 * legible on hover and to screen readers. Public is tinted amber (the notable state). */
export function ShareStatusIcon({ level }: { level: ShareLevel }) {
  const Glyph = SHARE_GLYPH[level]
  const label = SHARE_LABEL[level]
  return (
    <span
      className={`catalog__share-icon catalog__share-icon--${level}`}
      role="img"
      aria-label={`Sharing: ${label}`}
      title={label}
    >
      <Glyph />
    </span>
  )
}

const isShareLevel = (level: string | null | undefined): level is ShareLevel => level != null && level in SHARE_GLYPH

/** One catalog row — identical shape across every kind of item: a clickable body (type icon · name ·
 * share-status icon · owner · modified date) followed by the row's actions, as icon buttons.
 *
 * The Catalog's own lists give every row the same cluster (★ favorite · ⚙ Manage · 🗑 Delete) whatever
 * the caller may do (Talus 24, per parity): the handlers decide whether to act or explain via a notice,
 * and the server re-enforces every write. A list whose items have no stars, or are edited and shared
 * from their own screens, passes the actions it has (✎ Edit · Share · 🗑 Delete) and no others are
 * drawn. One component so every item type reads the same.
 *
 * `children` is for what belongs to the row and is not part of its line: a dialog it opened. */
export default function CatalogRow({
  icon,
  name,
  tag,
  shareLevel,
  owner,
  meta,
  noun,
  favorite,
  deleteProtected,
  onOpen,
  onToggleFavorite,
  onUseIn,
  onEdit,
  onShare,
  onManage,
  onDelete,
  children,
}: {
  icon: ReactNode
  name: string
  /** Optional small pill after the name — e.g. the Talus 38 "View" indicator for a view layer. */
  tag?: ReactNode
  /** How it is shared. A level this portal has no icon for draws none. */
  shareLevel?: string | null
  /** Owner display name for the at-a-glance Owner column (Talus 36); absent when no owner
   * resolves — the column is simply blank then. */
  owner?: string | null
  meta: string
  /** Singular noun for the action labels: 'layer' | 'map'. */
  noun: string
  favorite?: boolean
  /** When true, the delete action wears a padlock so protection reads at a glance (Talus 24 c4). */
  deleteProtected?: boolean
  onOpen: () => void
  /** The star. Left out for a kind of item that has none. */
  onToggleFavorite?: () => void
  /** Interop I-1: opens the "Use in…" connection assistant. Layer/table rows only — maps, rasters
   * and references have no OGC story yet, so those rows simply omit it. */
  onUseIn?: () => void
  /** Opens the item's own editor. */
  onEdit?: () => void
  /** Opens the item's sharing, where that is not behind Manage. */
  onShare?: () => void
  onManage?: () => void
  onDelete?: () => void
  children?: ReactNode
}) {
  return (
    <li className="catalog__row">
      <button className="catalog__item" onClick={onOpen}>
        {icon}
        {/* One line with the rest of the row on a wide screen; on a narrow one, a line of its own. */}
        <span className="catalog__title">
          <span className="catalog__name">{name}</span>
          {tag}
          {isShareLevel(shareLevel) && <ShareStatusIcon level={shareLevel} />}
        </span>
        <span className="catalog__meta">
          {owner && (
            <span className="catalog__owner" title={`Owned by: ${owner}`}>
              Owned by: {owner}
            </span>
          )}
          <span className="catalog__id">{meta}</span>
        </span>
      </button>
      {onToggleFavorite && (
        <button
          type="button"
          className={`iact cact${favorite ? ' is-fav' : ''}`}
          aria-pressed={favorite}
          aria-label={favorite ? 'Unfavorite' : 'Favorite'}
          title={favorite ? 'Remove from favorites' : 'Add to favorites'}
          onClick={onToggleFavorite}
        >
          <svg viewBox="0 0 24 24" fill={favorite ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            <path d="M12 2 15.09 8.26 22 9.27l-5 4.87 1.18 6.88L12 17.77 5.82 21l1.18-6.88-5-4.87 6.91-1.01L12 2Z" />
          </svg>
        </button>
      )}
      {onEdit && (
        <button type="button" className="iact cact" aria-label={`Edit ${noun}`} title={`Edit ${noun}`} onClick={onEdit}>
          <Pencil strokeWidth={1.8} aria-hidden="true" />
        </button>
      )}
      {onShare && (
        <button type="button" className="iact cact" aria-label={`Share ${noun}`} title={`Share ${noun}`} onClick={onShare}>
          <Share2 strokeWidth={1.8} aria-hidden="true" />
        </button>
      )}
      {onUseIn && (
        <button
          type="button"
          className="iact cact"
          aria-label={`Use this ${noun} in a desktop app or script`}
          title="Use in… (ArcGIS Pro, QGIS, scripts, download)"
          onClick={onUseIn}
        >
          <PlugIcon />
        </button>
      )}
      {onManage && (
        <button
          type="button"
          className="iact cact"
          aria-label={`Manage ${noun}`}
          title={`Manage ${noun}`}
          onClick={onManage}
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
          </svg>
        </button>
      )}
      {onDelete && (
        <button
          type="button"
          className="iact cact danger"
          aria-label={deleteProtected ? `Delete ${noun} (delete-protected)` : `Delete ${noun}`}
          title={
            deleteProtected
              ? onManage
                  ? `Delete protection is on — turn it off in Manage to delete this ${noun}`
                  : `Delete protection is on for this ${noun}`
              : `Delete ${noun}`
          }
          onClick={onDelete}
        >
          {deleteProtected ? (
            // Protected rows show a padlock instead of the trash (delete-protected reads at a glance).
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
              <rect x="3" y="11" width="18" height="11" rx="2" />
              <path d="M7 11V7a5 5 0 0 1 10 0v4" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
              <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
            </svg>
          )}
        </button>
      )}
      {children}
    </li>
  )
}

