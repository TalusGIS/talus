/// <reference types="node" />
// Import: one wizard whose first step asks what is being brought in. Here, its frame, its two plainest sources (a
// file and a web address), the XLSForm and the list of addresses. The web map has a test of its own
// (arcgisWebMapImport.test.ts). The server is made up; nothing is sent anywhere.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, held, mount, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

// The browser's own zone, for the question Import asks of a file whose times name none. Set here so that the
// test means the same on a machine that is itself on UTC.
process.env.TZ = 'America/Chicago'

const { default: ImportWizard, ImportWizardOpen } = await import('./ImportWizard.tsx')
const { default: TimeZoneChoice } = await import('./TimeZoneChoice.tsx')
const { default: Wizard } = await import('../../components/Wizard.tsx')
const { default: ChoiceCards } = await import('../../components/ChoiceCards.tsx')
const { default: FilePicker } = await import('../../components/FilePicker.tsx')

const imported: string[] = []
const opened: string[] = []
let closed = 0
const PREFLIGHT = { type: 'internal', batchCapable: true, batchSize: 100, creditConsuming: false, needsToken: false, hasToken: false, reason: null, rowCap: 10000, estimatedCredits: null, creditRatePer1000: 0 }
let runAnswer: unknown = {}
/** What the made-up server says of an XLSForm: before it is made, and once it is. */
const FORM = (committed: boolean) => ({
  committed, layerId: committed ? 'tal_form' : undefined, more: 0,
  summary: { title: 'Hydrant inspection', geomType: 'point', fields: 12, lists: 3, calculations: 1, rules: 2, photo: false, tables: [], counts: { converted: 14, changed: 1, not_converted: 1 }, notCarried: [] },
  entries: [{ sheet: 'survey', row: 4, name: 'pressure', outcome: 'changed', became: 'a number field', reason: 'A range became a number.', instead: '', guide: null }],
})
const JOB = { id: 'job1', status: 'completed', original_name: 'roads.gpkg', target_layer_id: 'tal_roads', processed_rows: 12, total_rows: 12, inserted_rows: 12, failed_rows: 0, error: null, error_sample: [] }

beforeEach(() => {
  imported.length = 0
  opened.length = 0
  asked.length = 0
  closed = 0
  server((r) => {
    if (r.method === 'POST' && r.path.startsWith('/import-jobs')) return JOB
    if (r.method === 'POST' && r.path === '/layers/from-xlsform') return FORM(r.body.commit === true)
    if (r.path === '/geocode/locators') return { locators: ['Town addresses', 'World (ArcGIS)'] }
    if (r.path === '/geocode/batch/preflight') return { ...PREFLIGHT, locator: r.body.locator, ...(r.body.locator === 'World (ArcGIS)' ? { type: 'arcgis', creditConsuming: true, estimatedCredits: 1 } : {}) }
    if (r.path === '/geocode/batch/kml/rows') return { headers: ['address', 'name'], rows: [{ address: '1 Main St', name: 'A' }, { address: '2 Main St', name: 'B' }], placemarks: 2, withAddress: 2, withGeometry: 0, skipped: 0 }
    if (r.path === '/geocode/batch/run') return runAnswer
    if (r.path === '/geocode/batch/jobs/g1') return { jobId: 'g1', status: 'completed', totalRows: 2, processedRows: 2, matchedCount: 2, error: null, startedAt: null, finishedAt: null }
    return []
  })
  runAnswer = { jobId: 'g1', outputLayerId: 'tal_geo' }
})

const open = (over: Record<string, unknown> = {}) =>
  mount(ImportWizardOpen, {
    accessToken: 't', appendTargets: [{ id: 'tal_a', name: 'Hydrants' }],
    onClose: () => void closed++,
    onImported: (id: string) => void imported.push(id),
    onOpenLayer: (id: string) => void opened.push(`layer ${id}`),
    onOpenMap: (id: string) => void opened.push(`map ${id}`),
    ...over,
  } as never)

type W = { steps: string[]; step: number; onNext: () => void; onBack: () => void; onFinish: () => void; onClose: () => void } & Record<string, unknown>
const p = (d: Drawn) => findAll(d, (n) => (n.type as unknown) === Wizard)[0].props as unknown as W
const here = (d: Drawn) => p(d).steps[p(d).step]
const choose = (d: Drawn, source: string) => (findAll(d, (n) => (n.type as unknown) === ChoiceCards)[0].props.onChange as (s: string) => void)(source)
const pick = (d: Drawn, name: string) =>
  (findAll(d, (n) => (n.type as unknown) === FilePicker)[0].props.onChange as (e: unknown) => void)({ target: { files: [new File(['x'], name)] } })
