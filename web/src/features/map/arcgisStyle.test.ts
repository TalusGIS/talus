/// <reference types="node" />
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { test } from 'node:test'

import { matchCopiedField, nextNumberUp, opForCopiedLayer, talusStyleFromEsri, twinFields, type CopiedField } from './arcgisStyle.ts'
import { finishWebMapImport, planWebMapImport } from './arcgisWebMap.ts'
import { resolveColor } from './symbology.ts'

// Every drawing here is made up. No real map, place or organization is named.

// The fields of a copied layer as Talus lists them: the key it made, the source's own name as the label.
const COLUMNS: CopiedField[] = [
  // The columns every Talus layer has. No field of the source may be taken for one of these.
  { name: 'id', type: 'uuid' }, { name: 'created_at', type: 'timestamp with time zone' }, { name: 'row_version', type: 'bigint' },
  { name: 'objectid', type: 'integer' },
  // The fields the copy made from the source's columns.
  { name: 'zone_code', label: 'ZONE_CODE', type: 'text', props: true },
  { name: 'acres', label: 'ACRES', type: 'double precision', props: true },
  { name: 'year_built', label: 'YEAR_BUILT', type: 'bigint', props: true },
  { name: 'notes_src', label: 'Notes', type: 'text', props: true }, // a name Talus keeps for itself, so the copy renamed it
  { name: 'objectid_src', label: 'OBJECTID', type: 'numeric', props: true },
]
const WHOLE = ['YEAR_BUILT']

const sfs = (rgba: number[], outline: number[] = [0, 0, 0, 255], width = 0.75) => ({ type: 'esriSFS', color: rgba, outline: { type: 'esriSLS', color: outline, width } })
const style = (renderer: unknown, family: 'point' | 'line' | 'polygon' = 'polygon') => talusStyleFromEsri(renderer, family, COLUMNS, WHOLE)
const said = (r: { lines: { text: string }[] }) => r.lines.map((l) => l.text).join(' ')

test('a field of the ArcGIS layer is found on the copy by its own name, in any case, or by the key Talus made', () => {
  assert.equal(matchCopiedField('ZONE_CODE', COLUMNS), 'zone_code')
  assert.equal(matchCopiedField('zone_code', COLUMNS), 'zone_code')
  assert.equal(matchCopiedField('Zone_Code', COLUMNS), 'zone_code')
  assert.equal(matchCopiedField('NOTES', COLUMNS), 'notes_src')
  assert.equal(matchCopiedField('Year Built', [{ name: 'year_built', type: 'bigint', props: true }]), 'year_built') // no label: by the key
  assert.equal(matchCopiedField('OBJECTID', COLUMNS), 'objectid_src')
  // A source column named like one of Talus's own made no field, and is not taken for Talus's.
  for (const taken of ['ID', 'id', 'Created_At', 'row_version', 'objectid_']) assert.equal(matchCopiedField(taken, COLUMNS), null, taken)
  assert.equal(matchCopiedField('Notes', [{ name: 'notes', type: 'text' }]), 'notes') // the one built-in column a source's values do land in
  assert.equal(matchCopiedField('MISSING', COLUMNS), null)
  assert.equal(matchCopiedField('', COLUMNS), null)
  assert.equal(matchCopiedField(7, COLUMNS), null)
  assert.equal(matchCopiedField('__proto__', COLUMNS), null)
})

test('one symbol becomes one colour, with its size, width, dash, fill and outline', () => {
  const poly = style({ type: 'simple', symbol: sfs([10, 20, 30, 128], [200, 0, 0, 255], 1.5) })
  assert.deepEqual(poly.renderer, { type: 'simple', symbol: { color: '#0a141e' }, fillOpacity: 0.5, outlineColor: '#c80000', outlineWidth: 2 })
  const hollow = style({ type: 'simple', symbol: sfs([0, 0, 0, 0], [0, 0, 255, 255], 3) })
  assert.deepEqual(hollow.renderer, { type: 'simple', symbol: { color: '#0000ff' }, fillOpacity: 0, outlineWidth: 4 })
  const line = style({ type: 'simple', symbol: { type: 'esriSLS', style: 'esriSLSDash', color: [0, 128, 0, 255], width: 3 } }, 'line')
  assert.deepEqual(line.renderer, { type: 'simple', symbol: { color: '#008000' }, lineWidth: 4, lineDash: [3, 2] })
  // The two other ways ArcGIS says "no fill", and "no outline".
  const noColour = style({ type: 'simple', symbol: { type: 'esriSFS', color: null, outline: { type: 'esriSLS', color: [9, 9, 9, 255], width: 1.5 } } })
  assert.deepEqual(noColour.renderer, { type: 'simple', symbol: { color: '#090909' }, fillOpacity: 0, outlineWidth: 2 })
  const nullStyle = style({ type: 'simple', symbol: { type: 'esriSFS', style: 'esriSFSNull', color: [1, 2, 3, 255], outline: { type: 'esriSLS', color: [9, 9, 9, 255], width: 1.5 } } })
  assert.equal(nullStyle.renderer?.fillOpacity, 0)
  const noEdge = style({ type: 'simple', symbol: { type: 'esriSFS', color: [1, 2, 3, 255], outline: { type: 'esriSLS', style: 'esriSLSNull', color: [9, 9, 9, 255], width: 1.5 } } })
  assert.equal(noEdge.renderer?.outlineWidth, 0)
  const dot = style({ type: 'simple', symbol: { type: 'esriSLS', style: 'esriSLSDot', color: [0, 128, 0, 255], width: 0.75 } }, 'line')
  assert.deepEqual(dot.renderer?.lineDash, [1, 2])
  const point = style({ type: 'simple', symbol: { type: 'esriSMS', color: [255, 0, 0, 255], size: 9 } }, 'point')
  assert.deepEqual(point.renderer, { type: 'simple', symbol: { color: '#ff0000' }, pointSize: 12 })
  assert.match(said(poly), /Its colour/)
})

