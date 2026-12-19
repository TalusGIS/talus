/**
 * Whether `url` is an address under this portal's own API, whose absolute address is `apiBase`.
 *
 * The map attaches the person's sign-in to a tile request only when this says yes, so "starts with"
 * is not enough. `http://api.example.org.elsewhere.example/tiles/…` starts with
 * `http://api.example.org` and is another server, and a map can hold an address somebody else chose.
 * The address must be the API's own, or go on from it with `/`, `?` or `#`.
 */
export function isUnderApi(url: string, apiBase: string): boolean {
  const base = apiBase.replace(/\/+$/, '')
  if (base === '' || !url.startsWith(base)) return false
  const next = url.charAt(base.length)
  return next === '' || next === '/' || next === '?' || next === '#'
}

/** After "rasters/": the raster's id, then the description of its tiles, or one of them. */
const RASTER_TILES = /^[^/]+\/(?:tilejson\.json$|tiles\/)/

/**
 * Whether the person's sign-in goes with a map's request for `url`: only for a gated tile or raster
 * of this portal's own API. `kinds` are the first words of those paths ("tiles", "tiles-dyn",
 * "rasters").
 *
 * A map can hold an address somebody else chose, and the map engine hands every address it asks for
 * to one function. So the test is made on the address as the browser will ask for it, with any
 * "../" already resolved: the same server, a path under the API's, and one of `kinds` as the first
 * word after it. The word appearing later in the path, or after the question mark, does not count.
 * Of a raster, a map draws its tiles and reads their description (tilejson.json), so only those count.
 * A raster's own tile addresses are written by the server as its address followed by
 * /api/v1/rasters/…, so that form is accepted too.
 */
export function isGatedTileUrl(url: string, apiBase: string, kinds: readonly string[]): boolean {
  if (!isUnderApi(url, apiBase)) return false
  let asked: URL
  let api: URL
  try {
    asked = new URL(url)
    api = new URL(apiBase)
  } catch {
    return false
  }
  if (asked.origin !== api.origin || asked.username !== '' || asked.password !== '') return false
  // A browser leaves an escaped slash or backslash in a path alone, but a proxy in front of the API
  // may turn it into a real one and tidy the path, which would make this a different route than the
  // one judged here. No tile or raster path the app builds holds one.
  if (/%2f|%5c/i.test(asked.pathname)) return false
  const under = api.pathname.replace(/\/+$/, '')
  if (!asked.pathname.startsWith(`${under}/`)) return false
  const rest = asked.pathname.slice(under.length)
  return kinds.some((k) =>
    [`/${k}/`, `/api/v1/${k}/`].some(
      (start) => rest.startsWith(start) && (k !== 'rasters' || RASTER_TILES.test(rest.slice(start.length))),
    ),
  )
}
