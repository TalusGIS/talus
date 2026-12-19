/**
 * Keeps a signed-in portal signed in when one renewal fails.
 *
 * The sign-in library renews the session once, about a minute before it runs out. If nobody answers at
 * that moment (the sign-in service is restarting, the network dropped, a laptop has just woken) it
 * says so once and never asks again. The page goes on looking signed in, every save is refused, and
 * the way out, a reload, loses what was typed. So after a failure this asks again: soon at first, then
 * once a minute, and at once when the network or the window comes back. A renewal that gets through
 * reaches the page by the library's own events, and everything goes on as it was.
 *
 * An answer is not a failure. When the service says the session is over, asking again is useless: the
 * library's error is passed on, and App shows the sign-in card (degraded.ts, `sessionEnded`).
 */
import { UserManager, type SigninSilentArgs, type User } from 'oidc-client-ts'

import { sessionIsOver } from './degraded.ts'

/** How long one renewal may take. The library has such a limit, but for a session with a refresh token
 *  it overwrites it with nothing, and a request that hangs then hangs for good. */
const RENEWAL_TIMEOUT_S = 10

/** Seconds between one failure and the next try; the last is kept up for as long as it takes. */
export const WAITS_S = [5, 10, 20, 40, 60] as const

/** The library's manager, with two things put right for a page that stays open all day. */
export class PortalUserManager extends UserManager {
  /** What the store held when the renewal that is out now began. */
  private startedFrom: string | null = null

  /** The limit above on every silent renewal, the library's own included. And with nobody in the store (the
   *  person signed out, here or in another tab) the session is over: the library would try a hidden frame,
   *  which the portal's own security rules forbid, and take that for a service that does not answer. */
  async signinSilent(args: SigninSilentArgs = {}) {
    const held = await this.held()
    if (!held) throw new Error('login_required')
    this.startedFrom = held
    try {
      return await super.signinSilent({ silentRequestTimeoutInSeconds: RENEWAL_TIMEOUT_S, ...args })
    } finally {
      this.startedFrom = null
    }
  }

  /** The answer to a renewal is kept only if the store still holds what the renewal began with. All tabs share
   *  the store. If it is empty, the person signed out meanwhile, and an answer that comes late must not sign
   *  them back in; if it holds something else, another tab renewed, or somebody else signed in there. */
  async storeUser(user: User | null) {
    if (user && this.startedFrom !== null) {
      const now = await this.held()
      if (!now) throw new Error('login_required')
      if (now !== this.startedFrom) return
    }
    await super.storeUser(user)
  }

  private held(): Promise<string | null> {
    return this.settings.userStore.get(this._userStoreKey)
  }
}

interface Renewable {
  signinSilent(): Promise<unknown>
  events: {
    addSilentRenewError(cb: (e: Error) => void): unknown
    addUserLoaded(cb: () => void): unknown
    addUserUnloaded(cb: () => void): unknown
    /** The library's own way to tell everyone who listens, the page among them. */
    _raiseSilentRenewError(e: Error): Promise<void>
  }
}

/** What this needs of the browser; a test brings its own. */
export interface RenewAgainHost {
  after(ms: number, run: () => void): () => void
  /** Calls `run` when the network or the window comes back. */
  onReturn(run: () => void): void
  /** 0 to 1. Everyone's page fails at the same moment when a server restarts; this spreads them out. */
  random(): number
}

const browser: RenewAgainHost = {
  after(ms, run) {
    const id = window.setTimeout(run, ms)
    return () => window.clearTimeout(id)
  },
  onReturn(run) {
    window.addEventListener('online', run)
    document.addEventListener('visibilitychange', () => document.visibilityState === 'visible' && run())
  },
  random: Math.random,
}

export function renewAgainAfterFailure(manager: Renewable, host: RenewAgainHost = browser): void {
  let failures = 0 // in a row; 0 = nothing to mend
  let asking = false
  let cancel: (() => void) | null = null

  function rest(): void {
    cancel?.()
    cancel = null
    failures = 0
  }

  function failed(): void {
    cancel?.()
    const wait = WAITS_S[Math.min(failures, WAITS_S.length - 1)]
    failures += 1
    cancel = host.after(wait * 1000 * (1 + host.random() / 2), () => void ask())
  }

  async function ask(): Promise<void> {
    if (asking || failures === 0) return
    asking = true
    try {
      if (await manager.signinSilent()) rest()
      else failed()
    } catch (e) {
      const error = e instanceof Error ? e : new Error(String(e))
      if (sessionIsOver(error)) {
        rest()
        await manager.events._raiseSilentRenewError(error)
      } else failed()
    } finally {
      asking = false
    }
  }

  manager.events.addSilentRenewError((e) => {
    if (!sessionIsOver(e) && !asking) failed()
  })
  // Signed in again, or signed out, by any other road.
  manager.events.addUserLoaded(rest)
  manager.events.addUserUnloaded(rest)
  host.onReturn(() => void ask())
}
