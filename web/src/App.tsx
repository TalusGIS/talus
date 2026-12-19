import { useCallback, useEffect, useState } from 'react'
import { useAuth } from 'react-oidc-context'
import { useLocation } from 'react-router'

import EmbedApp from '@/features/map/EmbedMapView'
import PortalShell from '@/features/shell/PortalShell'
import SignInScreen from '@/features/shell/SignInScreen'
import { isEmbedPath, isFramed } from '@/lib/embedPath'
import { fetchPublicConfig, type PublicConfig } from '@/lib/api'
import { askAgain } from '@/lib/askAgain'
import { renewalUnanswered, sessionEnded, signinUnreachableText } from '@/lib/auth/degraded'

/**
 * Top-level gate (Talus 30). The SPA renders the portal shell for:
 *   - any AUTHENTICATED user (as before), OR
 *   - ANONYMOUS visitors WHEN this deployment offers a public face
 *     (`/public/config.publicAnonAccessEnabled`, the F6 deploy switch).
 * Otherwise the login wall stays — so internal/air-gapped deploys (public access OFF) are unchanged.
 *
 * Fail-safe: while /public/config can't be read, we treat the public face as OFF (login wall). The real
 * security boundary is the API (T23 fail-closed: anon sees only public_shared); this shell is cosmetic.
 */
export default function App() {
  const auth = useAuth()
  // first-touch finding: a refused redirect (the sign-in address unreachable, or
  // its certificate not trusted) left the card inert — the card now names the address to open once
  const [signinProblem, setSigninProblem] = useState<string | null>(null)
  // A session that ended stays ended until somebody has signed in, which clears the error. A sign-in that then
  // fails puts its own error in the place of the one that said so.
  const [ended, setEnded] = useState(false)
  if (sessionEnded(auth) && !ended) setEnded(true)
  if (!auth.error && ended) setEnded(false)
  const signIn = useCallback(() => {
    setSigninProblem(null)
    auth.signinRedirect().catch(() => setSigninProblem(signinUnreachableText(auth.settings.authority)))
  }, [auth])
  const location = useLocation()
  const [config, setConfig] = useState<PublicConfig | null>(null)
  const [configError, setConfigError] = useState(false)
  // Talus 35 §5e: track connectivity so an OFFLINE silent-renew failure doesn't replace the whole
  // app with the auth-error wall (which would strand a field editor mid-session).
  const [online, setOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine))

  // A browser's tabs share one sign-in. When somebody else signs in from another tab, this one takes
  // theirs over at its next renewal. The shell then starts afresh: nothing read or typed as one person
  // stays on the other's screen. (Unsaved changes to a map do stay in the browser, filed by person and offered
  // only to them: features/map/mapDraft.ts.) The same person's renewal changes nothing here.
  const person = auth.user?.profile.sub
  const [seen, setSeen] = useState({ person, changes: 0 })
  if (person !== undefined && person !== seen.person) {
    setSeen({ person, changes: seen.person === undefined ? seen.changes : seen.changes + 1 })
  }

  // unreachable => treat public face as OFF (fail-safe) until an answer comes: a public page opened while the
  // server restarts must not stay a login wall for a visitor who has no account
  useEffect(() => askAgain(fetchPublicConfig, setConfig, () => setConfigError(true)), [])

  useEffect(() => {
    const goOnline = () => setOnline(true)
    const goOffline = () => setOnline(false)
    window.addEventListener('online', goOnline)
    window.addEventListener('offline', goOffline)
    return () => {
      window.removeEventListener('online', goOnline)
      window.removeEventListener('offline', goOffline)
    }
  }, [])

  // /embed/* (decision-map-embed.md F1/F3): the chrome-less iframe mini-app, BEFORE every auth
  // branch — an embed must never show a login wall or redirect inside someone else's page. The
  // real gate is the API's public-map check (anon 404 on private); this branch is routing only.
  // The path is read the way the EDGE reads it (decoded, any case, slashes merged — lib/embedPath):
  // the edge serves every such spelling as frameable, so every one of them must be the embed view.
  if (isEmbedPath(location.pathname)) {
    return <EmbedApp />
  }
  // The second lock (once-over S4): inside a frame, on any other path, render nothing. The edge
  // already forbids framing these paths; this is for the day the two disagree again.
  if (isFramed(window)) {
    return null
  }

  if (auth.isLoading || (config === null && !configError)) {
    return <SignInScreen state="loading" onSignIn={signIn} />
  }

  // The sign-in service answered a renewal, and said the session is over (a tab open past the longest session,
  // a laptop asleep for hours, an account switched off). Not a fault, so not the red error wall; but BEFORE
  // the portal below, because the library still says `isAuthenticated` and every save would be refused.
  if (auth.error && (ended || sessionEnded(auth))) {
    return (
      <SignInScreen
        state={sessionEnded(auth) ? 'expired' : 'error'}
        errorDetail={auth.error.message}
        onSignIn={signIn}
      />
    )
  }

  // The OIDC "interactive login required" signals from anywhere else mean the same thing: they drop to the
  // sign-in prompt below.
  const oidcErr = auth.error as (Error & { error?: string }) | undefined
  const needsInteractiveLogin =
    !!oidcErr &&
    /login_required|interaction_required|consent_required|account_selection_required/i.test(
      `${oidcErr.error ?? ''} ${oidcErr.message ?? ''}`,
    )
  // A renewal nobody answered: the network or the sign-in service was away, which `navigator.onLine`
  // cannot tell (it reports online when the server is unreachable). Treat it like being offline: keep the
  // app rendering rather than collapsing to the error wall; lib/auth/renewAgain asks again until it is mended.
  const unanswered = renewalUnanswered(auth)
  const degraded = !online || unanswered

  // The hard auth-error wall is reserved for a GENUINE, unexpected error while ONLINE and connected.
  // Offline/degraded, a renewal failure must NOT replace the running app; an expired SSO session
  // (login_required) falls through to the sign-in prompt below.
  if (auth.error && online && !needsInteractiveLogin && !unanswered) {
    return (
      <SignInScreen
        state="error"
        errorDetail={auth.error.message}
        onSignIn={signIn}
      />
    )
  }

  if (auth.isAuthenticated) {
    return <PortalShell key={seen.changes} publicConfig={config} />
  }

  // Degraded connectivity with no live session (the token lapsed offline, or a renewal hit the
  // network and failed): still render the shell so what is on it stays viewable. RequireAuth is
  // likewise degraded-aware, and the server remains the real auth boundary. Auth recovers on reconnect.
  if (degraded) {
    return <PortalShell key={seen.changes} publicConfig={config} />
  }

  // Anonymous: render the public shell ONLY when this deployment offers a public face.
  // The same key as above: a visitor whose network drops moves between these lines, and must keep the page.
  if (config?.publicAnonAccessEnabled) {
    return <PortalShell key={seen.changes} publicConfig={config} />
  }

  // `expired` is the lapsed-SSO-session case separated above (needsInteractiveLogin) — presented
  // calmly, with no danger colour, because it is not a fault. Both states offer the same action.
  return (
    <SignInScreen
      state={signinProblem ? 'error' : needsInteractiveLogin ? 'expired' : 'signin'}
      errorDetail={signinProblem ?? undefined}
      onSignIn={signIn}
    />
  )
}
