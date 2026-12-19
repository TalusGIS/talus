import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import type { UserManagerSettings } from 'oidc-client-ts'
import { AuthProvider, type AuthProviderProps } from 'react-oidc-context'
import { createBrowserRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'

import App from './App'
import { dropUnnamedDrafts } from '@/features/map/mapDraft'
import { _setApiBaseUrl } from '@/lib/api/client'
import { buildOidcConfig } from '@/lib/auth/oidcConfig'
import { PortalUserManager, renewAgainAfterFailure } from '@/lib/auth/renewAgain'
import { dropRetiredCaches } from '@/lib/offline/retiredCaches'
import { loadPortalConfig } from '@/lib/runtimeConfig'

// Talus 41 — self-hosted brand fonts (no Google CDN; air-gapped-ready) + the
// vendored design-system tokens, imported BEFORE global.css so every var(--…)
// resolves. global.css still owns the visible look until the commit-2 remap.
import '@fontsource-variable/inter/index.css'
import '@fontsource-variable/jetbrains-mono/index.css'
import './styles/talus-ds/index.css'
import './styles/global.css'

// A DATA router (decision-nav-blocker.md): the minimal mount `useBlocker` requires — one catch-all
// route rendering the whole app; PortalShell's descendant <Routes> stay exactly as they were. The
// blocker (AssetMap) intercepts in-app nav-aways from a dirty map; `beforeunload` covers the rest.
const router = createBrowserRouter([{ path: '*', element: <App /> }])

// 9a bootstrap: resolve runtime deployment config BEFORE anything renders — the OIDC
// authority and API base must be final before AuthProvider mounts or the first fetch
// fires. Fail-open: no /config.json (dev, legacy deploys) → build-time fallbacks. No ANSWER is not that:
// the page says so and asks again (runtimeConfig).
function sayWaiting(): void {
  const line = document.createElement('p')
  line.className = 'page' // the page's margins: nothing else is on the screen yet
  line.setAttribute('role', 'status')
  line.textContent = 'This server is not answering. Trying again…'
  document.getElementById('root')!.replaceChildren(line) // the first render takes its place
}

async function bootstrap() {
  const runtime = await loadPortalConfig(sayWaiting)
  if (runtime?.apiBase) _setApiBaseUrl(runtime.apiBase)
  // buildOidcConfig returns provider props: the manager's settings plus onSigninCallback. The manager is
  // made here, not by the provider, so that a renewal that fails can be tried again (lib/auth/renewAgain).
  const { onSigninCallback, ...settings } = buildOidcConfig(runtime) as AuthProviderProps & UserManagerSettings
  const userManager = new PortalUserManager({
    ...settings,
    // No silent retry inside the library: a renewal that timed out is reported like any other failure.
    maxSilentRenewTimeoutRetries: 0,
    // Every other request to the sign-in service; the first renewal after a reload begins with one. Without
    // a limit, one that hangs holds that renewal for good. Long, because a first sign-in is under it too.
    requestTimeoutInSeconds: 60,
  })
  renewAgainAfterFailure(userManager)
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <AuthProvider userManager={userManager} onSigninCallback={onSigninCallback}>
        <RouterProvider router={router} />
      </AuthProvider>
    </StrictMode>,
  )
}

void dropRetiredCaches() // beside the start, never in its way
dropUnnamedDrafts()
void bootstrap()