test('a picture or other symbol Talus cannot read gives no style, and says so', () => {
  const r = style({ type: 'simple', symbol: { type: 'esriPMS', url: 'https://gis.example.org/pin.png' } }, 'point')
  assert.equal(r.renderer, null)
  assert.match(said(r), /picture or another kind Talus cannot read/)
  assert.equal(style(null).renderer, null)
  assert.equal(style('x').renderer, null)
  assert.equal(style({ type: '__proto__' }).renderer, null)
})

test('unique values on one field become colour by category, with labels and the other-values row', () => {
  const r = style({
    type: 'uniqueValue', field1: 'ZONE_CODE', defaultSymbol: sfs([128, 128, 128, 255]), defaultLabel: 'Other zones',
    uniqueValueInfos: [
      { value: 'R1', label: 'Residential', symbol: sfs([255, 255, 0, 200]) },
      { value: 'C1', label: 'Commercial', symbol: sfs([255, 0, 0, 200]) },
      { value: 7, symbol: sfs([0, 0, 255, 200]) }, // a number is a value too
    ],
  })
  assert.deepEqual(r.renderer, {
    type: 'uniqueValue', field: 'zone_code',
    stops: [{ value: 'R1', color: '#ffff00', label: 'Residential' }, { value: 'C1', color: '#ff0000', label: 'Commercial' }, { value: '7', color: '#0000ff', label: null }],
    default: { color: '#808080', label: 'Other zones' },
    fillOpacity: 0.78, outlineColor: '#000000', outlineWidth: 1,
  })
  assert.match(said(r), /3 categories on “ZONE_CODE”/)
})

test("ArcGIS's newer grouped form of unique values is read too", () => {
  const r = style({
    type: 'uniqueValue', field1: 'zone_code',
    uniqueValueGroups: [{ heading: 'Zones', classes: [
      { label: 'Homes', symbol: sfs([1, 2, 3, 255]), values: [['R1'], ['R2']] },
      { label: 'Shops', symbol: sfs([4, 5, 6, 255]), values: [['C1']] },
    ] }],
  })
  assert.deepEqual(r.renderer?.stops, [{ value: 'R1', color: '#010203', label: 'Homes' }, { value: 'R2', color: '#010203', label: 'Homes' }, { value: 'C1', color: '#040506', label: 'Shops' }])
})

test('categories Talus cannot hold are not half-made: the layer keeps no style and the report says why', () => {
  const info = [{ value: 'a', symbol: sfs([1, 2, 3, 255]) }]
  assert.match(said(style({ type: 'uniqueValue', field1: 'ZONE_CODE', field2: 'ACRES', uniqueValueInfos: info })), /two or three fields/)
  assert.equal(style({ type: 'uniqueValue', field1: 'ZONE_CODE', field2: 'ACRES', uniqueValueInfos: info }).renderer, null)
  assert.match(said(style({ type: 'uniqueValue', valueExpression: '$feature.A + 1', uniqueValueInfos: info })), /expression/)
  assert.match(said(style({ type: 'uniqueValue', field1: 'GONE', uniqueValueInfos: info })), /the copy has no field “GONE”/)
  assert.equal(style({ type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: [] }).renderer, null)
  // Picture symbols in every category: nothing to colour by.
  assert.equal(style({ type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: [{ value: 'a', symbol: { type: 'esriPMS' } }] }).renderer, null)
})

test('more than 200 categories keeps the first 200 and names the rest "Other or no value"', () => {
  const infos = Array.from({ length: 230 }, (_, i) => ({ value: `v${i}`, symbol: sfs([i % 256, 0, 0, 255]) }))
  const r = style({ type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: infos })
  assert.equal(r.renderer?.stops?.length, 200)
  assert.equal(r.renderer?.default?.label, '«Other or no value»')
  assert.match(said(r), /230 categories.*first 200/)
})

test('the next number up is the smallest step above, for the edge rule', () => {
  assert.ok(nextNumberUp(10) > 10 && nextNumberUp(10) - 10 < 1e-12)
  assert.ok(nextNumberUp(-10) > -10 && nextNumberUp(-10) < -9.999999999)
  assert.ok(nextNumberUp(0) > 0)
  assert.ok(nextNumberUp(0.1) > 0.1)
})

test('class breaks become number ranges; a number on an edge stays in the range ArcGIS put it in', () => {
  // ArcGIS: up to 1979, up to 1999, up to 2026, each upper value included. Whole numbers.
  const whole = style({
    type: 'classBreaks', field: 'YEAR_BUILT', minValue: 1900,
    classBreakInfos: [
      { classMaxValue: 1979, label: 'Before 1980', symbol: sfs([1, 1, 1, 255]) },
      { classMaxValue: 1999, label: '1980 to 1999', symbol: sfs([2, 2, 2, 255]) },
      { classMaxValue: 2026, label: '2000 on', symbol: sfs([3, 3, 3, 255]) },
    ],
  })
  assert.deepEqual(whole.renderer?.breaks, [
    { min: 1900, color: '#010101', label: 'Before 1980' },
    { min: 1980, color: '#020202', label: '1980 to 1999' }, // 1979 stays below, 1980 starts the next
    { min: 2000, color: '#030303', label: '2000 on' },
  ])
  assert.equal(whole.renderer?.type, 'classBreaks')
  assert.equal(whole.renderer?.field, 'year_built')
  // Not whole numbers: the next range starts at the smallest number above the ArcGIS edge.
  const real = style({
    type: 'classBreaks', field: 'ACRES',
    classBreakInfos: [{ classMaxValue: 0.5, symbol: sfs([1, 1, 1, 255]) }, { classMaxValue: 5, symbol: sfs([2, 2, 2, 255]) }],
  })
  const b = real.renderer?.breaks ?? []
  assert.equal(b[0].min, null) // no lower end given: everything below belongs to the first range
  assert.equal(b[0].label, 'Up to 0.5')
  assert.ok((b[1].min as number) > 0.5 && (b[1].min as number) - 0.5 < 1e-12)
  assert.match(said(real), /2 ranges on “ACRES”/)
  // A whole-number field with an edge that is not whole: the next whole number above it.
  const odd = style({ type: 'classBreaks', field: 'YEAR_BUILT', classBreakInfos: [{ classMaxValue: 1979.5, symbol: sfs([1, 1, 1, 255]) }, { classMaxValue: 2026, symbol: sfs([2, 2, 2, 255]) }] })
  assert.equal(odd.renderer?.breaks?.[1].min, 1980)
})