const buttons = (node: unknown) => findAll(node, (n) => n.type === 'button').map((b) => textOf(b))
const posts = () => asked.filter((r) => r.method === 'POST').map((r) => r.path)

// ---- the frame -------------------------------------------------------------------------------------------

test('closed, nothing is drawn; open, it is a wizard of its own each time', () => {
  const props = { accessToken: 't', appendTargets: [], onClose: () => {}, onImported: () => {}, onOpenLayer: () => {}, onOpenMap: () => {} }
  assert.equal(mount(ImportWizard, { open: false, ...props } as never)(), null)
  assert.equal((mount(ImportWizard, { open: true, ...props } as never)().type as unknown), ImportWizardOpen)
})

test('it opens on the question of source, with a file chosen and that source’s steps ahead', () => {
  const d = open()()
  assert.equal(p(d).title, 'Import')
  assert.deepEqual(p(d).steps, ['Source', 'File', 'Target', 'Options'])
  assert.equal(here(d), 'Source')
  assert.equal(findAll(d, (n) => (n.type as unknown) === ChoiceCards)[0].props.value, 'file')
  assert.equal(p(d).canNext, true)
  assert.equal(p(d).dirty, false)
  assert.equal(p(d).extra, undefined)
})

test('the steps ahead follow the source; a source chosen here is something closing would lose', () => {
  const draw = open()
  assert.deepEqual((findAll(draw(), (n) => (n.type as unknown) === ChoiceCards)[0].props.choices as { value: string }[]).map((c) => c.value), ['file', 'url', 'webmap', 'xlsform', 'addresses'])
  choose(draw(), 'webmap')
  assert.deepEqual(p(draw()).steps, ['Source', 'Map', 'Servers', 'Report'])
  choose(draw(), 'xlsform')
  assert.deepEqual(p(draw()).steps, ['Source', 'Form', 'Report'])
  assert.equal(p(draw()).finishLabel, 'Make the layer')
  choose(draw(), 'url')
  assert.deepEqual(p(draw()).steps, ['Source', 'Address', 'Target', 'Options'])
  assert.equal(p(draw()).dirty, true)
  choose(draw(), 'file')
  assert.equal(p(draw()).dirty, false)
})

test('opened by a caller that named the source, it starts past the question, and Back reaches it', () => {
  const draw = open({ pastSource: true })
  assert.equal(here(draw()), 'File')
  assert.equal(p(draw()).canNext, false, 'no file yet')
  p(draw()).onBack()
  assert.equal(here(draw()), 'Source')
})

test('what a source was told stays while the person looks at another', () => {
  const draw = open({ pastSource: true })
  pick(draw(), 'roads.gpkg')
  p(draw()).onBack()
  choose(draw(), 'url')
  p(draw()).onNext()
  assert.equal(here(draw()), 'Address')
  p(draw()).onBack()
  choose(draw(), 'file')
  p(draw()).onNext()
  const box = findAll(draw(), (n) => (n.type as unknown) === FilePicker)[0]
  assert.equal((box.props.file as File).name, 'roads.gpkg', 'the file is still chosen, and the box says so')
  assert.equal(p(draw()).canNext, true)
})

// ---- a file ----------------------------------------------------------------------------------------------

// Closing asks when any source holds something, not only the one that is showing.
test('a file chosen, then another source looked at: closing still asks, since the file would be lost', () => {
  // Opened on the web map source (the Maps tab's Import), so going back to it is no choice made here.
  const draw = open({ initialSource: 'webmap' })
  choose(draw(), 'file')
  p(draw()).onNext()
  pick(draw(), 'roads.gpkg')
  assert.equal(p(draw()).dirty, true)
  p(draw()).onBack()
  choose(draw(), 'webmap')
  assert.equal(p(draw()).dirty, true, 'the file source still holds a file')
})

