/**
 * What the portal's service worker keeps in the browser, beyond the app's own files.
 *
 * NOTHING AN INSTALLED SERVER'S API ANSWERS IS KEPT HERE. The browser files a kept answer under its address alone: not under
 * the person who asked, and with no word of how old it is. A list, a record or a sharing setting
 * served from there can be out of date or somebody else's, and a screen that fills a form from it
 * saves the old values back. So the worker passes every read on. When the connection drops, an open
 * page goes on showing what it has already loaded, and a new read fails.
 *
 * Workbox copies each `urlPattern` function into the worker as TEXT: it may use only its arguments,
 * never a name from this file.
 */
export interface WorkerCachingRule {
  urlPattern: (options: { url: URL; request: { method: string } }) => boolean
  handler: 'StaleWhileRevalidate'
  options: {
    cacheName: string
    expiration: { maxEntries: number; maxAgeSeconds: number }
    cacheableResponse: { statuses: number[] }
  }
}

export function workerCaching(hasPaid: boolean): WorkerCachingRule[] {
  return [
    ...(hasPaid
      ? [
          {
            // Talus+ files, once a page has asked for one, so a paid page already opened
            // survives a blip. Served from the cache and refreshed behind it, NOT cache-first:
            // the edge answers a file that is not there yet with the portal page and 200, and
            // cache-first would keep that wrong answer for the whole expiry; this way the next
            // request puts it right. ★ The path is a literal on purpose (see the note above). It
            // must match PLUS_DIR in vite.config.ts.
            urlPattern: ({ url }: { url: URL }) => url.pathname.startsWith('/assets/plus/'),
            handler: 'StaleWhileRevalidate' as const,
            options: {
              cacheName: 'talus-plus-files',
              expiration: { maxEntries: 200, maxAgeSeconds: 30 * 24 * 3600 },
              cacheableResponse: { statuses: [200] },
            },
          },
        ]
      : []),
    {
      // Feature tiles from an API served at the root of its own address, as a developer runs it. An
      // installed server's tiles are under /api/ and are not kept, on purpose: a kept tile would
      // show a place as it was before the last edit.
      urlPattern: ({ url }) => url.pathname.startsWith('/tiles/'),
      handler: 'StaleWhileRevalidate',
      options: {
        cacheName: 'talus-feature-tiles',
        expiration: { maxEntries: 2000, maxAgeSeconds: 7 * 24 * 3600 },
        cacheableResponse: { statuses: [0, 200] },
      },
    },
    {
      // Raster imagery basemap (USGS) + protomaps sprite/glyph assets.
      urlPattern: ({ url }) =>
        url.hostname.endsWith('nationalmap.gov') || url.hostname.endsWith('protomaps.github.io'),
      handler: 'StaleWhileRevalidate',
      options: {
        cacheName: 'talus-basemap',
        expiration: { maxEntries: 3000, maxAgeSeconds: 30 * 24 * 3600 },
        cacheableResponse: { statuses: [0, 200] },
      },
    },
  ]
}