test('ranges Talus cannot hold are not half-made', () => {
  const two = [{ classMaxValue: 1, symbol: sfs([1, 1, 1, 255]) }, { classMaxValue: 2, symbol: sfs([2, 2, 2, 255]) }]
  assert.match(said(style({ type: 'classBreaks', field: 'ACRES', normalizationField: 'YEAR_BUILT', classBreakInfos: two })), /divided by another field/)
  assert.match(said(style({ type: 'classBreaks', valueExpression: '$feature.A / 2', classBreakInfos: two })), /expression/)
  assert.match(said(style({ type: 'classBreaks', field: 'ZONE_CODE', classBreakInfos: two })), /not a number field on the copy/)
  assert.match(said(style({ type: 'classBreaks', field: 'ACRES', classBreakInfos: [two[0]] })), /one range.*a colour that changes smoothly|one range/)
  const eleven = Array.from({ length: 11 }, (_, i) => ({ classMaxValue: i + 1, symbol: sfs([i, i, i, 255]) }))
  assert.match(said(style({ type: 'classBreaks', field: 'ACRES', classBreakInfos: eleven })), /11 ranges.*Talus draws up to 10/)
  assert.equal(style({ type: 'classBreaks', field: 'ACRES', classBreakInfos: eleven }).renderer, null)
  // Edges that do not rise are not a style Talus would accept.
  assert.equal(style({ type: 'classBreaks', field: 'ACRES', classBreakInfos: [{ classMaxValue: 5, symbol: sfs([1, 1, 1, 255]) }, { classMaxValue: 5, symbol: sfs([2, 2, 2, 255]) }, { classMaxValue: 9, symbol: sfs([3, 3, 3, 255]) }] }).renderer, null)
})

test('what varies by a number besides the classes is named as left out; other kinds of drawing give no style', () => {
  const r = style({ type: 'simple', symbol: sfs([1, 2, 3, 255]), visualVariables: [{ type: 'sizeInfo' }] })
  assert.match(said(r), /varies by a number/)
  assert.equal(style({ type: 'heatmap' }, 'point').renderer, null)
  assert.match(said(style({ type: 'heatmap' }, 'point')), /heat map/)
  assert.match(said(style({ type: 'dotDensity' })), /no match in Talus/)
})

test('every style made here keeps to the limits the save checks', () => {
  const huge = style({ type: 'simple', symbol: { type: 'esriSMS', color: [1, 2, 3, 255], size: 4000 } }, 'point')
  assert.equal(huge.renderer?.pointSize, 96)
  const wide = style({ type: 'simple', symbol: { type: 'esriSLS', color: [1, 2, 3, 255], width: 900 } }, 'line')
  assert.equal(wide.renderer?.lineWidth, 50)
  const longLabel = style({ type: 'classBreaks', field: 'ACRES', classBreakInfos: [{ classMaxValue: 1, label: 'x'.repeat(300), symbol: sfs([1, 1, 1, 255]) }, { classMaxValue: 2, symbol: sfs([2, 2, 2, 255]) }] })
  assert.equal(longLabel.renderer?.breaks?.[0].label?.length, 100)
  assert.equal(longLabel.renderer?.breaks?.[1].label, 'Over 1 to 2')
})

test('a copied layer takes the reference layer\'s place, with its pop-up and labels on the copy\'s own fields', () => {
  const { op, lines } = opForCopiedLayer(
    {
      kind: 'external', externalId: 'ext_00000001', externalKind: 'arcgis-feature', url: 'https://gis.example.org/a/FeatureServer/0',
      title: 'Zoning', visible: false, where: "ZONE_CODE <> 'ROW'", color: '#123456', geometryType: 'polygon',
      visibleMinZoom: 12, visibleMaxZoom: null,
      popup: { enabled: true, titleField: 'ZONE_CODE', fields: [{ name: 'ACRES' }, { name: 'GONE' }, { name: 'Notes' }] },
      labels: { field: 'ZONE_CODE', size: 12, bold: true },
    },
    'tal_0123abcd',
    COLUMNS,
  )
  assert.deepEqual(op, {
    kind: 'layer', layerId: 'tal_0123abcd', visible: false, visibleMinZoom: 12,
    popup: { enabled: true, titleField: 'zone_code', fields: [{ name: 'acres' }, { name: 'notes_src' }] },
    labels: { field: 'zone_code', size: 12, bold: true },
  })
  assert.match(lines.map((l) => l.text).join(' '), /1 pop-up field: the copy holds no such field/)
  // Nothing of the reference is left behind: no address, no filter, no reference key.
  assert.equal('url' in op || 'where' in op || 'externalId' in op, false)
})

test('a pop-up title or a label on a field the copy does not hold is left out and said', () => {
  const { op, lines, lost } = opForCopiedLayer(
    { kind: 'external', visible: true, popup: { enabled: false, titleField: 'GONE' }, labels: { field: 'GONE' } },
    'tal_0123abcd', COLUMNS,
  )
  assert.deepEqual(op, { kind: 'layer', layerId: 'tal_0123abcd', visible: true, popup: { enabled: false } })
  const text = lines.map((l) => l.text).join(' ')
  assert.deepEqual(lost, ['title', 'labels'])
  assert.match(text, /title field “GONE” is not on the copy\. Talus gives the pop-up a title of its own, which you can change under Popup\./)
  assert.match(text, /Labels: the copy holds no field “GONE”/)
})