test('a file, to a new layer named after it: one upload, then the finished import and its one button', async () => {
  const draw = open({ pastSource: true })
  pick(draw(), 'roads.gpkg')
  assert.equal(p(draw()).dirty, true)
  assert.match(textOf(draw()), /GeoPackage/)
  p(draw()).onNext()
  assert.equal(here(draw()), 'Target')
  p(draw()).onNext()
  assert.equal(here(draw()), 'Options')
  assert.match(textOf(draw()), /roads\.gpkg becomes the new layer roads\./)
  assert.equal(p(draw()).finishLabel, 'Import')
  p(draw()).onFinish()
  const d = await settle(draw)
  assert.deepEqual(posts(), ['/import-jobs?format=gpkg&filename=roads.gpkg&name=roads'])
  assert.equal(p(d).step, p(d).steps.length, 'the steps are over')
  assert.match(textOf(d), /Import complete/)
  assert.deepEqual(buttons(p(d).actions), ['Open catalog'])
  assert.equal(p(d).cancelLabel, null, 'nothing is left to cancel')
  assert.equal(p(d).dirty, false)
  act(findAll(p(d).actions, (n) => n.type === 'button')[0], 'onClick')
  assert.deepEqual(imported, ['tal_roads'])
  assert.equal(closed, 1)
})

test('a file of a kind the import does not take cannot go on', () => {
  const draw = open({ pastSource: true })
  pick(draw(), 'notes.docx')
  assert.match(textOf(draw()), /Unsupported file type/)
  assert.equal(p(draw()).canNext, false)
})

test('adding to a layer needs the layer chosen', () => {
  const draw = open({ pastSource: true })
  pick(draw(), 'more.geojson')
  p(draw()).onNext()
  const existing = findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Existing layer')[0]
  act(existing, 'onClick')
  assert.equal(p(draw()).canNext, false)
  act(findAll(draw(), (n) => n.type === 'select')[0], 'onChange', { target: { value: 'tal_a' } })
  assert.equal(p(draw()).canNext, true)
  p(draw()).onNext()
  assert.match(textOf(draw()), /more\.geojson is added to Hydrants\./)
})

test('while a file is on its way the row is off and the dialog can still be closed, with no question', async () => {
  const slow = held()
  server(() => slow.answer)
  const draw = open({ pastSource: true })
  pick(draw(), 'roads.gpkg')
  p(draw()).onNext()
  p(draw()).onNext()
  p(draw()).onFinish()
  const d = await settle(draw, 2)
  assert.equal(p(d).busy, true)
  assert.equal(p(d).busyLabel, 'Uploading…')
  assert.equal(p(d).locked, false, 'the upload goes on without the dialog')
  assert.equal(p(d).dirty, false, 'so closing it loses nothing, and asks nothing')
  slow.give(JOB)
  await settle(draw)
})

/** One answer from the made-up server with a sentence of its own, as the real one gives a refusal. */
async function refusing(detail: string, run: () => Promise<void>): Promise<void> {
  const real = globalThis.fetch
  globalThis.fetch = (async (address: string | URL, init: RequestInit = {}) => {
    if ((init.method ?? 'GET') === 'POST' && String(address).includes('/import-jobs')) return new Response(JSON.stringify({ detail }), { status: 422 })
    return real(address, init)
  }) as typeof fetch
  try {
    await run()
  } finally {
    globalThis.fetch = real
  }
}

test('a file that names no coordinate system: the Options step asks for one before it can be sent again', async () => {
  await refusing('the file declares no usable CRS; pass source_srid', async () => {
    const draw = open({ pastSource: true })
    pick(draw(), 'parcels.zip')
    p(draw()).onNext()
    p(draw()).onNext()
    p(draw()).onFinish()
    const d = await settle(draw)
    assert.equal(here(d), 'Options', 'still on the step')
    assert.match(textOf(d), /This file doesn’t say which coordinate system it uses\. Choose it below/)
    assert.equal(p(d).canFinish, false)
  })
})

