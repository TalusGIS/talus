import type { ReactNode } from 'react'

import type { ShareLevel } from '@/lib/api'

import { ShareStatusIcon } from './CatalogRow'
import { SHARED_AS } from './manageSections'

/**
 * The line under an item's name in Manage: what kind of thing it is, whose it is and how it is shared,
 * then anything particular to the kind. The same three facts the Catalog's row gives, so that the
 * person can see they opened the item they meant to.
 */
export default function ManageAbout({
  kind,
  mine = false,
  ownerName,
  sharedAs,
  children,
}: {
  kind: string
  /** The person managing it is its owner. */
  mine?: boolean
  ownerName?: string | null
  /** null: not known. */
  sharedAs?: ShareLevel | null
  children?: ReactNode
}) {
  const owner = mine ? 'Owned by you' : ownerName ? `Owned by ${ownerName}` : null
  return (
    <div className="manage__about">
      <span>{kind}</span>
      {owner && <span>{owner}</span>}
      {sharedAs && (
        <span className="manage__about-share">
          <ShareStatusIcon level={sharedAs} /> {SHARED_AS[sharedAs]}
        </span>
      )}
      {children}
    </div>
  )
}
