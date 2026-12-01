import { useEffect, useState } from 'react'
import { useAuth } from 'react-oidc-context'

import { fetchReleaseCheck, type ReleaseCheck } from '@/lib/api'

/**
 * What the release check last found, for administrators only. The server checks GitHub at most once
 * a day, so this only reads what is stored: once when the portal opens, again when the window regains
 * focus, and when the admin pages announce a change. Never called for anyone who is not an
 * administrator (the server refuses them anyway). A failed read shows nothing: the marker is a
 * courtesy, never an error.
 */
export const RELEASE_CHECK_CHANGED = 'talus:release-check-changed'

export function announceReleaseCheckChanged(): void {
  window.dispatchEvent(new Event(RELEASE_CHECK_CHANGED))
}

export function useReleaseCheck(isAdmin: boolean): ReleaseCheck | null {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''
  const [state, setState] = useState<ReleaseCheck | null>(null)

  useEffect(() => {
    if (!isAdmin || !token) {
      setState(null)
      return
    }
    let active = true
    const load = () => {
      fetchReleaseCheck(token)
        .then((s) => {
          if (active) setState(s)
        })
        .catch(() => {
          if (active) setState(null)
        })
    }
    load()
    window.addEventListener('focus', load)
    window.addEventListener(RELEASE_CHECK_CHANGED, load)
    return () => {
      active = false
      window.removeEventListener('focus', load)
      window.removeEventListener(RELEASE_CHECK_CHANGED, load)
    }
  }, [isAdmin, token])

  return state
}