test('the reader names each feature layer that could be copied, with what a copy needs', () => {
  const url = 'https://gis.example.org/arcgis/rest/services/Works/FeatureServer'
  const plan = planWebMapImport({
    operationalLayers: [
      { layerType: 'WebTiledLayer', title: 'Tiles', templateUrl: 'https://tiles.example.net/{level}/{col}/{row}.png' },
      { layerType: 'ArcGISFeatureLayer', title: 'Zoning', url: `${url}/0`, layerDefinition: { definitionExpression: 'ACRES > 1', drawingInfo: { renderer: { type: 'simple', symbol: { type: 'esriSFS', color: [1, 2, 3, 255] } } } } },
      { layerType: 'ArcGISFeatureLayer', title: 'Unreadable', url: `${url}/1` },
    ],
  })
  let n = 0
  const out = finishWebMapImport(plan, {
    L1: { ok: true, geometryType: 'esriGeometryPolygon', supportsGeojson: true, renderer: { type: 'heatmap' }, fields: [
      { name: 'OBJECTID', type: 'esriFieldTypeOID', alias: 'OBJECTID' }, { name: 'ACRES', type: 'esriFieldTypeDouble', alias: ' ' },
      { name: 'YEAR_BUILT', type: 'esriFieldTypeInteger', alias: 'Year built' }, { name: 'EDITED', type: 'esriFieldTypeDate' },
    ] },
    L0: { ok: false, reason: 'Token Required' },
  }, () => 'ext_' + (n++).toString(16).padStart(8, '0'))
  assert.equal(out.copyable.length, 1) // tiles cannot be copied; a layer that was left out cannot either
  const c = out.copyable[0]
  const op = out.definition.operationalLayers.find((o) => o.externalId === c.externalId)
  assert.equal(op?.title, 'Zoning')
  assert.deepEqual({ ...c, externalId: '' }, {
    externalId: '', title: 'Zoning', url: `${url}/0`, where: 'ACRES > 1', geometryType: 'polygon',
    renderer: { type: 'simple', symbol: { type: 'esriSFS', color: [1, 2, 3, 255] } }, // the map's drawing, not the server's
    dateFields: ['EDITED'], wholeNumberFields: ['OBJECTID', 'YEAR_BUILT'], decimalFields: ['ACRES'], textFields: [],
    fields: ['OBJECTID', 'ACRES', 'YEAR_BUILT', 'EDITED'], withDisplayName: ['YEAR_BUILT'], objectIdField: 'OBJECTID', hasAttachments: false, hasZ: false, hasM: false,
  })
  assert.equal(out.report.layers.find((l) => l.title === 'Zoning')?.externalId, c.externalId)
})

test('a category value is kept exactly as written, or its category is left out and counted', () => {
  const r = style({
    type: 'uniqueValue', field1: 'ZONE_CODE', defaultSymbol: sfs([128, 128, 128, 255]),
    uniqueValueInfos: [
      { value: 'A ', symbol: sfs([1, 1, 1, 255]) }, // the space is part of the value features hold
      { value: 'Main  St', symbol: sfs([2, 2, 2, 255]) },
      { value: 'A ', symbol: sfs([3, 3, 3, 255]) }, // listed twice
      { value: 1, symbol: sfs([4, 4, 4, 255]) },
      { value: '1', symbol: sfs([5, 5, 5, 255]) }, // the same value again, as text
      { value: 'x\ny', symbol: sfs([6, 6, 6, 255]) },
      { value: '<Null>', symbol: sfs([7, 7, 7, 255]) },
      { value: 'pic', symbol: { type: 'esriPMS' } },
      { value: 'y'.repeat(600), symbol: sfs([8, 8, 8, 255]) },
    ],
  })
  assert.deepEqual(r.renderer?.stops?.map((s) => s.value), ['A ', 'Main  St', '1'])
  assert.match(said(r), /Its 3 categories/)
  assert.match(said(r), /4 of its categories are not in the style: a picture symbol, or a value Talus cannot hold as written\. Their features are drawn like those with no category\./)
  // A value listed again is drawn by the class that did make a category, whichever of them that was.
  assert.match(said(r), /2 values are listed more than once in its categories\. The copy uses the first category Talus can read for each\./)
  const picture = { type: 'esriPFS' }
  for (const [symbols, red] of [[[sfs([1, 0, 0, 255]), picture], '#010000'], [[picture, sfs([2, 0, 0, 255]), sfs([3, 0, 0, 255])], '#020000']] as const) {
    const twice = style({ type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: symbols.map((symbol) => ({ value: 'A', symbol })) })
    assert.deepEqual(twice.renderer?.stops?.map((s) => [s.value, s.color]), [['A', red]])
    assert.match(said(twice), /One value is listed more than once in its categories\. The copy uses the first category Talus can read for it\./)
    assert.doesNotMatch(said(twice), /not in the style/)
  }
  assert.equal(new Set(r.renderer?.stops?.map((s) => s.value)).size, r.renderer?.stops?.length) // no value twice: the map refuses that
})

test('the cut at 200 counts the categories Talus can read, and says what ArcGIS would not have drawn', () => {
  const infos = [
    ...Array.from({ length: 150 }, (_, i) => ({ value: `p${i}`, symbol: { type: 'esriPMS' } })),
    ...Array.from({ length: 100 }, (_, i) => ({ value: `v${i}`, symbol: sfs([i, 0, 0, 255]) })),
  ]
  const r = style({ type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: infos })
  assert.equal(r.renderer?.stops?.length, 100)
  assert.doesNotMatch(said(r), /keeps the first 200/)
  assert.match(said(r), /150 of its categories are not in the style/)
  assert.match(said(r), /ArcGIS does not draw a feature whose value has no category/) // no other-values symbol in the drawing
  assert.equal(r.renderer?.default, undefined)
})