// The server refuses the first upload and names the columns; the same file is then sent again with the zone.
// The choice must start on the browser's zone: Import is on at once, and a choice that starts on UTC is sent as
// it stands, storing every time hours off with nothing said.
test('a file whose times name no zone: the question starts on the browser’s zone, and that is what is sent', async () => {
  const real = globalThis.fetch
  const sent: string[] = []
  globalThis.fetch = (async (address: string | URL, init: RequestInit = {}) => {
    if ((init.method ?? 'GET') !== 'POST' || !String(address).includes('/import-jobs')) return real(address, init)
    sent.push(decodeURIComponent(String(address)))
    if (sent.length > 1) return new Response(JSON.stringify(JOB), { status: 200 })
    const detail = "the file's times have no time zone — choose the zone they are in (time_zone) and import again (inspected, closed)"
    return new Response(JSON.stringify({ detail }), { status: 422 })
  }) as typeof fetch
  try {
    const draw = open({ pastSource: true })
    pick(draw(), 'inspections.csv')
    p(draw()).onNext()
    p(draw()).onNext()
    p(draw()).onFinish()
    const d = await settle(draw)
    assert.equal(here(d), 'Options', 'still on the step')
    const question = findAll(d, (n) => (n.type as unknown) === TimeZoneChoice)[0]
    assert.deepEqual(question.props.columns, ['inspected', 'closed'], 'the columns the server named')
    assert.equal(question.props.browserZone, 'America/Chicago')
    assert.equal(question.props.value, 'America/Chicago', 'the choice starts on the browser’s zone, not on UTC')
    assert.equal(p(d).canFinish, true)
    assert.doesNotMatch(sent[0], /time_zone/, 'no zone is sent before the server has asked')
    p(d).onFinish()
    await settle(draw)
    assert.equal(sent.length, 2)
    assert.match(sent[1], /[?&]time_zone=America\/Chicago(&|$)/)
  } finally {
    globalThis.fetch = real
  }
})

test('a KML of addresses with no coordinates: the refusal offers to geocode it, and the same file goes on inside the wizard', async () => {
  // The server's own sentence for such a file, as it reads.
  await refusing('KML has 4 Placemarks but none with geometry — 3 of them carry a Google Maps <address> instead of coordinates (a Google My Maps layer built from addresses is geocoded at display time, not in the file). Use Catalog → Import → A list of addresses and choose this file to make a point layer', async () => {
    const draw = open({ pastSource: true })
    pick(draw(), 'stops.kml')
    p(draw()).onNext()
    p(draw()).onNext()
    p(draw()).onFinish()
    let d = await settle(draw)
    const offer = findAll(d, (n) => n.type === 'button' && textOf(n) === 'Geocode these addresses instead')[0]
    assert.ok(offer, 'the offer is on the step')
    act(offer, 'onClick')
    d = await settle(draw)
    assert.equal(closed, 0, 'the wizard stays')
    assert.deepEqual(p(d).steps, ['Source', 'Locator', 'Addresses', 'Fields', 'Output'])
    assert.equal(here(d), 'Locator', 'it starts where that source starts: no locator is chosen yet')
    assert.equal(p(d).canNext, false)
    assert.ok(asked.some((r) => r.method === 'POST' && r.path === '/geocode/batch/kml/rows'), 'the file was read for its addresses')
    act(findAll(d, (n) => n.type === 'select')[0], 'onChange', { target: { value: 'Town addresses' } })
    d = await settle(draw)
    assert.equal(p(d).canNext, true)
    p(d).onNext()
    d = draw()
    assert.equal(here(d), 'Addresses')
    assert.equal((findAll(d, (n) => (n.type as unknown) === FilePicker)[0].props.file as { name: string }).name, 'stops.kml', 'the file is already there')
    assert.match(textOf(d), /2 placemarks; 2 carry a Google Maps address \(chosen as the address column\)/)
    p(d).onNext()
    assert.equal(p(draw()).canNext, true, 'the address column was chosen from the file')
    // Back to the question of source: the file source still holds what it was told.
    p(draw()).onBack(); p(draw()).onBack(); p(draw()).onBack()
    assert.equal(here(draw()), 'Source')
    assert.equal(findAll(draw(), (n) => (n.type as unknown) === ChoiceCards)[0].props.value, 'addresses')
  })
})

