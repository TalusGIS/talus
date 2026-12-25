import type { ReactNode } from 'react'
import { ArrowDown, ArrowUp, Star } from 'lucide-react'

import { SCOPES, type Scope, type ShareFilter } from './catalogFilters'

/**
 * The bar above every list of the Catalog, the same on every tab. Two rows, so that nothing wraps:
 * the name search at the left of the first with the tab's actions at its right, the one filled button
 * last; the filters on the second (whose items, a star, how it is shared, newest or oldest first).
 *
 * `actions` is what this tab can make or bring in, for a person who may. A tab with nothing to make
 * passes none and the search simply has the row to itself.
 *
 * The star filter is left out where the list has no stars (`onFavoritesOnly` not given).
 */
export default function CatalogToolbar({
  search,
  onSearch,
  scope,
  onScope,
  scopeLabel,
  favoritesOnly = false,
  onFavoritesOnly,
  shareFilter,
  onShareFilter,
  sortDesc,
  onSortDesc,
  actions,
}: {
  search: string
  onSearch: (text: string) => void
  scope: Scope
  onScope: (scope: Scope) => void
  /** What the scope buttons are a group of, for a screen reader ("Map scope"). */
  scopeLabel: string
  favoritesOnly?: boolean
  onFavoritesOnly?: (on: boolean) => void
  shareFilter: ShareFilter
  onShareFilter: (filter: ShareFilter) => void
  sortDesc: boolean
  onSortDesc: (desc: boolean) => void
  actions?: ReactNode
}) {
  return (
    <div className="catalog__toolbar">
      <div className="catalog__toolbar-top">
        <input
          className="catalog__search"
          type="search"
          placeholder="Search by name…"
          value={search}
          onChange={(e) => onSearch(e.target.value)}
          aria-label="Search catalog items by name"
        />
        {actions != null && actions !== false && <div className="catalog__actions">{actions}</div>}
      </div>

      <div className="catalog__filters">
        <div className="catalog__segmented" role="group" aria-label={scopeLabel}>
          {SCOPES.map((s) => (
            <button
              key={s.key}
              type="button"
              className={`catalog__seg${scope === s.key ? ' catalog__seg--active' : ''}`}
              aria-pressed={scope === s.key}
              onClick={() => onScope(s.key)}
            >
              {s.label}
            </button>
          ))}
        </div>

        {onFavoritesOnly && (
          <button
            type="button"
            className={`catalog__favtoggle${favoritesOnly ? ' catalog__favtoggle--active' : ''}`}
            aria-pressed={favoritesOnly}
            onClick={() => onFavoritesOnly(!favoritesOnly)}
          >
            <Star className="catalog__favstar" size={13} fill="currentColor" aria-hidden="true" /> Favorites
          </button>
        )}

        <label className="catalog__sharefilter">
          <span className="catalog__sharefilter-label">Sharing</span>
          <select className="catalog__select" value={shareFilter} onChange={(e) => onShareFilter(e.target.value as ShareFilter)}>
            <option value="all">All</option>
            <option value="owner">Owner</option>
            <option value="organization">Organization</option>
            <option value="groups">Groups</option>
            <option value="public">Public</option>
          </select>
        </label>

        <button
          type="button"
          className="catalog__sort"
          aria-label={`Sort by modified date, ${sortDesc ? 'newest first' : 'oldest first'}`}
          title="Sort by modified date"
          onClick={() => onSortDesc(!sortDesc)}
        >
          Modified{' '}
          {sortDesc ? <ArrowDown size={13} aria-hidden="true" /> : <ArrowUp size={13} aria-hidden="true" />}
        </button>
      </div>
    </div>
  )
}