test('looks that differ from class to class are said, since only the colour changes by class in Talus', () => {
  const r = style({ type: 'uniqueValue', field1: 'ZONE_CODE', defaultSymbol: sfs([0, 0, 0, 255]), uniqueValueInfos: [
    { value: 'a', symbol: sfs([1, 1, 1, 255], [0, 0, 0, 255], 0.75) }, { value: 'b', symbol: sfs([2, 2, 2, 255], [0, 0, 0, 255], 3) },
  ] })
  assert.equal(r.renderer?.outlineWidth, 1)
  assert.match(said(r), /differ from one class to the next become the same for all/)
  const same = style({ type: 'uniqueValue', field1: 'ZONE_CODE', defaultSymbol: sfs([0, 0, 0, 255]), uniqueValueInfos: [{ value: 'a', symbol: sfs([1, 1, 1, 255]) }, { value: 'b', symbol: sfs([2, 2, 2, 255]) }] })
  assert.doesNotMatch(said(same), /differ from one class/)
})

test('ranges: no end written as an enormous number, gaps, and edges past what Talus holds', () => {
  const two = (first: object, second: object, more: object = {}) => style({ type: 'classBreaks', field: 'ACRES', ...more, classBreakInfos: [{ symbol: sfs([1, 1, 1, 255]), ...first }, { symbol: sfs([2, 2, 2, 255]), ...second }] })
  // ArcGIS's way of writing "no lower end".
  assert.equal(two({ classMaxValue: 1 }, { classMaxValue: 2 }, { minValue: -1.7976931348623157e308 }).renderer?.breaks?.[0].min, null)
  // A range that starts above where the one before ended. Talus ranges run on, so the numbers between
  // are drawn in the range above, and the report says so.
  const gap = two({ classMaxValue: 10 }, { classMinValue: 50, classMaxValue: 100 })
  assert.ok((gap.renderer?.breaks?.[1].min as number) > 10 && (gap.renderer?.breaks?.[1].min as number) < 10.0001)
  assert.match(said(gap), /ArcGIS draws no range for numbers between 10 and 50\. Talus draws them in the range above/)
  // A start written to say only where the last one ended is not a gap.
  assert.notEqual(two({ classMaxValue: 10 }, { classMinValue: 10, classMaxValue: 100 }).renderer, null)
  const huge = two({ classMaxValue: 1e305 }, { classMaxValue: 1e306 })
  assert.equal(huge.renderer, null)
  assert.match(said(huge), /larger than Talus holds/)
  for (const r of [two({ classMaxValue: 1 }, { classMaxValue: 2 }), two({ classMaxValue: -5.5 }, { classMaxValue: 2 }, { minValue: -100 })]) {
    for (const b of r.renderer?.breaks ?? []) assert.ok(b.min === null || Math.abs(b.min) < 1e300)
  }
})

