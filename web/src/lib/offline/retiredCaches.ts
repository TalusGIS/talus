/**
 * Browser caches that earlier releases filled and this one no longer uses. A new service worker does
 * not remove what an old one kept, so the app removes it each time it starts.
 *
 * `talus-api` held answers from the API for up to a day.
 */
export const RETIRED_CACHES: readonly string[] = ['talus-api']

export async function dropRetiredCaches(store?: Pick<CacheStorage, 'delete'>): Promise<void> {
  try {
    const from = store ?? globalThis.caches // reading it throws in a sandboxed frame; absent on plain http
    await Promise.all(RETIRED_CACHES.map((name) => from?.delete(name)))
  } catch {
    /* it could not be removed: the new worker does not read it, and the next start tries again */
  }
}