// The hand-off leaves the file source on its last step, where the refusal arrived. A web address is the same
// source with another first step: chosen after the hand-off, it must open on that step, where the address is
// typed, and not on the file's last step with no address ever given.
test('after the hand-off to addresses, a web address opens on its own first step', async () => {
  await refusing('KML has 4 Placemarks but none with geometry — 3 of them carry a Google Maps <address> instead of coordinates. Use Catalog → Import → A list of addresses and choose this file to make a point layer', async () => {
    const draw = open({ pastSource: true })
    pick(draw(), 'stops.kml')
    p(draw()).onNext()
    p(draw()).onNext()
    p(draw()).onFinish()
    const d = await settle(draw)
    act(findAll(d, (n) => n.type === 'button' && textOf(n) === 'Geocode these addresses instead')[0], 'onClick')
    await settle(draw)
    p(draw()).onBack()
    assert.equal(here(draw()), 'Source')
    choose(draw(), 'url')
    p(draw()).onNext()
    const web = await settle(draw)
    assert.deepEqual(p(web).steps, ['Source', 'Address', 'Target', 'Options'])
    assert.equal(here(web), 'Address', 'the step where the address is typed')
    p(web).onBack()
    assert.equal(here(draw()), 'Source', 'and one Back is the question of source again')
  })
})

// ---- a web address -----------------------------------------------------------------------------------------

test('a web address must be checked before it can go on; text that is no address is refused here, unasked of anyone', async () => {
  const draw = open({ initialSource: 'url', pastSource: true })
  assert.equal(here(draw()), 'Address')
  assert.equal(p(draw()).canNext, false)
  act(findAll(draw(), (n) => n.type === 'input' && n.props.type === 'url')[0], 'onChange', { target: { value: 'not a url' } })
  assert.equal(p(draw()).dirty, true)
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Check')[0], 'onClick')
  const d = await settle(draw)
  assert.equal(findAll(d, (n) => n.props.className === 'sign-form__error').length, 1)
  assert.equal(p(d).canNext, false)
  assert.deepEqual(asked, [], 'no server was asked')
})

test('the limits of a web address are folded under their own name, and the caution about a large copy is not', () => {
  const d = open({ initialSource: 'url', pastSource: true })()
  const folds = findAll(d, (n) => typeof n.type === 'function' && (n.type as { name: string }).name === 'Fold')
  assert.deepEqual(folds.map((f) => f.props.label), ['More about limits'])
  assert.match(textOf(folds[0]), /Public services only\./)
  assert.match(textOf(d), /A public ArcGIS feature layer or GeoJSON address\./, 'the one line stays in view')
})

// ---- an XLSForm --------------------------------------------------------------------------------------------

test('an XLSForm: choosing the file has it read, which makes nothing, and shows its report in the wide dialog', async () => {
  const draw = open({ initialSource: 'xlsform', pastSource: true })
  assert.equal(here(draw()), 'Form')
  assert.equal(p(draw()).size, 'md')
  assert.equal(p(draw()).canNext, false, 'no form read yet')
  pick(draw(), 'inspection.xlsx')
  const d = await settle(draw)
  assert.deepEqual(asked.filter((r) => r.method === 'POST').map((r) => [r.path, r.body.commit, r.body.name]), [['/layers/from-xlsform', false, null]])
  assert.equal(here(d), 'Report', 'read, so its report is the next thing shown')
  assert.equal(p(d).size, 'lg')
  assert.match(textOf(d), /Makes a point layer with 12 fields, 3 picklists, 1 calculation and 2 show-when or required-when rules\./)
  // The note about who can see the lists is in view on the step whose button makes them.
  const notes = findAll(d, (n) => typeof n.type === 'function' && (n.type as { name: string }).name === 'Callout')
  assert.deepEqual(notes.map((n) => textOf(n)), ["The form's picklists are made too, and picklists can be seen by everyone signed in."])
  assert.deepEqual(buttons(p(d).extra), ['Save the report (CSV)'])
  assert.equal(p(d).dirty, true)
})

test('an XLSForm made: the same call with the name, then the layer to open and nothing left to cancel', async () => {
  const draw = open({ initialSource: 'xlsform', pastSource: true })
  pick(draw(), 'inspection.xlsx')
  await settle(draw)
  act(findAll(draw(), (n) => n.type === 'input' && n.props['aria-label'] === 'Name')[0], 'onChange', { target: { value: 'Hydrants 2027' } })
  p(draw()).onFinish()
  const d = await settle(draw)
  assert.deepEqual(asked.filter((r) => r.method === 'POST').map((r) => [r.body.commit, r.body.name]), [[false, null], [true, 'Hydrants 2027']])
  assert.equal(p(d).step, p(d).steps.length)
  assert.match(textOf(d), /Made a point layer with 12 fields/)
  assert.deepEqual(buttons(p(d).actions), ['Save the report (CSV)', 'Open the layer'])
  assert.equal(p(d).cancelLabel, 'Close')
  assert.equal(p(d).dirty, false)
  act(findAll(p(d).actions, (n) => n.type === 'button' && textOf(n) === 'Open the layer')[0], 'onClick')
  assert.deepEqual(opened, ['layer tal_form'])
})

