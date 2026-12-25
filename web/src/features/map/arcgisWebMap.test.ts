/// <reference types="node" />
import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  WebMapImportError,
  classifyHost,
  cleanAddress,
  cleanText,
  extentTo4326,
  finishWebMapImport,
  parseWebMapAddress,
  planWebMapImport,
  reportText,
  scaleRangeToZoom,
  scaleToZoom,
  simpleConditions,
  tileProblem,
  viewForExtent,
  type LayerFacts,
} from './arcgisWebMap.ts'
import { BASEMAP_LABELS, type Basemap } from './basemapNames.ts'

// Every document here is made up. The hosts are the reserved example names; no real map, place or
// organization is named.

const FS = 'https://gis.example.org/arcgis/rest/services/Works/FeatureServer'

let n = 0
const newId = (): string => 'ext_' + (n++).toString(16).padStart(8, '0')

const featureFacts = (over: Partial<Extract<LayerFacts, { ok: true }>> = {}): LayerFacts => ({
  ok: true,
  geometryType: 'esriGeometryPolygon',
  supportsGeojson: true,
  fields: [{ name: 'OBJECTID' }, { name: 'ZONE_CODE' }, { name: 'Owner_Name' }, { name: 'ACRES' }],
  ...over,
})

function importOf(doc: unknown, facts: Record<string, LayerFacts> = {}, item = {}) {
  const plan = planWebMapImport(doc, item)
  return { plan, out: finishWebMapImport(plan, facts, newId) }
}

// --- documents that are not a web map --------------------------------------------------------------

test('a document that is not a web map is refused with a sentence', () => {
  for (const bad of [null, 'text', 42, [], { values: [] }, { operationalLayers: 'no' }, { operationalLayers: {} }]) {
    assert.throws(() => planWebMapImport(bad), WebMapImportError)
  }
})

test("ArcGIS's error answer for a map that is not shared is refused as such", () => {
  assert.throws(
    () => planWebMapImport({ error: { code: 403, message: 'You do not have permissions to access this resource' } }),
    /may not be shared with everyone/,
  )
})

test('entries that are not objects are passed over, not fatal', () => {
  const { out } = importOf({ operationalLayers: [null, 7, 'x', []] })
  assert.equal(out.definition.operationalLayers.length, 0)
  assert.equal(out.report.counts.layers, 0)
})

test('a document listing thousands of layers is refused, not walked', () => {
  const many = Array.from({ length: 2100 }, (_, i) => ({ layerType: 'ArcGISFeatureLayer', url: `${FS}/${i}`, title: `L${i}` }))
  assert.throws(() => planWebMapImport({ operationalLayers: many }), /more layers than a map holds/)
})

test('groups nested without end are refused', () => {
  let doc: Record<string, unknown> = { layerType: 'ArcGISFeatureLayer', url: `${FS}/0` }
  for (let i = 0; i < 30; i++) doc = { layerType: 'GroupLayer', title: `g${i}`, layers: [doc] }
  assert.throws(() => planWebMapImport({ operationalLayers: [doc] }), /too deeply/)
})

// --- addresses ---------------------------------------------------------------------------------------

test('only plain http and https addresses are kept', () => {
  for (const bad of ['javascript:alert(1)', 'data:text/html,<script>1</script>', 'file:///etc/passwd', 'ftp://gis.example.org/a', 'blob:https://gis.example.org/x', '', '   ', 7, null]) {
    assert.equal(cleanAddress(bad, 'This layer').url, null, String(bad))
  }
  assert.equal(cleanAddress(`${FS}/0`, 'This layer').url, `${FS}/0`)
  assert.equal(cleanAddress('//gis.example.org/a/FeatureServer/0', 'This layer').url, 'https://gis.example.org/a/FeatureServer/0')
})

test('an address with a user name or password is refused', () => {
  const c = cleanAddress('https://crew:hunter2@gis.example.org/arcgis/rest/services/A/FeatureServer/0', 'This layer')
  assert.equal(c.url, null)
  assert.match(c.lines[0].text, /user name or password/)
  assert.doesNotMatch(JSON.stringify(c), /hunter2/)
})

test("addresses on this computer and link-local addresses are refused, however they are spelled", () => {
  for (const bad of [
    'http://localhost:8080/a', 'http://app.localhost/a', 'http://127.0.0.1/a', 'http://127.9.9.9/a',
    'http://2130706433/a', 'http://0x7f.0.0.1/a', 'http://0177.0.0.1/a', 'http://0.0.0.0/a',
    'http://169.254.169.254/latest/meta-data/', 'http://[::1]/a', 'http://[::ffff:127.0.0.1]/a',
    'http://[fe80::1]/a', 'http://metadata.cloud.internal/computeMetadata/v1/',
  ]) {
    assert.equal(cleanAddress(bad, 'This layer').url, null, bad)
  }
})

test('an inside-network address is kept and marked', () => {
  for (const inside of ['http://10.1.2.3/a', 'http://192.168.4.20/a', 'http://172.20.0.5/a', 'http://gisserver/a', 'https://gis.city.local/a', 'http://[fd00::5]/a']) {
    const c = cleanAddress(inside, 'This layer')
    assert.notEqual(c.url, null, inside)
    assert.equal(c.inside, true, inside)
  }
  assert.equal(cleanAddress('https://gis.example.org/a', 'This layer').inside, false)
  assert.equal(classifyHost('172.32.0.1'), null) // just outside the private range
})

test('a sign-in token is taken out of an address and never kept', () => {
  const c = cleanAddress('https://tiles.example.net/t/{z}/{x}/{y}.png?token=SECRETTOKEN123&style=a', 'This layer')
  assert.equal(c.url, 'https://tiles.example.net/t/{z}/{x}/{y}.png?style=a')
  assert.match(c.lines[0].text, /sign-in token/)
  assert.doesNotMatch(JSON.stringify(c), /SECRETTOKEN123/)
  const only = cleanAddress('https://gis.example.org/a.geojson?Token=abc', 'This layer')
  assert.equal(only.url, 'https://gis.example.org/a.geojson')
})

test('a key in an address is kept and named in the report without its value', () => {
  const c = cleanAddress('https://tiles.example.net/t/{z}/{x}/{y}.png?apikey=K-9-SECRET', 'This layer')
  assert.equal(c.url, 'https://tiles.example.net/t/{z}/{x}/{y}.png?apikey=K-9-SECRET')
  assert.equal(c.lines.length, 1)
  assert.match(c.lines[0].text, /carries a key \(“apikey”\)/)
  assert.doesNotMatch(c.lines[0].text, /K-9-SECRET/)
})

test('an address with control characters, spaces or too many characters is refused', () => {
  assert.equal(cleanAddress('https://gis.example.org/a b', 'This layer').url, null)
  assert.equal(cleanAddress('https://gis.example.org/a\nb', 'This layer').url, null)
  assert.equal(cleanAddress('https://gis.example.org/' + 'a'.repeat(2001), 'This layer').url, null)
})

