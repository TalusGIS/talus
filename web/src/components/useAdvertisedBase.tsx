import { useEffect, useState, type ReactNode } from 'react'

import { apiOrigin, fetchOrgSettings } from '@/lib/api'
import { readFault } from '@/lib/readFault'
import ReadFailed from './ReadFailed'

/**
 * The address other computers use to reach this server, for whatever a person copies or downloads out of
 * the portal: the one an administrator set, or the portal's own when none is set.
 *
 * "None is set" and "it could not be read" are not the same. Taken for the same, a failed read put the
 * portal's own address, silently, into a connection file or a crew's import address. So when it has not
 * been read, `notice` says so; show it above what carries the address. Once read, it stays through a
 * failed re-read.
 */
export default function useAdvertisedBase(accessToken: string): {
  base: string
  /** Read, and there is none. */
  unset: boolean
  notice: ReactNode
  /** Said when none is set: what is copied or downloaded holds this portal's own address. Show it in
   *  view, above what carries the address, not folded away. */
  unsetNote: ReactNode
} {
  const [read, setRead] = useState<{ advertised: string | null } | null>(null)
  const [unread, setUnread] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    fetchOrgSettings(accessToken)
      .then((s) => active && setRead({ advertised: s.advertisedBaseUrl }))
      .catch((e) => active && setUnread(readFault(e)))
    return () => {
      active = false
    }
  }, [accessToken, attempt])

  const unset = read !== null && read.advertised === null
  return {
    base: (read?.advertised ?? apiOrigin()).replace(/\/+$/, ''),
    unset,
    unsetNote: unset && (
      <p className="modal__muted">
        Connection URLs currently use this portal’s API address. An administrator can set the organization’s advertised
        base URL under Admin → Connections so they always show an address other machines can reach.
      </p>
    ),
    notice: read === null && unread !== null && (
      <>
        <ReadFailed
          what="The address other computers use"
          why={unread}
          onRetry={() => {
            setUnread(null)
            setAttempt((n) => n + 1)
          }}
        />
        <p className="modal__muted">
          Until it is, what you copy or download here has this portal’s own address, which may not be the one to give out.
        </p>
      </>
    ),
  }
}