test('an XLSForm: Back from the report keeps the file, and the folded text is the part about how it is read', async () => {
  const draw = open({ initialSource: 'xlsform', pastSource: true })
  pick(draw(), 'inspection.xlsx')
  await settle(draw)
  p(draw()).onBack()
  const d = draw()
  assert.equal(here(d), 'Form')
  assert.equal((findAll(d, (n) => (n.type as unknown) === FilePicker)[0].props.file as { name: string }).name, 'inspection.xlsx')
  assert.equal(p(d).canNext, true, 'forward again without choosing it again')
  const fold = findAll(d, (n) => typeof n.type === 'function' && (n.type as { name: string }).name === 'Fold')[0]
  assert.equal(fold.props.lead, 'Pick an XLSForm (.xlsx). Talus shows what it will make and a report of every row before anything is made.')
  assert.match(textOf(fold), /runs none of its expressions and fetches nothing it points to/)
})

// ---- a list of addresses -----------------------------------------------------------------------------------

/** To the Addresses step with a locator chosen and a small CSV picked. */
async function toAddresses(locator: string): Promise<() => Drawn> {
  const draw = open({ initialSource: 'addresses', pastSource: true })
  await settle(draw)
  assert.equal(here(draw()), 'Locator')
  act(findAll(draw(), (n) => n.type === 'select')[0], 'onChange', { target: { value: locator } })
  await settle(draw)
  p(draw()).onNext()
  ;(findAll(draw(), (n) => (n.type as unknown) === FilePicker)[0].props.onChange as (e: unknown) => void)({ target: { files: [new File(['address,name\n1 Main St,A\n2 Main St,B\n'], 'stops.csv')] } })
  await settle(draw)
  return draw
}

test('addresses from a CSV: the locator, the file, its address column, then one run and the layer to open', async () => {
  const draw = await toAddresses('Town addresses')
  assert.match(textOf(draw()), /stops\.csv — 2 rows, 2 columns\./)
  assert.equal(p(draw()).dirty, true)
  p(draw()).onNext()
  assert.equal(here(draw()), 'Fields')
  assert.equal(p(draw()).canNext, false, 'no address column yet')
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'address')[0], 'onClick')
  assert.equal(p(draw()).canNext, true)
  p(draw()).onNext()
  assert.equal(here(draw()), 'Output')
  assert.deepEqual(p(draw()).steps, ['Source', 'Locator', 'Addresses', 'Fields', 'Output'], 'a locator of the organization’s own has no Country step')
  assert.equal(p(draw()).finishLabel, 'Geocode')
  p(draw()).onFinish()
  const d = await settle(draw)
  const run = asked.find((r) => r.path === '/geocode/batch/run')?.body
  assert.deepEqual([run?.locator, run?.columns, run?.displayName, run?.threshold], ['Town addresses', ['address'], 'Geocoded — stops', 85])
  assert.equal(typeof run?.csvText, 'string')
  assert.equal(p(d).step, p(d).steps.length, 'the steps are over')
  assert.deepEqual(buttons(p(d).actions), ['Open layer'])
  assert.equal(p(d).cancelLabel, 'Close')
  assert.equal(p(d).dirty, false, 'the run goes on at the server: closing loses nothing')
  act(findAll(p(d).actions, (n) => n.type === 'button')[0], 'onClick')
  assert.deepEqual(opened, ['layer tal_geo'])
})

test('an outside locator adds the Country step, and its credits must be agreed to before the run', async () => {
  const draw = await toAddresses('World (ArcGIS)')
  assert.deepEqual(p(draw()).steps, ['Source', 'Locator', 'Addresses', 'Fields', 'Output', 'Country'])
  p(draw()).onNext()
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'address')[0], 'onClick')
  p(draw()).onNext()
  assert.equal(here(draw()), 'Output')
  assert.equal(p(draw()).canNext, false, 'the credits are not agreed to')
  assert.equal(p(draw()).canFinish, false)
  act(findAll(draw(), (n) => n.type === 'input' && n.props.type === 'checkbox')[0], 'onChange', { target: { checked: true } })
  assert.equal(p(draw()).canNext, true)
  p(draw()).onNext()
  assert.equal(here(draw()), 'Country')
  assert.equal(p(draw()).canFinish, true)
})

