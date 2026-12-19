import { RETIRED_CACHES } from './retiredCaches.ts'
import { workerCaching } from './workerCaching.ts'

/**
 * The browser caches the portal's sign-out removes, so that nothing one person opened waits for the next on
 * a shared device: what its worker keeps while the portal is used, and what an earlier release kept.
 *
 * BY NAME, never every cache there is. Talus Field is a second app on the same address and the browser
 * gives both one store: its own files and its copy of config.json are what let it start with no signal, when
 * it cannot fetch them. They and the portal's own files hold nobody's data, and stay.
 *
 * A rule added to workerCaching is covered by itself. A cache the portal opens in any other way is not: add
 * its name here if it can hold what a person looked at.
 */
export const SIGN_OUT_CACHES: readonly string[] = [
  ...RETIRED_CACHES,
  ...workerCaching(true).map((rule) => rule.options.cacheName),
]

export async function dropSignOutCaches(store?: Pick<CacheStorage, 'delete'>): Promise<void> {
  try {
    const from = store ?? globalThis.caches // reading it throws in a sandboxed frame; absent on plain http
    await Promise.all(SIGN_OUT_CACHES.map((name) => from?.delete(name)))
  } catch {
    /* best effort: a cache that cannot be removed never keeps a person signed in */
  }
}
