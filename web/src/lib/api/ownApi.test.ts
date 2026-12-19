/// <reference types="node" />
// The sign-in goes with a tile request only to this portal's own API. These hold the rule that decides
// it, and read the source so that no map goes back to deciding it by "starts with".
import assert from 'node:assert/strict'
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

import { isGatedTileUrl, isUnderApi } from './ownApi.ts'

test('an address under the API is the API itself or goes on with a slash, a query or a fragment', () => {
  for (const base of ['http://localhost:8000', 'https://gis.example.org/api/v1', 'https://gis.example.org/api/v1/']) {
    const b = base.replace(/\/+$/, '')
    assert.equal(isUnderApi(b, base), true)
    assert.equal(isUnderApi(`${b}/tiles/roads/3/1/2.pbf?v=4`, base), true)
    assert.equal(isUnderApi(`${b}?x=1`, base), true)
    assert.equal(isUnderApi(`${b}#top`, base), true)
  }
})

test('an address that only starts like the API is another server and is not under it', () => {
  const base = 'http://localhost:8000'
  for (const other of [
    'http://localhost:8000.elsewhere.example/tiles/{z}/{x}/{y}', // the name goes on
    'http://localhost:80001/tiles/1/1/1', // the port goes on
    'http://localhost:8000@elsewhere.example/tiles/1/1/1', // the API's address as a user name
    'http://localhost:8000\\@elsewhere.example/tiles/1/1/1',
    'http://localhost:8000:1/tiles/1/1/1',
    'https://localhost:8000/tiles/1/1/1', // another scheme
    'http://elsewhere.example/?next=http://localhost:8000/tiles/1/1/1',
  ]) {
    assert.equal(isUnderApi(other, base), false, other)
  }
  assert.equal(isUnderApi('https://gis.example.org/api/v10/tiles/1/1/1', 'https://gis.example.org/api/v1'), false)
  assert.equal(isUnderApi('https://gis.example.org.elsewhere.example/api/v1/tiles/1/1/1', 'https://gis.example.org/api/v1'), false)
  assert.equal(isUnderApi('https://elsewhere.example/tiles/1/1/1', ''), false) // no base known: nothing is under it
})

const KINDS = ['tiles', 'tiles-dyn', 'rasters']

test('the sign-in goes with every address the portal and the server build for gated tiles and rasters', () => {
  // [the API's address, an address built from it]: dev, then an installed server behind its edge.
  for (const base of ['http://localhost:8000', 'https://gis.example.org/api/v1']) {
    for (const honest of [
      `${base}/tiles/roads/3/1/2.pbf?v=4`,
      `${base}/tiles-dyn/roads/3/1/2.pbf?filter=a%3Aeq%3A1&fields=a&v=4`,
      `${base}/rasters/0123/tilejson.json`,
      `${base}/rasters/0123/tilejson.json?bidx=1&colormap=viridis`,
    ]) {
      assert.equal(isGatedTileUrl(honest, base, KINDS), true, honest)
    }
  }
  // A raster's tile addresses are written by the server, as its own address and then /api/v1/rasters/….
  assert.equal(isGatedTileUrl('http://localhost:8000/api/v1/rasters/0123/tiles/3/1/2.png?bidx=1', 'http://localhost:8000', KINDS), true)
  assert.equal(isGatedTileUrl('https://gis.example.org/api/v1/rasters/0123/tiles/3/1/2.png', 'https://gis.example.org/api/v1', KINDS), true)
  // Talus Field asks for tiles only.
  assert.equal(isGatedTileUrl('https://gis.example.org/api/v1/rasters/0123/tilejson.json', 'https://gis.example.org/api/v1', ['tiles', 'tiles-dyn']), false)
})

test('the sign-in does not go with any other address under the API, however it mentions tiles', () => {
  const base = 'https://gis.example.org/api/v1'
  for (const other of [
    `${base}/me/layers?a=/tiles/&z=3&x=1&y=2`, // the word after the question mark
    `${base}/me/layers#/tiles/`,
    `${base}/tiles/../me/layers?z=3`, // the browser asks for /api/v1/me/layers
    `${base}/tiles/%2e%2e/me/layers`,
    `${base}/tiles/..%2fme/layers/../../../web-maps`, // however the dots are written, what is asked decides
    `${base}/layers/roads/tiles/3/1/2`, // the word further along the path
    `${base}/tilesx/roads/3/1/2.pbf`,
    `${base}/tiles`, // no layer named
    'https://gis.example.org/tiles/roads/3/1/2.pbf', // on the same host but not under the API
    'https://gis.example.org/api/v1x/tiles/roads/3/1/2.pbf',
    'https://gis.example.org.elsewhere.example/api/v1/tiles/roads/3/1/2.pbf',
    'https://user@gis.example.org/api/v1/tiles/roads/3/1/2.pbf',
    'not an address',
  ]) {
    assert.equal(isGatedTileUrl(other, base, KINDS), false, other)
  }
  assert.equal(isGatedTileUrl('https://gis.example.org/api/v1/tiles/roads/3/1/2.pbf', '', KINDS), false)
  assert.equal(isGatedTileUrl('http://localhost:8000.elsewhere.example/tiles/roads/3/1/2.pbf', 'http://localhost:8000', KINDS), false)
})