test('a run that cannot start says so on the step the person is on', async () => {
  runAnswer = 503
  const draw = await toAddresses('World (ArcGIS)')
  p(draw()).onNext()
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'address')[0], 'onClick')
  p(draw()).onNext()
  act(findAll(draw(), (n) => n.type === 'input' && n.props.type === 'checkbox')[0], 'onChange', { target: { checked: true } })
  p(draw()).onNext()
  p(draw()).onFinish()
  const d = await settle(draw)
  assert.equal(here(d), 'Country', 'still on its last step')
  assert.equal(findAll(d, (n) => n.props.className === 'sign-form__error').length, 1)
})

test('the explanation of the locators is folded under the question it answers', async () => {
  const draw = open({ initialSource: 'addresses', pastSource: true })
  const d = await settle(draw)
  const fold = findAll(d, (n) => typeof n.type === 'function' && (n.type as { name: string }).name === 'Fold')[0]
  assert.equal(fold.props.lead, 'Which locator resolves your addresses?')
  assert.match(textOf(fold), /Your internal locator is free and instant; a self-hosted OpenStreetMap locator is free and global; an external\s+ESRI locator is credit-warned\./)
})

// Older: a Check that answers after the address was changed is an answer about another address. It must not
// be shown under the new one, enable Next, or be what "Copy once" then copies.
test('a web address changed while its Check is out: the late answer is not shown for the new address', async () => {
  let give: (doc: unknown) => void = () => {}
  server((r) => (r.path === '/slow/parcels.geojson' ? new Promise((ok) => { give = ok }) : []))
  const draw = open({ initialSource: 'url', pastSource: true })
  const address = (d: Drawn) => findAll(d, (n) => n.type === 'input' && n.props.type === 'url')[0]
  act(address(draw()), 'onChange', { target: { value: 'https://a.example.org/slow/parcels.geojson' } })
  act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Check')[0], 'onClick')
  assert.ok(findAll(await settle(draw), (n) => n.type === 'button' && textOf(n) === 'Checking…')[0], 'the first address is being checked')
  act(address(draw()), 'onChange', { target: { value: 'https://b.example.org/roads.geojson' } })
  assert.ok(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Check')[0], 'the new address can be checked at once')
  give({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [1, 2] }, properties: {} }] })
  const d = await settle(draw)
  assert.doesNotMatch(textOf(d), /parcels/, 'nothing of the first address is under the second')
  assert.equal(p(d).canNext, false, 'and the second has not been checked')
})

// A coordinate system or a zone is the answer to a question about one file. Sent with another, the server takes it
// over what that one declares: a whole layer then lands in one wrong place, or its times hours off.
async function uploads(refusals: Record<string, string>, then: (draw: () => Drawn, go: () => Promise<Drawn>) => Promise<void>): Promise<string[]> {
  const real = globalThis.fetch
  const sent: string[] = []
  globalThis.fetch = (async (address: string | URL, init: RequestInit = {}) => {
    const to = decodeURIComponent(String(address))
    if (to.startsWith('https://gis.example/')) return new Response(JSON.stringify({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [-97, 32] }, properties: { n: 1 } }] }), { status: 200 })
    if ((init.method ?? 'GET') !== 'POST' || !to.includes('/import-jobs')) return real(address, init)
    sent.push(to.slice(to.indexOf('?')))
    const why = Object.entries(refusals).find(([name]) => (init.body as File).name === name && !/source_srid|time_zone/.test(to))?.[1]
    return new Response(JSON.stringify(why ? { detail: why } : JOB), { status: why ? 422 : 200 })
  }) as typeof fetch
  try {
    const draw = open()
    const go = async (): Promise<Drawn> => {
      while (p(draw()).step < 3) p(draw()).onNext()
      p(draw()).onFinish()
      return settle(draw, 12)
    }
    await then(draw, go)
  } finally {
    globalThis.fetch = real
  }
  return sent
}
const NO_CRS = 'the source declares no usable CRS — supply source_srid (EPSG) explicitly'
const NO_ZONE = "the file's times have no time zone — choose the zone they are in (time_zone) and import again (seen)"
const answer = (d: Drawn, kind: string, handler: string, value: unknown): void =>
  (findAll(d, (n) => (n.type as { name?: string }).name === kind)[0].props[handler] as (v: unknown) => void)(value)
