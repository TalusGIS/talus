import { useCallback, useEffect, useRef, type ReactNode } from 'react'
import { useBlocker } from 'react-router'

import LeaveDialog from './LeaveDialog'
import { goingAnyway, holdsWork } from './unsavedWork'

/**
 * Guards an editor's unsaved work, the way the map guards its own.
 *
 * While `changed` is true, a move to another page of the portal (a link, the navigation bar, the
 * browser's Back) is held and `leaveDialog` asks; closing or reloading the tab gets the browser's own
 * warning, which is all a page is allowed there. While `changed` is false nothing is asked: an editor
 * that was only opened, or was just saved, lets go at once.
 *
 * `changed` is the editor's own answer to "would a save write anything?", so the question and the
 * "Unsaved" mark can never disagree.
 *
 * `letGo()` is for the editor's own move right after a save (to the page of the thing just made, say).
 * The save has happened, but the editor's fields have not yet been compared with it when it moves on,
 * so without this it would ask about the work it had just saved. It lets the next move through, and
 * that one only.
 */
export default function useLeaveGuard(changed: boolean, what: string): { leaveDialog: ReactNode; letGo: () => void } {
  const passing = useRef(false)

  const blocker = useBlocker(({ currentLocation, nextLocation }) => {
    // A change of the address within the same page (a search word, a tab) is not leaving it.
    if (currentLocation.pathname === nextLocation.pathname) return false
    if (passing.current) {
      passing.current = false
      return false
    }
    return changed
  })

  // Sign out takes the page away without the router: it asks this guard, through the list of screens
  // that hold work, before it does, and a person who then chose to go is not warned again below.
  useEffect(() => (changed ? holdsWork(what, () => true) : undefined), [changed, what])

  useEffect(() => {
    // (No window where a screen is drawn without a browser.)
    if (!changed || typeof window === 'undefined') return
    const warn = (e: BeforeUnloadEvent): void => {
      if (goingAnyway()) return
      e.preventDefault()
      e.returnValue = '' // older browsers show their warning only when this is set
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [changed])

  const letGo = useCallback(() => {
    passing.current = true
  }, [])

  const leaveDialog =
    blocker.state === 'blocked' ? <LeaveDialog what={what} onStay={() => blocker.reset()} onLeave={() => blocker.proceed()} /> : null
  return { leaveDialog, letGo }
}