test("a marker or an escape in the server's name is refused, so the server listed is the server asked", () => {
  for (const bad of [
    'http://127.0.0.{z}:8080/x?c={x}&r={y}', 'http://169.254.169.0x{prefix}/a', 'http://127.0.0.1{ratio}/t/{z}/{x}/{y}',
    'https://{.evil.example/}.good.example/a/FeatureServer/0', 'https://tiles.{z}.example.net/{x}/{y}.png',
  ]) {
    assert.equal(cleanAddress(bad, 'This layer').url, null, bad)
  }
  // The same markers in the path are what a tile address is made of.
  assert.equal(cleanAddress('https://tiles.example.net/{z}/{x}/{y}.png', 'This layer').url, 'https://tiles.example.net/{z}/{x}/{y}.png')
  const plan = planWebMapImport({
    operationalLayers: [
      { layerType: 'WebTiledLayer', title: 'Hidden loopback', templateUrl: 'http://127.0.0.{level}:8080/x?c={col}&r={row}' },
      { layerType: 'WebTiledLayer', title: 'Honest', templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png' },
    ],
  })
  assert.deepEqual(plan.hosts.map((h) => h.host), ['tiles.example.net'])
  assert.deepEqual(plan.layers.map((l) => l.externalKind), ['xyz', null])
})

test('an address is kept only in its ordinary spelling, which is the one the save accepts', () => {
  assert.equal(cleanAddress('HTTPS://gis.example.org/A/FeatureServer/0', 'This layer').url, 'https://gis.example.org/A/FeatureServer/0')
  assert.equal(cleanAddress('Http://gis.example.org/a', 'This layer').url, 'http://gis.example.org/a')
  for (const odd of ['https:gis.example.org/a', 'https:\\\\gis.example.org\\a', 'https:/gis.example.org/a', 'https:///gis.example.org/a']) {
    assert.equal(cleanAddress(odd, 'This layer').url, null, odd)
  }
})

test('a sign-in token is found under an escaped name too', () => {
  const c = cleanAddress('https://gis.example.org/a.geojson?%74oken=SECRETTOKEN123&x=1', 'This layer')
  assert.equal(c.url, 'https://gis.example.org/a.geojson?x=1')
  assert.doesNotMatch(JSON.stringify(c), /SECRETTOKEN123/)
  assert.equal(cleanAddress('https://gis.example.org/a.geojson?%ZZ=1', 'This layer').url, 'https://gis.example.org/a.geojson?%ZZ=1')
})

test('a kind or geometry named after something every object has is just an unknown name', () => {
  const { out } = importOf(
    {
      operationalLayers: [
        { layerType: '__proto__', title: 'P', url: 'https://gis.example.org/p' },
        { layerType: 'constructor', title: 'C', url: 'https://gis.example.org/c' },
        { layerType: 'ArcGISFeatureLayer', title: 'G', url: `${FS}/0` },
      ],
    },
    { L0: featureFacts({ geometryType: 'toString' }) },
  )
  assert.equal(out.definition.operationalLayers.length, 0)
  for (const layer of out.report.layers) assert.equal(typeof layer.sourceKind, 'string')
  const text = reportText('T', out.report)
  assert.match(text, /does not read \(__proto__\)/)
  assert.match(text, /does not read \(constructor\)/)
  assert.match(text, /no shapes Talus draws/)
})

test("other names a computer has for itself are refused; a backslash or a bare @ is too", () => {
  for (const bad of [
    'http://localhost.localdomain:8080/{z}/{x}/{y}', 'http://ip6-localhost:8080/a', 'http://ip6-loopback/a', 'http://localhost6/a',
    'https://good.example\\@elsewhere.example/{z}/{x}/{y}', 'https://gis.example.org\\a', 'https://@gis.example.org/a', 'https://:@gis.example.org/a',
  ]) {
    assert.equal(cleanAddress(bad, 'This layer').url, null, bad)
  }
  // An @ after the path has begun is part of the path.
  assert.equal(cleanAddress('https://gis.example.org/a/@b.geojson', 'This layer').url, 'https://gis.example.org/a/@b.geojson')
})

test('a tiled service whose tile address would be longer than a map keeps is left out, not saved too long', () => {
  const long = 'https://gis.example.org/' + 'a'.repeat(1966) + '/MapServer'
  assert.equal(long.length, 2000)
  const { out } = importOf({ operationalLayers: [{ layerType: 'ArcGISTiledMapServiceLayer', title: 'T', url: long }] }, { L0: { ok: true, tileWkid: 102100 } })
  assert.equal(out.definition.operationalLayers.length, 0)
  assert.match(reportText('T', out.report), /tile address is longer than Talus keeps/)
  for (const op of out.definition.operationalLayers) assert.ok((op.url ?? '').length <= 2000)
})

test("a key on a service's address is not kept, and the report says the parameters were left out", () => {
  const { out } = importOf(
    { operationalLayers: [{ layerType: 'ArcGISFeatureLayer', title: 'F', url: `${FS}/0?key=K-9-SECRET&token=T0K` }] },
    { L0: featureFacts() },
  )
  assert.equal(out.definition.operationalLayers[0].url, `${FS}/0`)
  const text = reportText('T', out.report)
  assert.doesNotMatch(text, /Anyone who can open the map can read it/)
  assert.match(text, /parameters after its address were left out/)
  assert.doesNotMatch(JSON.stringify(out), /K-9-SECRET|T0K/)
})

test('a web tiled layer that needs a subdomain and names none usable is left out', () => {
  const { out } = importOf({
    operationalLayers: [
      { layerType: 'WebTiledLayer', title: 'None', templateUrl: 'https://{subDomain}.tiles.example.net/{level}/{col}/{row}.png' },
      { layerType: 'WebTiledLayer', title: 'Odd', templateUrl: 'https://{subDomain}.tiles.example.net/{level}/{col}/{row}.png', subDomains: ['a.b/c', 7] },
    ],
  })
  assert.equal(out.definition.operationalLayers.length, 0)
  assert.match(reportText('T', out.report), /needs a subdomain/)
})

test('every control character becomes a space, so a title of only those is no title', () => {
  assert.equal(cleanText('\u0085', 80), '')
  assert.equal(cleanText(' \u0085 ', 80), '')
  assert.equal(cleanText('a\u0085b\u009fc\u007fd', 80), 'a b c d')
  const { out } = importOf({ operationalLayers: [{ layerType: 'WebTiledLayer', title: '\u0085', templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png' }], bookmarks: [{ name: '\u0085', extent: { xmin: -10, ymin: 40, xmax: -9, ymax: 41, spatialReference: { wkid: 4326 } } }] })
  assert.equal(out.definition.operationalLayers[0].title, 'Untitled web tiled layer')
  assert.equal(out.definition.bookmarks?.length, 0)
})

test('a line shown after "Came across" does not say it again', () => {
  const box = { xmin: -10, ymin: 40, xmax: -9, ymax: 41, spatialReference: { wkid: 4326 } }
  const { out } = importOf(
    {
      operationalLayers: [{
        layerType: 'ArcGISFeatureLayer', title: 'Z', url: `${FS}/0`, minScale: 72223.819286, showLabels: true,
        layerDefinition: { definitionExpression: 'ACRES > 1', drawingInfo: { renderer: { type: 'simple', symbol: { type: 'esriSMS', color: [1, 2, 3, 255] } }, labelingInfo: [{ labelExpression: '[ZONE_CODE]' }] } },
        popupInfo: { title: '{ZONE_CODE}', fieldInfos: [{ fieldName: 'ACRES', visible: true }] },
      }],
      initialState: { viewpoint: { targetGeometry: box } },
      bookmarks: [{ name: 'B', extent: box }],
    },
    { L0: featureFacts({ copyright: 'Example County GIS' }) },
  )
  const text = reportText('T', out.report)
  assert.equal((text.match(/Came across:/g) ?? []).length >= 7, true)
  assert.doesNotMatch(text, /Came across: [^\n]*came across/i)
  assert.match(text, /Came across: 1 bookmark, as a centre and a zoom\./)
})

test('a text is cut by whole characters', () => {
  assert.equal(cleanText('ab\ud83d', 80), 'ab') // half a character by itself is dropped
  assert.equal(cleanText('a\ude00b😀', 80), 'ab😀')
  const cut = cleanText('a'.repeat(79) + '😀' + 'tail', 80)
  assert.equal(Array.from(cut).length, 80)
  assert.ok(cut.endsWith('😀'))
  assert.equal(Array.from(cleanText('😀'.repeat(100), 80)).length, 80)
})

test("a layer whose address is on this Talus server's own host is left out, whatever the path", () => {
  const doc = {
    operationalLayers: [
      { layerType: 'ArcGISFeatureLayer', title: 'Elsewhere', url: `${FS}/0` },
      { layerType: 'WebTiledLayer', title: 'Own API', templateUrl: 'https://talus.example.org/api/v1/me/layers?a=/tiles/&l={level}&c={col}&r={row}' },
      { layerType: 'WebTiledLayer', title: 'Own API, capitals', templateUrl: 'https://TALUS.Example.org/api/v1/tiles/x/{level}/{col}/{row}.pbf' },
      { layerType: 'ArcGISFeatureLayer', title: 'Own door', url: 'https://api.talus.example.org:8443/arcgis/rest/services/a/FeatureServer/0' },
    ],
  }
  const plan = planWebMapImport(doc, {}, true, ['talus.example.org', 'API.talus.example.org:8443'])
  assert.deepEqual(plan.hosts.map((h) => h.host), ['gis.example.org'])
  assert.deepEqual(plan.layers.map((l) => l.externalKind !== null), [false, false, false, true])
  const out = finishWebMapImport(plan, { L3: featureFacts() }, newId)
  assert.equal(out.definition.operationalLayers.length, 1)
  assert.match(reportText('T', out.report), /Its address is on this Talus server/)
  // More than one dot at the end, and an IPv4 address written as IPv6, are the same server too.
  const odd = {
    operationalLayers: [
      { layerType: 'WebTiledLayer', title: 'Two dots', templateUrl: 'https://talus.example.org../t/{level}/{col}/{row}.png' },
      { layerType: 'WebTiledLayer', title: 'Four as six', templateUrl: 'https://[::ffff:192.168.1.75]/t/{level}/{col}/{row}.png' },
      { layerType: 'WebTiledLayer', title: 'Four as six, port', templateUrl: 'https://[::ffff:c0a8:14b]:8443/t/{level}/{col}/{row}.png' },
      { layerType: 'WebTiledLayer', title: 'Another address', templateUrl: 'https://[::ffff:192.168.1.76]/t/{level}/{col}/{row}.png' },
    ],
  }
  assert.deepEqual(
    planWebMapImport(odd, {}, true, ['talus.example.org', '192.168.1.75', '192.168.1.75:8443']).layers.map((l) => l.externalKind),
    ['xyz', null, null, null], // layers are listed top first: only "Another address" is kept
  )
  // A full name may end in a dot, on either side, with or without a port: it is the same server.
  const dotted = {
    operationalLayers: [
      { layerType: 'WebTiledLayer', title: 'Dot', templateUrl: 'https://talus.example.org./api/v1/tiles/x/{level}/{col}/{row}.pbf' },
      { layerType: 'WebTiledLayer', title: 'Dot and port', templateUrl: 'https://api.talus.example.org.:8443/t/{level}/{col}/{row}.png' },
    ],
  }
  assert.deepEqual(planWebMapImport(dotted, {}, true, ['talus.example.org', 'api.talus.example.org:8443']).layers.map((l) => l.externalKind), [null, null])
  assert.deepEqual(planWebMapImport(doc, {}, true, ['Talus.Example.Org.', 'api.talus.example.org.:8443']).layers.map((l) => l.externalKind !== null), [false, false, false, true])
  // The same name on another port is another server; with no own hosts named, nothing is refused for it.
  assert.equal(planWebMapImport(doc, {}, true, ['talus.example.org:9000']).layers.filter((l) => l.externalKind !== null).length, 4)
  assert.equal(planWebMapImport(doc).layers.filter((l) => l.externalKind !== null).length, 4)
})

test('a layer with a hostile address is left out and the rest of the map comes across', () => {
  const { out, plan } = importOf(
    {
      operationalLayers: [
        { layerType: 'ArcGISFeatureLayer', title: 'Good', url: `${FS}/0` },
        { layerType: 'ArcGISFeatureLayer', title: 'Script', url: 'javascript:alert(document.cookie)//FeatureServer/0' },
        { layerType: 'ArcGISFeatureLayer', title: 'Own machine', url: 'http://127.0.0.1:8000/arcgis/rest/services/A/FeatureServer/0' },
        { layerType: 'WebTiledLayer', title: 'Password', templateUrl: 'https://u:p@tiles.example.net/{level}/{col}/{row}.png' },
      ],
    },
    { L3: featureFacts() },
  )
  assert.deepEqual(plan.hosts.map((h) => h.host), ['gis.example.org'])
  assert.equal(out.definition.operationalLayers.length, 1)
  assert.equal(out.definition.operationalLayers[0].title, 'Good')
  assert.equal(out.report.counts.leftOut, 3)
  for (const op of out.definition.operationalLayers) assert.match(op.url ?? '', /^https:\/\/gis\.example\.org\//)
})

test('the host list names each server once, and marks inside and http ones', () => {
  const plan = planWebMapImport({
    operationalLayers: [
      { layerType: 'ArcGISFeatureLayer', url: `${FS}/0` },
      { layerType: 'ArcGISFeatureLayer', url: `${FS}/1` },
      { layerType: 'ArcGISFeatureLayer', url: 'http://10.0.0.8/arcgis/rest/services/In/MapServer/2' },
      { layerType: 'WebTiledLayer', templateUrl: 'https://{subDomain}.tiles.example.net/{level}/{col}/{row}.png', subDomains: ['a', 'b'] },
    ],
  })
  const hosts = Object.fromEntries(plan.hosts.map((h) => [h.host, h]))
  assert.deepEqual(Object.keys(hosts).sort(), ['10.0.0.8', 'a.tiles.example.net', 'gis.example.org'])
  assert.equal(hosts['gis.example.org'].layers, 2)
  assert.equal(hosts['10.0.0.8'].inside, true)
  assert.equal(hosts['10.0.0.8'].blocked, true) // plain http under an https page
  assert.equal(hosts['gis.example.org'].blocked, false)
})

// --- layers ----------------------------------------------------------------------------------------

test('layers come across top first, and a group is flattened in place', () => {
  const { out } = importOf(
    {
      operationalLayers: [
        { layerType: 'ArcGISFeatureLayer', title: 'Bottom', url: `${FS}/0` },
        {
          layerType: 'GroupLayer', title: 'Utilities', visibility: false,
          layers: [
            { layerType: 'ArcGISFeatureLayer', title: 'Mains', url: `${FS}/1` },
            { layerType: 'ArcGISFeatureLayer', title: 'Valves', url: `${FS}/2` },
          ],
        },
        { layerType: 'ArcGISFeatureLayer', title: 'Top', url: `${FS}/3`, visibility: false },
      ],
    },
    { L0: featureFacts(), L1: featureFacts(), L2: featureFacts(), L3: featureFacts() },
  )
  const ops = out.definition.operationalLayers
  assert.deepEqual(ops.map((o) => o.title), ['Top', 'Valves', 'Mains', 'Bottom'])
  assert.deepEqual(ops.map((o) => o.visible), [false, false, false, true]) // a hidden group hides its layers
  assert.match(out.report.layers[1].lines.map((l) => l.text).join(' '), /group “Utilities”/)
  for (const op of ops) {
    assert.equal(op.kind, 'external')
    assert.match(op.externalId ?? '', /^ext_[0-9a-f]{8}$/)
  }
})

test('a feature layer becomes a reference with its filter, zoom range, pop-up, labels and colour', () => {
  const { out } = importOf(
    {
      operationalLayers: [
        {
          layerType: 'ArcGISFeatureLayer', title: '  Zoning  ', url: `${FS}/4/`, opacity: 1,
          minScale: 72223.819286, maxScale: 2256.994353,
          showLabels: true,
          layerDefinition: {
            definitionExpression: "ZONE_CODE <> 'ROW'",
            drawingInfo: {
              renderer: { type: 'simple', symbol: { type: 'esriSFS', color: [0, 0, 0, 0], outline: { type: 'esriSLS', color: [200, 30, 40, 255] } } },
              labelingInfo: [{
                labelExpressionInfo: { expression: '$feature.zone_code' }, minScale: 36111.909643,
                symbol: { color: [10, 20, 30, 255], haloColor: [255, 255, 255, 255], font: { size: 9, weight: 'bold' } },
              }],
            },
          },
          popupInfo: {
            title: '{owner_name}',
            fieldInfos: [
              { fieldName: 'ACRES', visible: true },
              { fieldName: 'OBJECTID', visible: false },
              { fieldName: 'zone_code', visible: true },
              { fieldName: 'expression/expr0', visible: true },
              { fieldName: 'GONE_FIELD', visible: true },
            ],
            expressionInfos: [{ name: 'expr0', expression: 'Upper($feature.ZONE_CODE)' }],
            description: '<b>Hello</b>',
          },
        },
      ],
    },
    { L0: featureFacts() },
  )
  const op = out.definition.operationalLayers[0]
  assert.equal(op.title, 'Zoning')
  assert.equal(op.externalKind, 'arcgis-feature')
  assert.equal(op.url, `${FS}/4`)
  assert.equal(op.where, "ZONE_CODE <> 'ROW'")
  assert.equal(op.geometryType, 'polygon')
  assert.equal(op.color, '#c81e28') // an outline-only polygon gives its outline's colour
  assert.equal(op.visibleMinZoom, 12)
  assert.equal(op.visibleMaxZoom, 17.01)
  assert.deepEqual(op.popup, { enabled: true, titleField: 'Owner_Name', fields: [{ name: 'ACRES' }, { name: 'ZONE_CODE' }] })
  assert.deepEqual(op.labels, { field: 'ZONE_CODE', size: 12, color: '#0a141e', haloColor: '#ffffff', bold: true, minZoom: 13 })
  assert.equal(op.opacity, undefined)
  const text = out.report.layers[0].lines.map((l) => l.text).join('\n')
  assert.match(text, /Arcade expression/)
  assert.match(text, /custom text/)
  assert.match(text, /1 pop-up field: the layer's server lists no such field/)
})

test("a pop-up's title keeps its one field; fixed words alone fall back to the layer's name without a line", () => {
  const layer = (title: string, popupTitle: string) => ({ layerType: 'ArcGISFeatureLayer', title, url: `${FS}/0`, popupInfo: { title: popupTitle } })
  const linesOf = (popupTitle: string) => {
    const { out } = importOf({ operationalLayers: [layer('Zoning', popupTitle)] }, { L0: featureFacts() })
    return { popup: out.definition.operationalLayers[0].popup, text: out.report.layers[0].lines.map((l) => l.text).join(' ') }
  }
  const mixed = linesOf('Zone: {zone_code}')
  assert.equal(mixed.popup?.titleField, 'ZONE_CODE')
  assert.match(mixed.text, /keeps the field “ZONE_CODE”.*fixed words around it were left out/)
  const plain = linesOf('zoning') // what ArcGIS writes by default: the layer's own name
  assert.equal(plain.popup?.titleField, undefined)
  assert.doesNotMatch(plain.text, /title/)
  assert.match(linesOf('Parcels of the county').text, /fixed words of its own/)
  assert.match(linesOf('{ZONE_CODE} / {ACRES}').text, /joins several fields or uses an expression/)
  assert.match(linesOf('{expression/expr0}').text, /joins several fields or uses an expression/)
  assert.match(linesOf('{NO_SUCH_FIELD}').text, /title is a field the layer does not have/)
  // Talus titles these its own way, which is not the layer's name: no line may say that it is.
  for (const title of ['Parcels of the county', '{ZONE_CODE} / {ACRES}', '{expression/expr0}', '{NO_SUCH_FIELD}']) {
    assert.match(linesOf(title).text, /\. Talus gives the pop-up a title of its own, which you can change under Popup\./)
    assert.doesNotMatch(linesOf(title).text, /titled with the layer's name/)
  }
})

test('attachments, formats and renamed fields are reported only where the map really loses one', () => {
  const doc = (fieldInfos: unknown[]) => ({
    operationalLayers: [{ layerType: 'ArcGISFeatureLayer', title: 'Signs', url: `${FS}/0`, popupInfo: { title: 'Signs', showAttachments: true, fieldInfos } }],
  })
  const text = (fieldInfos: unknown[], facts: LayerFacts) => importOf(doc(fieldInfos), { L0: facts }).out.report.layers[0].lines.map((l) => l.text).join(' ')
  const fields = [{ name: 'ACRES', alias: 'Acres' }, { name: 'ZONE_CODE', alias: 'Zone' }]
  // ArcGIS's defaults: attachments switched on, each label a copy of the server's display name.
  const quiet = text([{ fieldName: 'ACRES', label: 'Acres', visible: true }, { fieldName: 'ZONE_CODE', label: 'Zone', visible: true }], featureFacts({ fields }))
  assert.doesNotMatch(quiet, /Attachments|new name|formats/)
  assert.match(text([], featureFacts({ fields, hasAttachments: true })), /Attachments in the pop-up\./)
  assert.match(text([{ fieldName: 'ACRES', label: 'Size of lot', visible: true }], featureFacts({ fields })), /The new name the map gives 1 field is not kept\./)
  assert.match(text([{ fieldName: 'ACRES', label: 'Acres', visible: true, format: { places: 2 } }], featureFacts({ fields })), /Number and date formats/)
  // A format on a field the pop-up hides is no loss.
  assert.doesNotMatch(text([{ fieldName: 'ACRES', label: 'Acres', visible: false, format: { places: 2 } }], featureFacts({ fields })), /formats/)
})

test("a layer's filter typed over several lines comes across as one line; one too long is left out", () => {
  const withWhere = (definitionExpression: string) =>
    importOf({ operationalLayers: [{ layerType: 'ArcGISFeatureLayer', title: 'S', url: `${FS}/0`, layerDefinition: { definitionExpression } }] }, { L0: featureFacts() }).out
  assert.equal(withWhere("ZONE_CODE = 'R1'\n  AND ACRES > 2").definition.operationalLayers[0].where, "ZONE_CODE = 'R1' AND ACRES > 2")
  assert.equal(withWhere('1=1').definition.operationalLayers[0].where, undefined)
  const long = withWhere('ACRES > 0 OR '.repeat(200) + 'ACRES > 1')
  assert.equal(long.definition.operationalLayers[0].where, undefined)
  assert.match(long.report.layers[0].lines.map((l) => l.text).join(' '), /filter: it is longer than Talus keeps/)
})

test('a line that says something was left out does not say "Left out" twice', () => {
  const { out } = importOf(
    { operationalLayers: [{ layerType: 'WMS', title: 'W', url: 'https://gis.example.org/wms' }, { layerType: 'ArcGISFeatureLayer', title: 'S', url: `${FS}/1` }, { layerType: 'ArcGISFeatureLayer', title: 'J', url: 'javascript:1' }] },
    {},
  )
  const text = reportText('T', out.report)
  assert.doesNotMatch(text, /Left out: Left out/)
  assert.doesNotMatch(text, /Left out: [^\n]*left out/i)
  assert.match(text, /Left out: It is a WMS layer/)
  assert.match(text, /Left out: Its server could not be read/)
  assert.match(text, /Left out: Its address is not a web address/)
})

test('colours by category and by number range arrive as one colour, and the report says how to keep them', () => {
  const { out } = importOf(
    {
      operationalLayers: [
        { layerType: 'ArcGISFeatureLayer', title: 'By range', url: `${FS}/1`, layerDefinition: { drawingInfo: { renderer: { type: 'classBreaks', field: 'ACRES', classBreakInfos: [{}, {}, {}] } } } },
        { layerType: 'ArcGISFeatureLayer', title: 'By category', url: `${FS}/0`, layerDefinition: { drawingInfo: { renderer: { type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: [{}, {}] } } } },
      ],
    },
    { L0: featureFacts(), L1: featureFacts() },
  )
  const [cat, range] = out.report.layers
  assert.match(cat.lines.map((l) => l.text).join(' '), /coloured by category in ArcGIS \(2 categories on “ZONE_CODE”\).*copy the layer into Talus/)
  assert.match(range.lines.map((l) => l.text).join(' '), /coloured by number range in ArcGIS \(3 ranges on “ACRES”\).*copy the layer into Talus/)
  for (const op of out.definition.operationalLayers) assert.match(op.color ?? '', /^#[0-9a-f]{6}$/)
})

test("the server's own drawing is used when the map carries none", () => {
  const { out } = importOf(
    { operationalLayers: [{ layerType: 'ArcGISFeatureLayer', title: 'Hydrants', url: `${FS}/0` }] },
    { L0: featureFacts({ geometryType: 'esriGeometryPoint', renderer: { type: 'simple', symbol: { type: 'esriSMS', color: [255, 0, 0, 255] } } }) },
  )
  assert.equal(out.definition.operationalLayers[0].color, '#ff0000')
  assert.equal(out.definition.operationalLayers[0].geometryType, 'point')
})

test('a layer whose server cannot be read, or cannot answer in GeoJSON, is left out with the reason', () => {
  const { out } = importOf(
    {
      operationalLayers: [
        { layerType: 'ArcGISFeatureLayer', title: 'Old server', url: `${FS}/0` },
        { layerType: 'ArcGISFeatureLayer', title: 'Secured', url: `${FS}/1` },
        { layerType: 'ArcGISFeatureLayer', title: 'A table', url: `${FS}/2` },
        { layerType: 'ArcGISFeatureLayer', title: 'Never asked', url: `${FS}/3` },
      ],
    },
    {
      L3: featureFacts({ supportsGeojson: false }),
      L2: { ok: false, reason: 'Token Required' },
      L1: featureFacts({ geometryType: undefined }),
    },
  )
  assert.equal(out.definition.operationalLayers.length, 0)
  const why = out.report.layers.map((l) => l.lines.map((x) => x.text).join(' '))
  assert.match(why[0], /could not be read \(no answer\)/)
  assert.match(why[1], /no shapes Talus draws/)
  assert.match(why[2], /could not be read \(Token Required\).*sign-in/)
  assert.match(why[3], /cannot answer in GeoJSON/)
})

test('kinds Talus has no reference layer for are left out by name', () => {
  const { out } = importOf({
    operationalLayers: [
      { layerType: 'VectorTileLayer', title: 'VT', styleUrl: 'https://tiles.example.net/style.json' },
      { layerType: 'WMS', title: 'W', url: 'https://gis.example.org/wms' },
      { layerType: 'CSV', title: 'C', url: 'https://gis.example.org/a.csv' },
      { layerType: 'KML', title: 'K', url: 'https://gis.example.org/a.kml' },
      { layerType: 'ArcGISFeatureLayer', title: 'Notes', featureCollection: { layers: [] } },
      { layerType: 'SomethingNew<script>', title: 'X', url: 'https://gis.example.org/x' },
      { title: 'No kind at all' },
    ],
  })
  assert.equal(out.definition.operationalLayers.length, 0)
  const text = reportText('T', out.report)
  assert.match(text, /vector tile layer/)
  assert.match(text, /WMS layer/)
  assert.match(text, /a CSV file by address\. Import the file instead \(Catalog → Import → A file\)\./)
  assert.match(text, /a KML layer\. Import the KML file instead \(Catalog → Import → A file\)\./)
  assert.match(text, /held inside the map itself/)
  assert.match(text, /does not say what kind of layer/)
})

test('map, image, tiled and web tiled services become picture references', () => {
  const svc = 'https://gis.example.org/arcgis/rest/services'
  const { out } = importOf(
    {
      operationalLayers: [
        { layerType: 'WebTiledLayer', title: 'Web tiles', templateUrl: 'https://{subDomain}.tiles.example.net/{level}/{col}/{row}.png', subDomains: ['a', 'b'], opacity: 0.4 },
        { layerType: 'ArcGISTiledMapServiceLayer', title: 'State plane cache', url: `${svc}/Old/MapServer` },
        { layerType: 'ArcGISTiledMapServiceLayer', title: 'Mercator cache', url: `${svc}/Base/MapServer` },
        { layerType: 'ArcGISImageServiceLayer', title: 'Aerials', url: `${svc}/Aerials/ImageServer`, opacity: 0.5, renderingRule: { rasterFunction: 'x' } },
        { layerType: 'ArcGISMapServiceLayer', title: 'Dynamic', url: `${svc}/Dyn/MapServer/`, visibleLayers: [1, 2] },
        { title: 'Old style, no layerType', url: `${svc}/Legacy/MapServer` },
      ],
    },
    {
      L0: { ok: true, canExport: true }, L1: { ok: true, canExport: true }, L2: { ok: true, canExport: true },
      L3: { ok: true, tileWkid: 102100, canExport: false }, L4: { ok: true, tileWkid: 32615, canExport: true },
    },
  )
  const by = Object.fromEntries(out.definition.operationalLayers.map((o) => [o.title, o]))
  assert.equal(by['Dynamic'].externalKind, 'arcgis-image')
  assert.equal(by['Dynamic'].url, `${svc}/Dyn/MapServer`)
  assert.equal(by['Aerials'].opacity, 0.5)
  assert.equal(by['Mercator cache'].externalKind, 'xyz')
  assert.equal(by['Mercator cache'].url, `${svc}/Base/MapServer/tile/{z}/{y}/{x}`)
  assert.equal(by['State plane cache'].externalKind, 'arcgis-image') // not Mercator: drawn on request instead
  assert.equal(by['Web tiles'].externalKind, 'xyz')
  assert.equal(by['Web tiles'].url, 'https://a.tiles.example.net/{z}/{x}/{y}.png')
  assert.equal(by['Web tiles'].opacity, 0.4)
  assert.equal(by['Old style, no layerType'].externalKind, 'arcgis-image')
  const text = reportText('T', out.report)
  assert.match(text, /choice of which sublayers/)
  assert.match(text, /rendering, mosaic or band settings/)
})

test('a web tiled layer that is not Web Mercator, or has no markers, is left out', () => {
  const { out } = importOf({
    operationalLayers: [
      { layerType: 'WebTiledLayer', title: 'A', templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png', tileInfo: { spatialReference: { wkid: 32615 } } },
      { layerType: 'WebTiledLayer', title: 'B', templateUrl: 'https://tiles.example.net/flat.png' },
    ],
  })
  assert.equal(out.definition.operationalLayers.length, 0)
})

test('a map never holds more than 200 layers; the rest are named as left out', () => {
  const many = Array.from({ length: 205 }, (_, i) => ({ layerType: 'WebTiledLayer', title: `T${i}`, templateUrl: `https://tiles.example.net/${i}/{level}/{col}/{row}.png` }))
  const { out } = importOf({ operationalLayers: many })
  assert.equal(out.definition.operationalLayers.length, 200)
  assert.equal(out.report.counts.leftOut, 5)
  assert.equal(out.definition.operationalLayers[0].title, 'T204') // the top of the ArcGIS map is kept
})

// --- texts -------------------------------------------------------------------------------------------

test('texts are cut to the map\'s own limits and lose control characters; markup stays plain text', () => {
  assert.equal(cleanText('a\u0000b\tc\n d', 50), 'a b c d')
  assert.equal(cleanText('x'.repeat(300), 80).length, 80)
  assert.equal(cleanText(42, 80), '')
  const { out } = importOf(
    { operationalLayers: [{ layerType: 'WebTiledLayer', title: '<img src=x onerror=alert(1)>' + 'y'.repeat(200), templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png' }] },
    {},
    { title: 'T'.repeat(500), snippet: 'Line one\r\nLine two' },
  )
  assert.equal(out.title.length, 200)
  assert.equal(out.description, 'Line one Line two')
  assert.equal(out.definition.operationalLayers[0].title?.length, 80)
  assert.ok(out.definition.operationalLayers[0].title?.startsWith('<img src=x')) // kept as text; the screen shows it as text
})

test("credit text goes into the description as plain text, once each", () => {
  const { out } = importOf(
    { operationalLayers: [{ layerType: 'ArcGISFeatureLayer', url: `${FS}/0` }, { layerType: 'ArcGISFeatureLayer', url: `${FS}/1` }] },
    { L0: featureFacts({ copyright: 'Example County GIS' }), L1: featureFacts({ copyright: 'Example County GIS' }) },
    { snippet: 'Zoning.' },
  )
  assert.equal(out.description, 'Zoning. Credits: Example County GIS')
})

// --- view, bookmarks, basemap -----------------------------------------------------------------------

test('a scale is the zoom that draws it; a scale range becomes a zoom range', () => {
  assert.equal(Math.round(scaleToZoom(591657527.591555 / 2 ** 13) * 1000) / 1000, 12)
  assert.deepEqual(scaleRangeToZoom(0, 0), { min: null, max: null, bad: false })
  assert.deepEqual(scaleRangeToZoom(72223.819286, 0), { min: 12, max: null, bad: false })
  assert.deepEqual(scaleRangeToZoom(undefined, 2256.994353), { min: null, max: 17.01, bad: false })
  assert.equal(scaleRangeToZoom(1000, 5000).bad, true) // the ends the wrong way round
  assert.deepEqual(scaleRangeToZoom('x', null), { min: null, max: null, bad: false })
})

test('an extent in Web Mercator or WGS 84 is read; any other is not', () => {
  const merc = extentTo4326({ xmin: -9000000, ymin: 3000000, xmax: -8900000, ymax: 3100000, spatialReference: { wkid: 102100 } })
  assert.ok(merc && merc[0] < merc[2] && merc[1] < merc[3] && merc[0] > -81 && merc[0] < -80)
  assert.deepEqual(extentTo4326({ xmin: -10, ymin: 40, xmax: -9, ymax: 41, spatialReference: { wkid: 4326 } }), [-10, 40, -9, 41])
  assert.equal(extentTo4326({ xmin: 500000, ymin: 1000000, xmax: 600000, ymax: 1100000, spatialReference: { wkid: 32615 } }), null)
  assert.equal(extentTo4326({ xmin: 'a' }), null)
  assert.equal(extentTo4326({ xmin: -500, ymin: 0, xmax: 10, ymax: 5, spatialReference: { wkid: 4326 } }), null)
  const v = viewForExtent([-10, 40, -9, 41])
  assert.deepEqual(v.center, [-9.5, 40.5])
  assert.ok(v.zoom > 8 && v.zoom < 10)
})

test('the starting view, bookmarks and basemap come across, each said in the report', () => {
  const box = { xmin: -10, ymin: 40, xmax: -9, ymax: 41, spatialReference: { wkid: 4326 } }
  const { out } = importOf({
    operationalLayers: [],
    baseMap: { title: 'World Imagery' },
    initialState: { viewpoint: { targetGeometry: box } },
    bookmarks: [
      { name: 'Downtown', extent: box },
      { name: 'North yard', viewpoint: { targetGeometry: box } },
      { name: 'State plane', extent: { xmin: 1, ymin: 2, xmax: 3, ymax: 4, spatialReference: { wkid: 32615 } } },
      { extent: box },
    ],
    tables: [{}, {}],
  })
  assert.equal(out.definition.basemap, 'imagery')
  assert.deepEqual(out.definition.initialView.center, [-9.5, 40.5])
  assert.deepEqual(out.definition.bookmarks?.map((b) => b.name), ['Downtown', 'North yard'])
  const text = reportText('T', out.report)
  assert.match(text, /“World Imagery”.*Imagery basemap/)
  assert.match(text, /Came across: 2 bookmarks, each as a centre and a zoom/)
  assert.match(text, /Left out: 2 bookmarks: no name/)
  assert.match(text, /Left out: 2 tables\. A table on a Talus map/)
  assert.match(text, /Came across: The map's starting view, as a centre and a zoom/)
})

test('basemaps map to the nearest Talus basemap by name', () => {
  const pick = (title: string): string => planWebMapImport({ operationalLayers: [], baseMap: { title } }).basemap
  assert.equal(pick('Imagery Hybrid'), 'imagery')
  assert.equal(pick('Topographic'), 'usgstopo')
  assert.equal(pick('Dark Gray Canvas'), 'dark')
  assert.equal(pick('Light Gray Canvas'), 'grayscale')
  assert.equal(pick('Streets (Night)'), 'osm')
  assert.equal(pick('OpenStreetMap'), 'osm')
  assert.equal(pick('Oceans'), 'light')
  assert.equal(planWebMapImport({ operationalLayers: [] }).basemap, 'light')
  // The report calls each by the name the portal shows for it.
  for (const title of ['Imagery', 'Topographic', 'Dark', 'Light Gray Canvas', 'Streets', 'Oceans']) {
    const plan = planWebMapImport({ operationalLayers: [], baseMap: { title } })
    assert.ok(plan.mapLines[0].text.includes(`The map is saved on Talus's ${BASEMAP_LABELS[plan.basemap as Basemap]} basemap.`), plan.mapLines[0].text)
  }
})

test('with no readable view the map opens on its layers, or on the world, and says so', () => {
  const doc = { operationalLayers: [{ layerType: 'ArcGISFeatureLayer', url: `${FS}/0` }] }
  const onLayers = importOf(doc, { L0: featureFacts({ extent4326: [-10, 40, -9, 41] }) }).out
  assert.deepEqual(onLayers.definition.initialView.center, [-9.5, 40.5])
  assert.match(reportText('T', onLayers.report), /opens on the area its layers cover/)
  const onWorld = importOf(doc, { L0: featureFacts() }).out
  assert.deepEqual(onWorld.definition.initialView, { center: [0, 20], zoom: 1.5 })
  assert.match(reportText('T', onWorld.report), /whole world/)
  const fromItem = importOf(doc, { L0: featureFacts() }, { extent: [[-10, 40], [-9, 41]] }).out
  assert.deepEqual(fromItem.definition.initialView.center, [-9.5, 40.5])
})

// --- what must be named, or carried as it was ------------------------------------------------------------

/** One feature layer through the reader: its entry in the map, and its lines in the report. */
function one(layer: object, facts: LayerFacts = featureFacts(), map: object = {}) {
  const { out } = importOf({ operationalLayers: [{ layerType: 'ArcGISFeatureLayer', title: 'Layer', url: `${FS}/0`, ...layer }], ...map }, { L0: facts })
  return { op: out.definition.operationalLayers[0], text: reportText('T', { ...out.report, map: [] }), out }
}

test('a filter keeps the text inside its quotes exactly; only breaks typed outside them become spaces', () => {
  const kept = (definitionExpression: string) => one({ layerDefinition: { definitionExpression } })
  for (const asWritten of ["NAME = 'MAIN  ST'", "NAME = 'MAIN\u00a0ST'", "NAME LIKE '%  %'", "NAME = 'O''Brien  Ln'  AND  ACRES > 2", `"Odd  Name" = 'x'`]) {
    assert.equal(kept(asWritten).op.where, asWritten)
  }
  assert.equal(kept("NAME = 'A  B'\r\n\t  AND ACRES > 2\tOR ACRES < 1").op.where, "NAME = 'A  B' AND ACRES > 2 OR ACRES < 1")
  // A break inside a value cannot be kept and must not be changed either: the filter is left out and named.
  const broken = kept("NAME = 'A\nB'")
  assert.equal(broken.op.where, undefined)
  assert.match(broken.text, /The layer's filter: it is longer than Talus keeps, or holds characters a filter cannot/)
})

test('a GeoJSON layer\'s filter becomes Talus conditions only when they say the same', () => {
  const fields = [{ name: 'STATUS', type: 'esriFieldTypeString' }, { name: 'SIZE', type: 'esriFieldTypeDouble' }, { name: 'mixed' }, { name: 'id', type: 'esriFieldTypeDouble' }]
  const read = (where: string) => simpleConditions(where, fields)
  assert.deepEqual(read("status = 'PUBLIC'"), [{ field: 'STATUS', op: 'eq', value: 'PUBLIC' }])
  assert.deepEqual(read("(STATUS <> 'O''Brien') and SIZE >= 2.50 AND SIZE <= 9"), [
    { field: 'STATUS', op: 'ne', value: "O'Brien" }, { field: 'SIZE', op: 'gte', value: '2.5' }, { field: 'SIZE', op: 'lte', value: '9' },
  ])
  assert.deepEqual(read("STATUS IN ('A', 'B') AND SIZE IN (1,2)"), [{ field: 'STATUS', op: 'in', value: 'A,B' }, { field: 'SIZE', op: 'in', value: '1,2' }])
  assert.deepEqual(read('id = 20 AND id IN (3, 20)'), [{ field: 'id', op: 'eq', value: '20' }, { field: 'id', op: 'in', value: '3,20' }])
  for (const more of [
    "STATUS = 'A' OR SIZE = 1", "NOT STATUS = 'A'", 'SIZE > 2', "STATUS LIKE 'A%'", 'STATUS IS NULL', "GONE = 'A'", "STATUS = 1", "SIZE = '1'", "STATUS >= 'A'",
    "STATUS IN ('a,b')", "STATUS = ' A'", "STATUS = ''", "mixed = 'A'", "STATUS = 'A' AND", "(STATUS = 'A'", "STATUS = 'A')", "SIZE BETWEEN 1 AND 2", "STATUS = 'A", '1=1', "SIZE = DATE '2020-01-01'",
    'id <= 20', 'id >= 2', // Talus keeps a field of that name as text, which has another order
    Array(11).fill('SIZE = 1').join(' AND '), '('.repeat(5000), "STATUS = 'a\nb'",
  ]) assert.equal(read(more), null, more.slice(0, 40))
})

test('a GeoJSON layer says what it lost', () => {
  const doc = (layer: object) => ({ layerType: 'GeoJSON', url: 'https://gis.example.org/a.geojson', ...layer })
  const facts: LayerFacts = { ok: true, geometryType: 'Point', fields: [{ name: 'STATUS', type: 'esriFieldTypeString' }] }
  const lost = one(doc({ layerDefinition: { definitionExpression: "STATUS LIKE 'A%'", drawingInfo: { renderer: { type: 'uniqueValue', field1: 'STATUS', uniqueValueInfos: [{}, {}] } } }, popupInfo: { fieldInfos: [{ fieldName: 'GONE' }] } }), facts)
  assert.equal(lost.op.filters, undefined)
  assert.match(lost.text, /Left out: The layer's filter\. .*Every feature is drawn\./)
  assert.match(lost.text, /2 categories on “STATUS”.*To keep the categories, bring it into Talus with Import in the Catalog \(choose A web address\) and style that layer\./)
  assert.match(lost.text, /1 pop-up field: the layer's server lists no such field/)
  assert.deepEqual(one(doc({ disablePopup: true }), facts).op.popup, { enabled: false })
})

test('what a map sets on the sublayers of a service is named once, however many there are', () => {
  const svc = 'https://gis.example.org/arcgis/rest/services/Works'
  const lines = (layerType: string, url: string, more: object) => one({ layerType, url, ...more }, { ok: true, canExport: true, tileWkid: 102100 }).text
  const def = { layerDefinition: { definitionExpression: "STATUS = 'PUBLIC'" } }
  const map = lines('ArcGISMapServiceLayer', `${svc}/MapServer`, { layers: [{ id: 0, ...def, popupInfo: {} }, { id: 1, ...def, popupInfo: {} }, { id: 2 }] })
  assert.equal((map.match(/filter/g) ?? []).length, 1)
  assert.match(map, /Left out: The map's filter on 2 of its sublayers\. The service draws everything it holds\./)
  assert.equal((map.match(/pop-ups/g) ?? []).length, 1)
  assert.doesNotMatch(map, /choice of which sublayers/) // the map made none
  assert.match(lines('ArcGISMapServiceLayer', `${svc}/MapServer`, { layers: [{ id: 0, layerDefinition: { drawingInfo: { renderer: {} } } }] }), /own drawing of its sublayers/)
  assert.match(lines('ArcGISTiledMapServiceLayer', `${svc}/MapServer`, { layers: [{ id: 0, popupInfo: {} }] }), /Left out: Its pop-ups\./)
  assert.match(lines('ArcGISImageServiceLayer', `${svc}/ImageServer`, { ...def, popupInfo: {} }), /The map's filter on this imagery[\s\S]*Its pop-ups/)
  for (const none of [{}, { layers: [{ id: 0 }] }, { renderingRule: null, mosaicRule: null, bandIds: null }, { layers: [{ id: 0, layerDefinition: { definitionExpression: '1=1' }, popupInfo: {}, disablePopup: true }] }]) {
    assert.doesNotMatch(lines('ArcGISMapServiceLayer', `${svc}/MapServer`, none), /Left out:|Changed:/)
  }
})

test("a layer's scale range is the map's where it sets one, else its server's, inside its group's", () => {
  const facts = featureFacts({ minScale: 18055.954822, maxScale: 1128.497176 })
  const range = (layer: object, f = facts) => { const r = one(layer, f); return [r.op.visibleMinZoom, r.op.visibleMaxZoom] }
  assert.deepEqual(range({}), [14, 18.01])
  assert.deepEqual(range({ minScale: 72223.819286 }), [12, 18.01])
  assert.deepEqual(range({ minScale: 0, maxScale: 0 }), [undefined, undefined]) // the author took the limits off
  assert.deepEqual(range({}, featureFacts({ minScale: null, maxScale: 0 })), [undefined, undefined])
  const grouped = (layer: object, group: object) => {
    const { out } = importOf({ operationalLayers: [{ layerType: 'GroupLayer', title: 'G', ...group, layers: [{ layerType: 'ArcGISFeatureLayer', title: 'In', url: `${FS}/0`, ...layer }] }] }, { L0: featureFacts() })
    return { op: out.definition.operationalLayers[0], text: reportText('T', out.report) }
  }
  const narrowed = grouped({ minScale: 72223.819286 }, { minScale: 18055.954822, maxScale: 1128.497176 })
  assert.deepEqual([narrowed.op.visibleMinZoom, narrowed.op.visibleMaxZoom], [14, 18.01])
  assert.match(narrowed.text, /Its scale range, inside its group's, as a zoom range/)
  assert.equal(grouped({ minScale: 18055.954822 }, { minScale: 72223.819286 }).op.visibleMinZoom, 14) // the layer's own is the narrower
  assert.match(grouped({}, { opacity: 0.5 }).text, /Left out: Its transparency/)
  // A layer that is a picture takes the group's transparency with its own.
  const { out } = importOf({ operationalLayers: [{ layerType: 'GroupLayer', title: 'G', opacity: 0.5, layers: [{ layerType: 'WebTiledLayer', title: 'W', opacity: 0.5, templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png' }] }] })
  assert.equal(out.definition.operationalLayers[0].opacity, 0.25)
})

const LODS = Array.from({ length: 5 }, (_, i) => ({ level: i + 8, resolution: 156543.03392800014 / 2 ** (i + 8) }))
const STANDARD = { rows: 256, cols: 256, format: 'MIXED', origin: { x: -20037508.342787, y: 20037508.342787 }, lods: LODS }

test('tiles are drawn as they are only when they follow the scheme web maps share', () => {
  assert.equal(tileProblem(102100, STANDARD), null) // a service may begin above level 0 and stop early
  for (const format of ['PNG8', 'PNG32', 'JPEG', 'jpg', '']) assert.equal(tileProblem(3857, { ...STANDARD, format }), null, format)
  assert.equal(tileProblem(3857, undefined), null)
  for (const [x, y] of [[-20037508, 20037508], [-20037508.3, 20037508.3]]) assert.equal(tileProblem(3857, { ...STANDARD, origin: { x, y } }), null) // the corner, less exactly written
  assert.match(tileProblem(null, STANDARD) ?? '', /does not say how its tiles are laid out/)
  assert.match(tileProblem(32615, STANDARD) ?? '', /not in Web Mercator/)
  assert.match(tileProblem(102100, { ...STANDARD, rows: 512, cols: 512 }) ?? '', /512 pixels across/)
  assert.match(tileProblem(102100, { ...STANDARD, format: 'LERC' }) ?? '', /not pictures \(LERC\)/)
  const own = /levels or a starting corner of their own/
  assert.match(tileProblem(102100, { ...STANDARD, origin: { x: -20037700, y: 30198300 } }) ?? '', own)
  assert.match(tileProblem(102100, { ...STANDARD, lods: [{ level: 0, resolution: 38.2185 }] }) ?? '', own)
  assert.match(tileProblem(102100, { ...STANDARD, lods: [{ ...LODS[0], levelValue: 'L08' }] }) ?? '', own)
  const web = (tileInfo: object) => importOf({ operationalLayers: [{ layerType: 'WebTiledLayer', title: 'W', templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png', tileInfo }] }).out
  assert.equal(web({ ...STANDARD, spatialReference: { wkid: 102100 } }).definition.operationalLayers.length, 1)
  assert.equal(web(STANDARD).definition.operationalLayers.length, 1)
  assert.match(reportText('T', web({ ...STANDARD, rows: 512 }).report), /Left out: Its tiles are 512 pixels across, where Talus draws tiles of 256\./)
})

test('a pop-up made of parts is read as ArcGIS shows it, and its list of fields is not called carried when ArcGIS shows none', () => {
  const fieldInfos = [{ fieldName: 'ACRES', visible: true }, { fieldName: 'ZONE_CODE', visible: true }]
  const pop = (popupInfo: object) => one({ popupInfo })
  for (const words of [{ popupElements: [{ type: 'text', text: 'Hi {ACRES}' }], fieldInfos }, { popupElements: [{ type: 'media' }], fieldInfos }, { description: '<b>{ACRES}</b>', fieldInfos }]) {
    const r = pop(words)
    assert.deepEqual(r.op.popup?.fields, [{ name: 'ACRES' }, { name: 'ZONE_CODE' }])
    assert.match(r.text, /Changed: In ArcGIS this pop-up shows no list of fields\. In Talus it lists the map's 2 visible fields\./)
    assert.doesNotMatch(r.text, /visible fields, in order/)
  }
  const two = pop({ popupElements: [{ type: 'fields', fieldInfos: [fieldInfos[1]] }, { type: 'text', text: 'x' }, { type: 'fields', fieldInfos }], fieldInfos })
  assert.deepEqual(two.op.popup?.fields, [{ name: 'ZONE_CODE' }, { name: 'ACRES' }])
  assert.match(two.text, /Came across: The pop-up's 2 visible fields, in order\.\n\s+Changed: The pop-up's 2 lists of fields are one list in Talus\./)
  assert.deepEqual(pop({ popupElements: [{ type: 'fields' }], fieldInfos }).op.popup?.fields?.length, 2) // a part with no list shows the main one
  assert.match(pop({ popupElements: [{ type: 'expression', expressionInfo: {} }], fieldInfos }).text, /works out by an Arcade expression/)
  assert.match(pop({ description: 'Just words' }).text, /The map names no fields for this pop-up\. In Talus it lists every field\./)
  assert.match(one({}).text, /The map holds no pop-up settings for this layer\. Talus shows its own pop-up, with every field\./)
})

test('a field whose name is longer than Talus keeps is said to be that, not to be missing', () => {
  const long = `COUNTY.DBO.${'A'.repeat(60)}.OWNER`
  const facts = featureFacts({ fields: [{ name: 'ACRES' }, { name: long }] })
  const r = one({ showLabels: true, popupInfo: { title: `{${long}}`, fieldInfos: [{ fieldName: long }, { fieldName: 'GONE' }] }, layerDefinition: { drawingInfo: { labelingInfo: [{ labelExpression: `[${long}]` }] } } }, facts)
  assert.match(r.text, /1 pop-up field with a name longer than the 63 characters Talus keeps/)
  assert.match(r.text, /1 pop-up field: the layer's server lists no such field/)
  assert.match(r.text, /title is a field whose name is longer than the 63 characters/)
  assert.match(r.text, /Labels: they show a field whose name is longer than the 63 characters/)
  const gone = one({ showLabels: true, layerDefinition: { drawingInfo: { labelingInfo: [{ labelExpression: '[GONE]' }] } } }, facts)
  assert.match(gone.text, /Left out: Labels: they show a field the layer does not have\./)
})

test('labels the map only switches on are the server\'s; what a label cannot hold is named', () => {
  const drawingInfo = (more: object) => ({ showLabels: true, layerDefinition: { drawingInfo: { labelingInfo: [{ labelExpression: '[ACRES]', ...more }] } } })
  const served = one({ showLabels: true }, featureFacts({ labelingInfo: [{ labelExpression: '[ZONE_CODE]' }] }))
  assert.equal(served.op.labels?.field, 'ZONE_CODE')
  assert.equal(one({}, featureFacts({ labelingInfo: [{ labelExpression: '[ZONE_CODE]' }] })).op.labels, undefined) // not switched on
  assert.doesNotMatch(one({ showLabels: true }).text, /abels/) // none anywhere, so none lost
  assert.equal(one(drawingInfo({}), featureFacts({ labelingInfo: [{ labelExpression: '[ZONE_CODE]' }] })).op.labels?.field, 'ACRES') // the map's own come first
  assert.match(one(drawingInfo({ maxScale: 1000 })).text, /Left out: The scale past which its labels stop/)
  assert.doesNotMatch(one(drawingInfo({ maxScale: 0 })).text, /past which/)
  assert.match(one(drawingInfo({}), featureFacts({ fields: [{ name: 'ACRES', type: 'esriFieldTypeDate' }] })).text, /The labels on “ACRES” show a long number/)
})

test("the map's own credit text and a web tiled layer's go into the description, also when the summary is long", () => {
  const doc = { operationalLayers: [{ layerType: 'WebTiledLayer', title: 'W', copyright: 'Tiles by Example Maps', templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png' }] }
  const { out } = importOf(doc, {}, { snippet: 'Trails.', accessInformation: 'Example Parks\nDepartment' })
  assert.equal(out.description, 'Trails. Credits: Example Parks Department; Tiles by Example Maps')
  assert.match(reportText('T', out.report), /The credit text of the map and its layers was added to the map's description as plain text/)
  // A credit too long to keep whole is said to be cut: what it ends with can be a licence.
  const licence = (n: number) => reportText('T', importOf(doc, {}, { accessInformation: 'Some Agency, '.repeat(n) + 'CC BY-SA 4.0' }).out.report)
  assert.match(licence(20), /Came across: The credit text/)
  assert.match(licence(60), /Changed: The credit text of the map and its layers was added to the map's description as plain text, but not all of it fitted\. Read it in ArcGIS/)
  const long = importOf(doc, {}, { snippet: 'x'.repeat(3000) }).out.description
  assert.equal(long.length, 2000)
  assert.ok(long.endsWith(' Credits: Tiles by Example Maps'))
})

test('a summary that was cut or left out is said to be, and credits that fitted are not called cut', () => {
  // Four layers, each with a long credit of its own, or one whose credit is as long as the description.
  const made = (credit: number, snippet: string) => {
    const credits = Array.from({ length: 4 }, (_, i) => `${i}`.repeat(credit))
    const { out } = importOf({ operationalLayers: credits.map((copyright, i) => ({ layerType: 'WebTiledLayer', title: `W${i}`, copyright, templateUrl: `https://tiles.example.net/${i}/{level}/{col}/{row}.png` })) }, {}, { snippet })
    assert.ok(out.description.length <= 2000)
    return { description: out.description, text: reportText('T', out.report) }
  }
  const summary = 'Where the work is. '.repeat(14).trim()
  const whole = made(100, summary)
  assert.ok(whole.description.startsWith(summary))
  assert.doesNotMatch(whole.text, /summary/)
  const cut = made(480, summary)
  assert.ok(!cut.description.startsWith(summary))
  assert.match(cut.text, /Changed: The map's summary was cut to make room for the credits\. The description of a Talus map holds 2,000 characters\./)
  assert.match(cut.text, /Came across: The credit text/)
  // "Credits: " and four of 496 with "; " between them are 1,999 characters: all of them fit, and nothing else does.
  const none = made(496, summary)
  assert.equal(none.description.length, 1999)
  assert.match(none.text, /Changed: The map's summary was left out to make room for the credits\./)
  assert.match(none.text, /Came across: The credit text/)
  assert.match(reportText('T', importOf({ operationalLayers: [] }, {}, { snippet: 'x'.repeat(2001) }).out.report), /Changed: The map's summary was cut\. The description/)
  assert.doesNotMatch(made(496, '').text, /summary/)
})

test("a layer's transparency is named wherever it was set: on the layer, in its drawing, or on its server", () => {
  const lost = /Left out: Its transparency\. A layer of features has none of its own on a Talus map\./g
  const times = (layer: object, transparency?: number | null) => (one(layer, featureFacts({ transparency })).text.match(lost) ?? []).length
  assert.equal(times({}, 60), 1)
  assert.equal(times({ layerDefinition: { drawingInfo: { transparency: 60 } } }), 1)
  assert.equal(times({ opacity: 0.4 }, 60), 1)
  for (const solid of [undefined, null, 0]) assert.equal(times({}, solid), 0)
  // What the map sets itself is what ArcGIS draws, whatever its server says.
  assert.equal(times({ opacity: 1 }, 60), 0)
  assert.equal(times({ layerDefinition: { drawingInfo: { transparency: 0 } } }, 60), 0)
  // In a group that is see-through the layer is, once.
  const group = { operationalLayers: [{ layerType: 'GroupLayer', opacity: 0.5, layers: [{ layerType: 'ArcGISFeatureLayer', title: 'S', url: `${FS}/0` }] }] }
  assert.equal((reportText('T', importOf(group, { L0: featureFacts({ transparency: 60 }) }).out.report).match(lost) ?? []).length, 1)
})

test('a sentence says what the thing it speaks of does', () => {
  // A pop-up with nothing left to list is not called carried, and has no second line about its lists.
  const empty = one({ popupInfo: { popupElements: [{ type: 'fields', fieldInfos: [{ fieldName: 'expression/a' }] }, { type: 'fields', fieldInfos: [{ fieldName: 'GONE' }] }] } })
  assert.deepEqual(empty.op.popup?.fields, [])
  assert.match(empty.text, /Changed: The pop-up lists no fields in Talus\./)
  assert.doesNotMatch(empty.text, /0 visible|one list in Talus/)
  assert.match(one({ popupInfo: { fieldInfos: [{ fieldName: 'ACRES', visible: false }] } }).text, /Came across: The pop-up, with no fields listed\./)
  // One of a thing, and a drawing by an expression, which names no field.
  const drawn = (renderer: object) => one({ layerDefinition: { drawingInfo: { renderer } } }).text
  assert.match(drawn({ type: 'uniqueValue', valueExpression: 'x', uniqueValueInfos: [{}] }), /in ArcGIS \(1 category\)\./)
  assert.match(drawn({ type: 'classBreaks', field: 'ACRES', classBreakInfos: [{}] }), /in ArcGIS \(1 range on “ACRES”\)\./)
  // Only an ArcGIS feature layer is read again as the map moves.
  const refresh = (layer: object) => reportText('T', importOf({ operationalLayers: [{ title: 'R', refreshInterval: 5, ...layer }] }, { L0: featureFacts() }).out.report)
  assert.match(refresh({ layerType: 'ArcGISFeatureLayer', url: `${FS}/0` }), /read again whenever the map moves/)
  for (const other of [{ layerType: 'GeoJSON', url: 'https://gis.example.org/a.geojson' }, { layerType: 'WebTiledLayer', templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png' }]) {
    assert.match(refresh(other), /Its refresh interval\. Talus does not read this layer again at set times\./)
  }
  assert.match(refresh({ layerType: 'WMS' }), /^1 layer in the ArcGIS map\. 0 came across, 1 left out\./m)
})

test('a view wider than the world, or across the date line, keeps its own middle', () => {
  const merc = (xmin: number, ymin: number, xmax: number, ymax: number) => ({ xmin, ymin, xmax, ymax, spatialReference: { wkid: 102100 } })
  const view = (targetGeometry: object, rotation?: number) => importOf({ operationalLayers: [], initialState: { viewpoint: { targetGeometry, rotation } }, bookmarks: [{ name: 'B', extent: targetGeometry }] }).out
  const world = view(merc(-25e6, -12e6, 25e6, 12e6))
  assert.deepEqual(world.definition.initialView, { center: [0, 0], zoom: 0.65 })
  assert.equal(world.definition.bookmarks?.length, 1)
  assert.match(reportText('T', world.report), /Came across: The map's starting view, as a centre and a zoom/)
  // The middle of a wide country, on a wide screen: the window's edges lie past the date line.
  const wide = view(merc(-25.6e6, -4e6, 3.8e6, 13.4e6)).definition.initialView.center
  assert.ok(Math.abs(wide[0] + 97.9) < 0.1 && Math.abs(wide[1] - 38.9) < 0.1, String(wide))
  // Across the date line from either side, the middle stays where it was.
  assert.ok(Math.abs(view(merc(18e6, -5e6, 23e6, -3e6)).definition.initialView.center[0] + 175.85) < 0.1)
  assert.ok(Math.abs(view(merc(-21e6, -5e6, -20e6, -3e6)).definition.initialView.center[0] - 175.85) < 0.1)
  assert.match(reportText('T', view(merc(-1e6, -1e6, 1e6, 1e6), 30).report), /The turn of its starting view\. A Talus map opens with north up\./)
  assert.doesNotMatch(reportText('T', view(merc(-1e6, -1e6, 1e6, 1e6), 0).report), /north up/)
  // A layer's own extent is cut to the world; one that is nowhere on it is not one.
  assert.deepEqual(extentTo4326(merc(-20037509, -5e6, 25e6, 5e6))?.filter((_, i) => i % 2 === 0), [-180, 180])
  assert.equal(extentTo4326(merc(1e9, 0, 2e9, 1)), null)
})

test('the report says where the starting view came from, and why when it is not the map\'s', () => {
  const area = { extent: [[-10, 40], [-9, 41]] }
  const plane = { initialState: { viewpoint: { targetGeometry: { xmin: 1, ymin: 2, xmax: 3, ymax: 4, spatialReference: { wkid: 32615 } } } } }
  const said = (doc: object, item: object) => reportText('T', importOf({ operationalLayers: [], ...doc }, {}, item).out.report)
  assert.match(said({}, area), /Came across: The map's starting view, from the area ArcGIS lists for it/)
  assert.match(said(plane, area), /Changed: The map's starting view is in a coordinate system the browser cannot convert\. The map opens on the area ArcGIS lists for it\./)
  assert.match(said({}, {}), /Changed: The document names no starting view\. The map opens on the whole world/)
  assert.match(said(plane, {}), /Changed: The map's starting view is in a coordinate system the browser cannot convert\. The map opens on the whole world/)
})

test('a sign-in token is found behind a second question mark, and the address around it still reads as it did', () => {
  const clean = (url: string) => cleanAddress(url, 'This layer')
  const nest = 'https://gis.example.org/proxy.ashx?https://in.example.org/a.geojson'
  for (const [url, left] of [
    [`${nest}?token=SECRETTOKEN`, nest], [`${nest}?token=SECRETTOKEN&x=1`, `${nest}?x=1`], [`${nest}?x=1&amp;token=SECRETTOKEN&y=2`, `${nest}?x=1&amp;y=2`],
    [`${nest}?x=1;Token=SECRETTOKEN`, `${nest}?x=1`], ['https://gis.example.org/a?token=SECRETTOKEN&x=1&token=SECRETTOKEN', 'https://gis.example.org/a?x=1'],
  ]) {
    const c = clean(url)
    assert.equal(c.url, left)
    assert.match(c.lines[0].text, /sign-in token in its address was removed/)
    assert.doesNotMatch(JSON.stringify(c), /SECRETTOKEN/)
  }
  // One escaped whole into a parameter cannot be taken out, so the layer is not kept.
  for (const url of ['https://gis.example.org/p?url=https%3A%2F%2Fin.example.org%2Fa%3Ftoken%3DSECRETTOKEN', 'https://gis.example.org/p?url=https%253A%252F%252Fin%252Fa%253Ftoken%253DSECRETTOKEN']) {
    assert.equal(clean(url).url, null)
    assert.match(clean(url).lines[0].text, /carries a sign-in token Talus cannot take out/)
    assert.doesNotMatch(JSON.stringify(clean(url)), /SECRETTOKEN/)
  }
  for (const honest of [`${nest}?style=a&b=c;d&e=f?g`, `${nest}?`, 'https://gis.example.org/a?x=1&amp;y=2', 'https://gis.example.org/a?mytoken=1&tokens=2', 'https://gis.example.org/a?q=token']) {
    assert.equal(clean(honest).url, honest)
    assert.deepEqual(clean(honest).lines, [])
  }
})

test('a hollow or unseen symbol does not give a colour nobody saw', () => {
  const ring = { type: 'esriSLS', color: [200, 30, 40, 255], width: 1.5 }
  const colour = (symbol: object, geometryType = 'esriGeometryPoint') => one({ layerDefinition: { drawingInfo: { renderer: { type: 'simple', symbol } } } }, featureFacts({ geometryType }))
  for (const color of [[0, 0, 0, 0], [255, 255, 255, 0], null]) assert.equal(colour({ type: 'esriSMS', color, outline: ring }).op.color, '#c81e28')
  assert.equal(colour({ type: 'esriSFS', style: 'esriSFSNull', color: [0, 255, 0, 255], outline: ring }, 'esriGeometryPolygon').op.color, '#c81e28')
  assert.equal(colour({ type: 'esriSMS', color: [1, 2, 3, 255], outline: ring }).op.color, '#010203')
  for (const unseen of [{ type: 'esriSMS', color: [0, 0, 0, 0] }, { type: 'esriSFS', color: [0, 0, 0, 0], outline: { ...ring, color: [0, 0, 0, 0] } }, { ...ring, style: 'esriSLSNull' }]) {
    const r = colour(unseen)
    assert.notEqual(r.op.color, '#000000')
    assert.match(r.text, /ArcGIS draws nothing for its symbol/)
    assert.doesNotMatch(r.text, /Came across: Its colour/)
  }
})

test('settings written as empty are not reported; real ones are', () => {
  const text = (layer: object) => one(layer).text
  assert.doesNotMatch(text({ effect: null, visibilityTimeExtent: null, timeAnimation: false, featureEffect: null, popupInfo: {} }), /effect|time settings/)
  assert.doesNotMatch(text({ effect: [] }), /effect/)
  for (const effect of [{ effect: 'bloom(1)' }, { effect: [{ scale: 1, value: [] }] }, { featureEffect: { filter: {} } }, { blendMode: 'multiply' }]) assert.match(text(effect), /visual effect or blend mode/)
  for (const time of [{ timeAnimation: true }, { visibilityTimeExtent: [1, 2] }]) assert.match(text(time), /time settings/)
  const hides = { displayFilterInfo: { mode: 'manual', filters: [{ where: 'ACRES > 1' }] } }
  assert.match(text({ layerDefinition: hides }), /Its display filter, which hides some features in ArcGIS\. Talus draws them all\./)
  assert.doesNotMatch(text({ layerDefinition: hides, disableDisplayFilter: true }), /display filter/)
  const named = one({ layerDefinition: { fieldConfigurations: [{ name: 'ACRES', alias: 'Size', fieldFormat: { type: 'number' } }] }, popupInfo: { fieldInfos: [{ fieldName: 'ACRES', label: 'Size' }] } })
  assert.match(named.text, /The new name the map gives 1 field is not kept\./)
  assert.match(named.text, /Number and date formats set in the map were left out\. Numbers show as they are stored, and dates in each viewer's own format\./)
})

test("a basemap an organization runs itself is not called ArcGIS's, and its address is given", () => {
  const said = (baseMapLayers: object[]) => reportText('T', importOf({ operationalLayers: [], baseMap: { title: 'County Aerials 2023', baseMapLayers } }).out.report)
  const own = said([{ url: 'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer' }, { url: 'https://gis.example.org/arcgis/rest/services/Aerials/MapServer?token=SECRET' }])
  assert.match(own, /Basemap “County Aerials 2023”: a basemap does not come across\. The map is saved on Talus's Imagery basemap\. This one is a service of its own, which you could add to the map from a web address in Add layers: https:\/\/gis\.example\.org\/arcgis\/rest\/services\/Aerials\/MapServer\n/)
  assert.doesNotMatch(own, /SECRET|ArcGIS's own/)
  for (const none of [[{ url: 'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer' }], [{ url: 'http://127.0.0.1/a/MapServer' }], [{ styleUrl: 'https://gis.example.org/root.json' }], []]) {
    assert.doesNotMatch(said(none), /a service of its own|Add layers/)
  }
})

// --- the map's own address -------------------------------------------------------------------------

test("a web map's address is read from an item page, a viewer link or the data address", () => {
  const id = '0123456789abcdef0123456789abcdef'
  const want = `https://maps.example.org/sharing/rest/content/items/${id}`
  for (const raw of [
    `https://maps.example.org/home/item.html?id=${id}`,
    `https://maps.example.org/apps/mapviewer/index.html?webmap=${id}`,
    `https://maps.example.org/home/webmap/viewer.html?webmap=${id.toUpperCase()}`,
    `https://maps.example.org/sharing/rest/content/items/${id}/data?f=pjson`,
    `  https://maps.example.org/sharing/rest/content/items/${id}  `,
  ]) {
    const got = parseWebMapAddress(raw)
    assert.equal(got?.dataUrl, `${want}/data?f=json`, raw)
    assert.equal(got?.infoUrl, `${want}?f=json`, raw)
  }
  const portal = parseWebMapAddress(`https://gis.example.org/portal/home/item.html?id=${id}`)
  assert.equal(portal?.dataUrl, `https://gis.example.org/portal/sharing/rest/content/items/${id}/data?f=json`)
})

test("an address that names no web map, or is not safe to read, gives nothing", () => {
  const id = '0123456789abcdef0123456789abcdef'
  for (const bad of [
    'not an address', 'https://maps.example.org/home/item.html', 'https://maps.example.org/home/item.html?id=short',
    `javascript:alert(1)//?id=${id}`, `https://u:p@maps.example.org/home/item.html?id=${id}`,
    `http://127.0.0.1/home/item.html?id=${id}`, `http://localhost/home/item.html?id=${id}`,
  ]) {
    assert.equal(parseWebMapAddress(bad), null, bad)
  }
  assert.equal(parseWebMapAddress(`http://10.0.0.8/portal/home/item.html?id=${id}`)?.inside, true)
})