const backTo = (draw: () => Drawn, step: number): void => { while (p(draw()).step > step) p(draw()).onBack() }

test('a coordinate system chosen for one file is not sent with the next file', async () => {
  const sent = await uploads({ 'old.zip': NO_CRS }, async (draw, go) => {
    p(draw()).onNext()
    pick(draw(), 'old.zip')
    answer(await go(), 'CrsSearchField', 'onPick', { srid: 2276, name: 'NAD83 / Texas North Central' })
    assert.match(textOf(findAll(draw(), (n) => (n.type as { name?: string }).name === 'CrsSearchField')[0]?.props.value ? 'chosen' : ''), /chosen/)
    backTo(draw, 1)
    pick(draw(), 'complete.zip')
    assert.equal(findAll(draw(), (n) => (n.type as { name?: string }).name === 'CrsSearchField').length, 0)
    await go()
  })
  assert.equal(sent.length, 2)
  assert.doesNotMatch(sent[1], /source_srid/)
})

test('nor with a web address chosen after it; and the file still has its own when the person comes back to it', async () => {
  const sent = await uploads({ 'old.zip': NO_CRS }, async (draw, go) => {
    p(draw()).onNext()
    pick(draw(), 'old.zip')
    answer(await go(), 'CrsSearchField', 'onPick', { srid: 2276, name: 'NAD83 / Texas North Central' })
    backTo(draw, 0)
    choose(draw(), 'url')
    p(draw()).onNext()
    act(findAll(draw(), (n) => n.type === 'input' && n.props.type === 'url')[0], 'onChange', { target: { value: 'https://gis.example/roads.geojson' } })
    act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Check')[0], 'onClick')
    await settle(draw)
    backTo(draw, 0)
    choose(draw(), 'file')
    p(draw()).onNext()
    while (p(draw()).step < 3) p(draw()).onNext()
    assert.equal((findAll(draw(), (n) => (n.type as { name?: string }).name === 'CrsSearchField')[0].props.value as { srid: number }).srid, 2276, 'kept for the file it was chosen for')
    backTo(draw, 0)
    choose(draw(), 'url')
    p(draw()).onNext()
    if (!p(draw()).canNext) {
      act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Check')[0], 'onClick')
      await settle(draw)
    }
    await go()
  })
  assert.equal(sent.length, 2)
  assert.match(sent[1], /format=geojson/)
  assert.doesNotMatch(sent[1], /source_srid|time_zone/)
})

test('a zone answered for one file is not sent with the next, which is asked about for itself, from the browser’s zone', async () => {
  const sent = await uploads({ 'a.csv': NO_ZONE, 'b.csv': NO_ZONE }, async (draw, go) => {
    p(draw()).onNext()
    pick(draw(), 'a.csv')
    answer(await go(), 'TimeZoneChoice', 'onChange', 'Pacific/Guam')
    backTo(draw, 1)
    pick(draw(), 'b.csv')
    const d = await go()
    assert.equal(findAll(d, (n) => (n.type as unknown) === TimeZoneChoice)[0].props.value, 'America/Chicago')
  })
  assert.equal(sent.length, 2)
  assert.doesNotMatch(sent[1], /time_zone/, 'not before the server has asked')
})

// Once the source that is showing has done its work there is nothing to ask about: what was wanted is made.
test('after a finished run, closing asks nothing, though another source still holds a file or a choice', async () => {
  const sent = await uploads({ 'old.zip': NO_CRS }, async (draw, go) => {
    choose(draw(), 'addresses')
    p(draw()).onNext()
    await settle(draw)
    act(findAll(draw(), (n) => n.type === 'select')[0], 'onChange', { target: { value: 'Town addresses' } })
    backTo(draw, 0)
    choose(draw(), 'file')
    assert.equal(p(draw()).dirty, true, 'before the work, what any source holds counts')
    p(draw()).onNext()
    pick(draw(), 'roads.gpkg')
    const d = await go()
    assert.match(textOf(d), /Import complete/)
    assert.equal(p(d).dirty, false)
  })
  assert.equal(sent.length, 1)
})