test("a range ArcGIS gave no words is worded from ArcGIS's own edges, not from the step above them", () => {
  const real = style({ type: 'classBreaks', field: 'ACRES', minValue: 0, classBreakInfos: [{ classMaxValue: 10, symbol: sfs([1, 1, 1, 255]) }, { classMaxValue: 20, label: 'Large', symbol: sfs([2, 2, 2, 255]) }, { classMaxValue: 30, symbol: sfs([3, 3, 3, 255]) }] })
  assert.deepEqual(real.renderer?.breaks?.map((b) => b.label), ['0 to 10', 'Large', 'Over 20 to 30'])
  const open = style({ type: 'classBreaks', field: 'YEAR_BUILT', classBreakInfos: [{ classMaxValue: 1979, symbol: sfs([1, 1, 1, 255]) }, { classMaxValue: 2026, symbol: sfs([2, 2, 2, 255]) }] })
  assert.deepEqual(open.renderer?.breaks?.map((b) => b.label), ['Up to 1979', '1980 to 2026'])
  assert.match(said(real), /above the last range's upper value falls in the last range/)
})

test('whole-number ranges written "up to 1979, then 1980 to 1999" are ordinary ranges, not ranges with a gap', () => {
  const r = style({ type: 'classBreaks', field: 'YEAR_BUILT', minValue: 1900, classBreakInfos: [
    { classMaxValue: 1979, symbol: sfs([1, 1, 1, 255]) },
    { classMinValue: 1980, classMaxValue: 1999, symbol: sfs([2, 2, 2, 255]) },
    { classMinValue: 2000, classMaxValue: 2026, symbol: sfs([3, 3, 3, 255]) },
  ] })
  assert.deepEqual(r.renderer?.breaks?.map((b) => b.min), [1900, 1980, 2000])
  assert.doesNotMatch(said(r), /draws no range for numbers between/)
  // A whole number does lie between 1979 and 1985: that is a gap, and it is said.
  const real = style({ type: 'classBreaks', field: 'YEAR_BUILT', classBreakInfos: [{ classMaxValue: 1979, symbol: sfs([1, 1, 1, 255]) }, { classMinValue: 1985, classMaxValue: 1999, symbol: sfs([2, 2, 2, 255]) }] })
  assert.equal(real.renderer?.breaks?.[1].min, 1980)
  assert.match(said(real), /ArcGIS draws no range for numbers between 1979 and 1985/)
  // The same spelling on a field that is not whole numbers: the tiny step ArcGIS writes is not a gap.
  const tiny = style({ type: 'classBreaks', field: 'ACRES', classBreakInfos: [{ classMaxValue: 10, symbol: sfs([1, 1, 1, 255]) }, { classMinValue: 10.000001, classMaxValue: 20, symbol: sfs([2, 2, 2, 255]) }] })
  assert.notEqual(tiny.renderer, null)
  assert.doesNotMatch(said(tiny), /draws no range for numbers between/)
})

test('categories of polygons drawn as outlines only keep a colour each: the outline follows the category', () => {
  const hollowSym = (c: number[]) => ({ type: 'esriSFS', style: 'esriSFSNull', color: [0, 0, 0, 0], outline: { type: 'esriSLS', color: c, width: 1.5 } })
  const r = style({ type: 'uniqueValue', field1: 'ZONE_CODE', defaultSymbol: hollowSym([9, 9, 9, 255]), uniqueValueInfos: [
    { value: 'a', symbol: hollowSym([255, 0, 0, 255]) }, { value: 'b', symbol: hollowSym([0, 0, 255, 255]) },
  ] })
  assert.deepEqual(r.renderer?.stops?.map((s) => s.color), ['#ff0000', '#0000ff'])
  assert.equal(r.renderer?.fillOpacity, 0)
  assert.equal(r.renderer?.outlineColor, undefined) // one fixed outline colour would draw every category alike
  assert.equal(r.renderer?.outlineWidth, 2)
  // A filled polygon keeps its own outline colour: there the fill is what changes by category.
  assert.equal(style({ type: 'simple', symbol: sfs([1, 2, 3, 255], [200, 0, 0, 255]) }).renderer?.outlineColor, '#c80000')
})

test('a hatched fill is drawn solid, and that is said', () => {
  const r = style({ type: 'simple', symbol: { type: 'esriSFS', style: 'esriSFSCross', color: [1, 2, 3, 255], outline: { type: 'esriSLS', color: [0, 0, 0, 255], width: 1 } } })
  assert.equal(r.renderer?.fillOpacity, 1)
  assert.match(said(r), /hatched fill is drawn as a solid one/)
  assert.doesNotMatch(said(style({ type: 'simple', symbol: sfs([1, 2, 3, 255]) })), /hatched/)
})

test('the ending Talus adds to a name it keeps for itself is tried only for the two names it renames', () => {
  const cols: CopiedField[] = [{ name: 'id_src', label: 'id_src', type: 'text', props: true }, { name: 'objectid_src', type: 'numeric', props: true }, { name: 'globalid_src', type: 'text', props: true }]
  assert.equal(matchCopiedField('ID', cols), null) // a source "id" made no field; "id_src" is another column
  assert.equal(matchCopiedField('id_src', cols), 'id_src')
  assert.equal(matchCopiedField('OBJECTID', cols), 'objectid_src')
  assert.equal(matchCopiedField('GlobalID', cols), 'globalid_src')
})

// --- symbols with nothing in them, and features no class takes ----------------------------------------------

const line = (color: number[] | null, width = 0.75, dash = 'esriSLSSolid') => ({ type: 'esriSLS', style: dash, color, width })
const marker = (color: number[] | null, outline?: object, shape = 'esriSMSCircle') => ({ type: 'esriSMS', style: shape, color, size: 9, outline })
const CLEAR = [0, 0, 0, 0]
const RED = [255, 0, 0, 255]
const BLUE = [0, 0, 255, 255]
const bare = (outline: object | null | undefined, color: number[] | null = CLEAR) => ({ type: 'esriSFS', style: 'esriSFSSolid', color, outline })
const byZone = (symbols: object[], more: object = {}) => ({ type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: symbols.map((symbol, i) => ({ value: `v${i}`, label: `L${i}`, symbol })), ...more })
const byAcres = (tops: number[], symbols: object[], more: object = {}) => ({ type: 'classBreaks', field: 'ACRES', minValue: 0, classBreakInfos: symbols.map((symbol, i) => ({ classMaxValue: tops[i], symbol })), ...more })

test('number ranges keep the symbol ArcGIS draws everything else with, and say what becomes of blanks without one', () => {
  const symbols = [sfs([1, 1, 1, 255]), sfs([2, 2, 2, 255])]
  const grey = style(byAcres([10, 20], symbols, { defaultSymbol: sfs([170, 170, 170, 255]), defaultLabel: 'No data' }))
  assert.deepEqual(grey.renderer?.default, { color: '#aaaaaa', label: 'No data' })
  assert.doesNotMatch(said(grey), /no number/)
  const none = style(byAcres([10, 20], symbols, { defaultSymbol: null }))
  assert.equal(none.renderer?.default, undefined)
  assert.match(said(none), /ArcGIS does not draw a feature with no number, or with one below the first range\. Talus draws it, in the layer's plain colour\./)
  assert.match(said(none), /above the last range's upper value falls in the last range/) // still true
  const open = style(byAcres([10, 20], symbols, { minValue: undefined }))
  assert.match(said(open), /ArcGIS does not draw a feature with no number\. /)
  assert.match(said(open), /does not say where its first range starts\. In Talus that range takes every lower number\./)
  assert.doesNotMatch(said(none), /where its first range starts/)
  // The start can be on the first range alone.
  const own = style({ type: 'classBreaks', field: 'ACRES', classBreakInfos: [{ classMinValue: 5, classMaxValue: 10, symbol: symbols[0] }, { classMinValue: 10, classMaxValue: 20, symbol: symbols[1] }] })
  assert.equal(own.renderer?.breaks?.[0].min, 5)
  assert.doesNotMatch(said(own), /where its first range starts/)
  assert.doesNotMatch(said(style(byAcres([10, 20], symbols, { minValue: -1.7976931348623157e308 }))), /where its first range starts/) // said, as "no lower end"
})

test('a first range of one number starts at it, so a lower number is not drawn as it', () => {
  const r = style(byAcres([0, 20], [sfs([1, 1, 1, 255]), sfs([2, 2, 2, 255])]))
  assert.equal(r.renderer?.breaks?.[0].min, 0)
  assert.ok((r.renderer?.breaks?.[1].min as number) > 0)
  assert.equal(r.renderer?.breaks?.[0].label, '0')
  // A start above the first edge is not a start at all.
  assert.equal(style(byAcres([0, 20], [sfs([1, 1, 1, 255]), sfs([2, 2, 2, 255])], { minValue: 5 })).renderer?.breaks?.[0].min, null)
})

test('a fully clear colour is no fill and no line, in every place ArcGIS writes one', () => {
  for (const color of [CLEAR, [255, 255, 255, 0], null]) {
    const ring = style({ type: 'simple', symbol: marker(color, line(RED)) }, 'point')
    assert.equal(ring.renderer?.symbol?.color, '#ff0000')
    assert.match(said(ring), /A hollow marker is drawn filled, in the colour of its outline/)
  }
  assert.deepEqual(style(byZone([marker(CLEAR, line(RED)), marker(CLEAR, line(BLUE))]), 'point').renderer?.stops?.map((s) => s.color), ['#ff0000', '#0000ff'])
  for (const none of [line(CLEAR, 1), line(null, 1), line([9, 9, 9, 255], 1, 'esriSLSNull'), line([9, 9, 9, 255], 0), null, undefined]) {
    const r = style({ type: 'simple', symbol: bare(none, [0, 128, 0, 128]) }).renderer
    assert.equal(r?.outlineWidth, 0, JSON.stringify(none))
    assert.equal(r?.outlineColor, undefined)
    assert.equal(r?.fillOpacity, 0.5)
  }
})

test('what is partly see-through outside a fill is named, since Talus draws it solid', () => {
  assert.match(said(style({ type: 'simple', symbol: marker([1, 2, 3, 64]) }, 'point')), /The transparency of its markers\. Talus draws them solid\./)
  assert.match(said(style({ type: 'simple', symbol: line([1, 2, 3, 64], 2) }, 'line')), /The transparency of its lines/)
  assert.match(said(style({ type: 'simple', symbol: sfs([1, 2, 3, 128], [9, 9, 9, 64]) })), /The transparency of its outlines/)
  assert.doesNotMatch(said(style({ type: 'simple', symbol: sfs([1, 2, 3, 128]) })), /transparency/) // the fill's is carried
})

test('the report claims for a symbol only what the copy has of it', () => {
  const square = style({ type: 'simple', symbol: marker([76, 115, 0, 255], line(RED, 3), 'esriSMSSquare') }, 'point')
  assert.match(said(square), /^Its colour and size\. Talus draws every point as a circle with a thin dark edge of its own\. The ArcGIS marker's shape and outline did not come across\.$/)
  assert.equal(said(style({ type: 'simple', symbol: marker(RED) }, 'point')), 'Its colour and size.')
  assert.equal(said(style({ type: 'simple', symbol: line(RED, 2) }, 'line')), 'Its colour and width.')
  assert.equal(said(style({ type: 'simple', symbol: line(RED, 2, 'esriSLSDash') }, 'line')), 'Its colour and width, drawn dashed.')
  assert.equal(said(style({ type: 'simple', symbol: sfs(RED) })), 'Its colour, with its fill and outline.') // polygons have all of it
  assert.match(said(style(byZone([marker(RED, line(BLUE)), marker(BLUE, line(BLUE))], { defaultSymbol: marker(RED, line(BLUE)) }), 'point')), /Talus draws every point as a circle/)
})

test('one class with nothing drawn does not empty the others', () => {
  const unseen = bare(line(CLEAR, 0))
  for (const r of [style(byZone([unseen, sfs(RED), sfs(BLUE)])), style(byAcres([0, 5, 9], [unseen, sfs(RED), sfs(BLUE)]))]) {
    assert.equal(r.renderer?.fillOpacity, 1)
    assert.equal(r.renderer?.outlineWidth, 1)
    const colours = (r.renderer?.stops ?? r.renderer?.breaks)?.map((s) => s.color)
    assert.deepEqual(colours, ['#cccccc', '#ff0000', '#0000ff'])
    assert.match(said(r), /ArcGIS draws nothing for 1 of its classes\. Talus cannot hide one class, so it draws that one in light grey\./)
  }
  // A hollow class first: the filled ones keep their fill.
  const first = style(byZone([bare(line([110, 110, 110, 255])), sfs(RED)]))
  assert.equal(first.renderer?.fillOpacity, 1)
  assert.match(said(first), /differ from one class to the next become the same for all/)
  // Every class hollow: still hollow, and nothing said to differ.
  const all = style(byZone([bare(line(RED)), bare(line(BLUE))]))
  assert.equal(all.renderer?.fillOpacity, 0)
  assert.equal(all.renderer?.outlineColor, undefined)
  assert.doesNotMatch(said(all), /differ|nothing for/)
})

test('a symbol with nothing drawn stays so where Talus can, and is said', () => {
  const polygon = style({ type: 'simple', symbol: bare(line(CLEAR, 0)) })
  assert.deepEqual([polygon.renderer?.fillOpacity, polygon.renderer?.outlineWidth], [0, 0])
  for (const none of [line(RED, 2, 'esriSLSNull'), line(CLEAR, 2)]) {
    const r = style({ type: 'simple', symbol: none }, 'line')
    assert.equal(r.renderer?.lineWidth, 0)
    assert.match(said(r), /ArcGIS draws nothing for this layer: it has no fill and no line\. The copy is the same until you give it a style\./)
    assert.doesNotMatch(said(r), /Its colour/)
  }
  assert.match(said(style({ type: 'simple', symbol: marker(CLEAR) }, 'point')), /ArcGIS draws nothing for its markers.*Talus draws them in light grey/)
  // Lines of which only some are clear are still lines.
  const some = style(byZone([line(CLEAR, 2), line(RED, 3)], { defaultSymbol: line(BLUE, 3) }), 'line')
  assert.equal(some.renderer?.lineWidth, 4)
  assert.deepEqual(some.renderer?.stops?.map((s) => s.color), ['#cccccc', '#ff0000'])
})

test('a hollow symbol for everything else is said to be filled in Talus; a filled one is not', () => {
  const solid = [sfs(RED), sfs(BLUE)]
  const hollow = style(byZone(solid, { defaultSymbol: bare(line([110, 110, 110, 255])), defaultLabel: 'Other' }))
  assert.deepEqual(hollow.renderer?.default, { color: '#6e6e6e', label: 'Other' })
  assert.match(said(hollow), /ArcGIS draws a feature whose value has no category in this drawing as an outline only\. Talus draws it filled, in the colour of that outline\./)
  assert.doesNotMatch(said(hollow), /differ from one class/) // said once
  assert.doesNotMatch(said(style(byZone(solid, { defaultSymbol: sfs([1, 1, 1, 255]) }))), /outline only|no category/)
  assert.doesNotMatch(said(style(byZone([bare(line(RED))], { defaultSymbol: bare(line(BLUE)) }))), /outline only/)
  assert.match(said(style(byAcres([1, 2], solid, { defaultSymbol: bare(line(BLUE)) }))), /a feature with no number, or with one below the first range as an outline only/)
  // Nothing drawn for it is the same as no symbol for it.
  const unseen = style(byZone(solid, { defaultSymbol: bare(line(CLEAR)) }))
  assert.equal(unseen.renderer?.default, undefined)
  assert.match(said(unseen), /ArcGIS does not draw a feature whose value has no category/)
  const picture = style(byZone(solid, { defaultSymbol: { type: 'esriPFS', url: 'x' } }))
  assert.match(said(picture), /ArcGIS draws a feature whose value has no category in this drawing with a picture or another symbol Talus cannot read/)
  assert.doesNotMatch(said(picture), /does not draw/)
})

test('a drawing with both lists of categories is read from the grouped one', () => {
  const flat = [{ value: 'Express', symbol: sfs(RED) }, { value: 'Minor', symbol: sfs(RED) }]
  const both = (uniqueValueGroups: unknown) => style({ type: 'uniqueValue', field1: 'ZONE_CODE', uniqueValueInfos: flat, uniqueValueGroups }).renderer?.stops?.map((s) => [s.value, s.color])
  assert.deepEqual(both([{ classes: [{ symbol: sfs(BLUE), values: [['Major'], ['Minor']] }] }]), [['Major', '#0000ff'], ['Minor', '#0000ff']])
  for (const empty of [undefined, null, [], [{ classes: [] }]]) assert.deepEqual(both(empty), [['Express', '#ff0000'], ['Minor', '#ff0000']])
})

test('categories on a date are matched by the day the copy holds, or not made at all', () => {
  const cols: CopiedField[] = [{ name: 'when', label: 'WHEN', type: 'date', props: true }]
  const read = (...values: unknown[]) => talusStyleFromEsri({ type: 'uniqueValue', field1: 'WHEN', uniqueValueInfos: values.map((value) => ({ value, symbol: sfs(RED) })) }, 'polygon', cols, [])
  for (const days of [[1577836800000, '1609459200000'], ['2020-01-01', '2021-01-01']]) assert.deepEqual(read(...days).renderer?.stops?.map((s) => s.value), ['2020-01-01', '2021-01-01'])
  assert.equal(read(1577836800000, '<Null>').renderer?.stops?.length, 1)
  for (const other of [1577836800000 + 3600000, '1/1/2020', '2020-01-01 00:00:00']) {
    const r = read(1577836800000, other)
    assert.equal(r.renderer, null)
    assert.match(said(r), /on the date field “WHEN”, and not all of them are plain days.*The copy has no style of its own/)
  }
})

test('two source columns with one Talus key are known apart', () => {
  assert.deepEqual(twinFields(['OBJECTID', 'SHAPE.AREA', 'SHAPE_AREA', 'Pin', 'PIN', 'objectid_src', 'A.PIN']), ['SHAPE_AREA', 'PIN', 'objectid_src'])
  assert.deepEqual(twinFields(['OBJECTID_1', 'OBJECTID_12', 'Shape__Area', 'Shape_Area', 'Notes']), [])
  const cols: CopiedField[] = [{ name: 'shape_area', label: 'SHAPE.AREA', type: 'numeric', props: true }]
  assert.equal(matchCopiedField('SHAPE.AREA', cols), 'shape_area')
  assert.equal(matchCopiedField('shape.area', cols), 'shape_area')
  assert.equal(matchCopiedField('SHAPE_AREA', cols), null) // another column, whose values that field does not hold
})

test('a category for an empty text also takes the features with no value, and the report says so', () => {
  const classes = (...values: unknown[]) => style({ type: 'uniqueValue', field1: 'ZONE_CODE', defaultSymbol: sfs([9, 9, 9, 255]), uniqueValueInfos: values.map((value) => ({ value, symbol: sfs([1, 2, 3, 255]) })) })
  const taken = /A feature with no value in “ZONE_CODE” is drawn as the blank category\. ArcGIS tells the two apart\./
  const blank = classes('', 'A')
  assert.deepEqual(blank.renderer?.stops?.map((s) => s.value), ['', 'A'])
  assert.match(said(blank), taken)
  assert.doesNotMatch(said(classes('A', 'B')), taken)
  // ArcGIS's own class for no value: its features take the blank category where there is one, else the other values'.
  const both = classes('', '<Null>', 'A')
  assert.match(said(both), taken)
  assert.doesNotMatch(said(both), /not in the style/)
  assert.match(said(classes('<Null>', 'A')), /1 of its categories is not in the style: .*Their features are drawn like those with no category\./)
  // Why it is so: the map's own expression, worked out for features that hold nothing, an empty text and another value.
  const spec = createRequire(import.meta.url)('@maplibre/maplibre-gl-style-spec')
  const made = spec.createPropertyExpression(resolveColor(blank.renderer, '#000000'), spec.latest.paint_circle['circle-color'])
  const colourOf = (properties: object) => Math.round(made.value.evaluate({ zoom: 12 }, { type: 1, properties }).b * 255)
  assert.deepEqual([{}, { zone_code: null }, { zone_code: '' }, { zone_code: 'Z' }].map(colourOf), [3, 3, 3, 9])
})