test('an escaped slash or backslash in the path is refused: a proxy in front may read it as a real one', () => {
  for (const base of ['http://localhost:8000', 'https://gis.example.org/api/v1', 'https://gis.example.org:8443/api/v1']) {
    for (const escaped of [
      `${base}/tiles/..%2fme/layers`,
      `${base}/tiles/..%2Fme/layers`,
      `${base}/tiles/..%5cme/layers`,
      `${base}/tiles/..%5Cme%2flayers/3/1/2.pbf`,
      `${base}/rasters/0123%2f..%2f..%2fme/tilejson.json`,
    ]) {
      assert.equal(isGatedTileUrl(escaped, base, KINDS), false, escaped)
    }
    // The same letters after the question mark are a value, not a path, and an honest filter holds them.
    assert.equal(isGatedTileUrl(`${base}/tiles-dyn/roads/3/1/2.pbf?filter=name%3Aeq%3Aa%2Fb&v=4`, base, KINDS), true)
    // A doubled slash is not a tile path either.
    assert.equal(isGatedTileUrl(`${base}//tiles/roads/3/1/2.pbf`, base, KINDS), false)
  }
  // The API's address is compared as the app writes it; a port spelled out where the app writes none is not it.
  assert.equal(isGatedTileUrl('https://gis.example.org:443/api/v1/tiles/roads/3/1/2.pbf', 'https://gis.example.org/api/v1', KINDS), false)
  assert.equal(isGatedTileUrl('https://gis.example.org:8443/api/v1/tiles/roads/3/1/2.pbf', 'https://gis.example.org:8443/api/v1', KINDS), true)
})

test('of a raster, the sign-in goes with its tiles and their description, and with nothing else', () => {
  for (const base of ['http://localhost:8000', 'https://gis.example.org/api/v1', 'https://gis.example.org/talus/api/v1']) {
    for (const drawn of ['tilejson.json', 'tilejson.json?bidx=1&colormap=viridis', 'tiles/3/1/2.png', 'tiles/3/1/2.png?bidx=1&rescale=0,255']) {
      assert.equal(isGatedTileUrl(`${base}/rasters/0123/${drawn}`, base, KINDS), true, drawn)
      assert.equal(isGatedTileUrl(`${base}/api/v1/rasters/0123/${drawn}`, base, KINDS), true, drawn)
    }
    for (const other of ['export?format=geotiff&maxDim=8000', 'shares', 'settings', 'info', 'point?lon=1&lat=2', 'thumbnail.png', 'tiles', 'tilejson.json/export', 'tiles/../export', 'x/tiles/3/1/2.png', '']) {
      assert.equal(isGatedTileUrl(`${base}/rasters/0123/${other}`, base, KINDS), false, other)
    }
    assert.equal(isGatedTileUrl(`${base}/rasters/export/formats`, base, KINDS), false)
  }
})

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

test('no map decides where the sign-in goes by "starts with", or by a word anywhere in the address', () => {
  const web = fileURLToPath(new URL('../../', import.meta.url))
  // Talus Field is part of Talus+ and is not in the open-source tree; it is read where it exists.
  const field = fileURLToPath(new URL('../../../../paid/web/src', import.meta.url))
  const found: string[] = []
  for (const root of [web, field]) {
    if (!existsSync(root)) continue
    for (const path of sources(root)) {
      readFileSync(path, 'utf8').split('\n').forEach((line, i) => {
        if (/\.startsWith\(\s*apiBaseAbsolute\(\)/.test(line)) found.push(`${relative(root, path)}:${i + 1}`)
        // Nor by finding a word anywhere in the address: only isGatedTileUrl decides.
        if (/apiBaseAbsolute\(\)\)\s*&&\s*\(?\s*url\.includes\(/.test(line)) found.push(`${relative(root, path)}:${i + 1}`)
      })
    }
  }
  assert.deepEqual(found, [], 'use isGatedTileUrl(url, apiBaseAbsolute(), kinds) instead')
})
