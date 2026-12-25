/// <reference types="node" />
// New layer: one wizard for a blank layer, a table and a task layer. What each kind asks for, what each
// sends when it is made, and what closing would lose. The server is made up; nothing is sent anywhere.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, hasKeyboard, leaveKeyboard, mount, server, settle, standIn, textOf, type Drawn } from '../../testing/screen.ts'

// The colour picker is a package that draws itself in a browser; nothing here looks inside it.
standIn('react-colorful', 'export const HexColorInput = () => null; export const HexColorPicker = () => null')

const { default: CreateLayerWizard, NewLayerWizard } = await import('./CreateLayerWizard.tsx')
const { default: Wizard } = await import('../../components/Wizard.tsx')
const { default: ChoiceCards } = await import('../../components/ChoiceCards.tsx')

type Row = { layerId: string; kind: string }
const made: Row[] = []
let closed = 0
let sharesAnswer: unknown = {}

beforeEach(() => {
  made.length = 0
  asked.length = 0
  closed = 0
  sharesAnswer = {}
  server((r) => {
    if (r.method === 'POST' && r.path === '/layers/templates/tasks') return { layer_id: 'tal_tasks', people: 3 }
    if (r.method === 'POST' && r.path === '/layers') return { layer_id: 'tal_new' }
    if (r.method === 'PUT' && r.path.endsWith('/shares')) return sharesAnswer
    if (r.path.startsWith('/spatial-refs')) return { results: [{ srid: 4326, name: 'WGS 84' }] }
    if (r.path === '/org-settings') return { publicAnonAccessEnabled: false, nonadminCanSharePublic: false }
    return []
  })
})

const open = (over: Record<string, unknown> = {}) =>
  mount(NewLayerWizard, {
    accessToken: 't',
    onClose: () => void closed++,
    onCreated: (layerId: string, _ingest: unknown, kind: string) => void made.push({ layerId, kind }),
    ...over,
  } as never)

const wizard = (d: Drawn) => findAll(d, (n) => (n.type as unknown) === Wizard)[0]
/** The parts of the wizard that are on the page and not shown. */
const hidden = (d: Drawn): Drawn[] => findAll(d, (n) => n.type === 'div' && (n.props.style as { display?: string } | undefined)?.display === 'none')
const p = (d: Drawn) => wizard(d).props as Record<string, never> & { steps: string[]; step: number; onNext: () => void; onBack: () => void; onFinish: () => void }
const here = (d: Drawn) => p(d).steps[p(d).step]
const choose = (d: Drawn, kind: string) => (findAll(d, (n) => (n.type as unknown) === ChoiceCards)[0].props.onChange as (k: string) => void)(kind)
const type = (d: Drawn, text: string) => act(findAll(d, (n) => n.type === 'input' && n.props.type === 'text')[0], 'onChange', { target: { value: text } })
/** The writes sent, in order: "METHOD path". */
const writes = () => asked.filter((r) => r.method !== 'GET').map((r) => `${r.method} ${r.path}`)

async function forward(draw: () => Drawn, times = 1): Promise<Drawn> {
  for (let i = 0; i < times; i++) {
    p(draw()).onNext()
    await settle(draw, 2)
  }
  return draw()
}

test('closed, nothing is drawn; each opening is a wizard of its own, so nothing of the last one shows', () => {
  const props = { accessToken: 't', onClose: () => {}, onCreated: () => {} }
  assert.equal(mount(CreateLayerWizard, { open: false, ...props } as never)(), null)
  const d = mount(CreateLayerWizard, { open: true, initialKind: 'table', pastKind: true, ...props } as never)()
  assert.equal((d.type as unknown), NewLayerWizard)
  assert.equal(d.props.initialKind, 'table')
})

// ---- the first step: which kind ------------------------------------------------------------------------

test('it opens on the question of kind, with a blank layer chosen and its five steps ahead', async () => {
  const draw = open()
  const d = await settle(draw)
  assert.equal(p(d).title, 'New layer')
  assert.deepEqual(p(d).steps, ['Kind', 'Details', 'Coordinate system', 'Fields', 'Sharing'])
  assert.equal(here(d), 'Kind')
  assert.equal(findAll(d, (n) => (n.type as unknown) === ChoiceCards)[0].props.value, 'blank')
  assert.equal(p(d).canNext, true, 'the choice alone is enough to go on')
  assert.equal(p(d).early, false, 'nothing can be made before the kind is settled')
  assert.equal(p(d).dirty, false)
})

test('the steps ahead and the last button follow the kind', async () => {
  const draw = open()
  await settle(draw)
  choose(draw(), 'table')
  assert.deepEqual(p(draw()).steps, ['Kind', 'Details', 'Fields', 'Sharing'])
  assert.equal(p(draw()).finishLabel, 'Create table')
  choose(draw(), 'tasks')
  assert.deepEqual(p(draw()).steps, ['Kind', 'Details', 'Sharing'], 'a task layer has no coordinate system or fields to choose')
  assert.equal(p(draw()).finishLabel, 'Create task layer')
  assert.equal(p(draw()).dirty, true, 'a kind was chosen: closing asks first')
  choose(draw(), 'blank')
  assert.equal(p(draw()).finishLabel, 'Create layer')
  assert.equal(p(draw()).dirty, false, 'back as it opened, with nothing typed')
})

test('a task layer starts named Tasks; the name goes with the kind unless it was changed', async () => {
  const draw = open()
  await settle(draw)
  choose(draw(), 'tasks')
  let d = await forward(draw)
  const name = (x: Drawn) => findAll(x, (n) => n.type === 'input' && n.props.type === 'text')[0].props.value
  assert.equal(here(d), 'Details')
  assert.equal(name(d), 'Tasks')
  p(d).onBack()
  choose(draw(), 'blank')
  d = await forward(draw)
  assert.equal(name(d), '', 'the default name left with the kind')
  type(d, 'Hydrants')
  p(draw()).onBack()
  choose(draw(), 'tasks')
  d = await forward(draw)
  assert.equal(name(d), 'Hydrants', 'a name the person typed is theirs')
})

// ---- a blank layer and a table -------------------------------------------------------------------------

test('Details needs a name before going on; from there the last button is offered on every step', async () => {
  const draw = open()
  await settle(draw)
  let d = await forward(draw)
  assert.equal(here(d), 'Details')
  assert.equal(p(d).canNext, false)
  assert.equal(p(d).canFinish, false)
  assert.equal(p(d).early, true)
  type(d, 'Hydrants')
  d = draw()
  assert.equal(p(d).canNext, true)
  assert.equal(p(d).canFinish, true)
  assert.equal(p(d).dirty, true)
  // The geometry list holds the three geometries and nothing else.
  const options = findAll(findAll(d, (n) => n.type === 'select')[0], (n) => n.type === 'option').map((o) => textOf(o))
  assert.deepEqual(options, ['Point', 'Line', 'Polygon'])
})

test('a blank layer made early sends the layer alone, with the defaults of the steps not visited', async () => {
  const draw = open()
  await settle(draw)
  const d = await forward(draw)
  type(d, ' Hydrants ')
  p(draw()).onFinish()
  await settle(draw)
  assert.deepEqual(writes(), ['POST /layers'])
  const sent = asked.find((r) => r.method === 'POST')?.body
  assert.deepEqual([sent?.display_name, sent?.geom_type, sent?.working_srid], ['Hydrants', 'point', 4326])
  assert.deepEqual(made, [{ layerId: 'tal_new', kind: 'blank' }])
  assert.equal(closed, 1)
})

test('a table is a layer with no geometry: no coordinate system step, and that is what is sent', async () => {
  const draw = open({ initialKind: 'table', pastKind: true })
  let d = await settle(draw)
  assert.equal(p(d).title, 'New table')
  assert.equal(here(d), 'Details', 'the button named the kind, so the wizard starts past the question')
  assert.equal(findAll(d, (n) => n.type === 'select').length, 0, 'a table has no geometry to choose')
  type(d, 'Inspections')
  d = await forward(draw)
  assert.equal(here(d), 'Fields')
  p(draw()).onBack()
  p(draw()).onBack()
  assert.equal(here(draw()), 'Kind', 'Back still reaches the question')
  await forward(draw, 3)
  assert.equal(here(draw()), 'Sharing')
  p(draw()).onFinish()
  await settle(draw)
  assert.deepEqual(writes(), ['POST /layers'])
  assert.equal(asked.find((r) => r.method === 'POST')?.body.geom_type, 'none')
  assert.deepEqual(made, [{ layerId: 'tal_new', kind: 'table' }])
})

test('opened as New table, the title follows the kind once another is chosen on the first step', async () => {
  const draw = open({ initialKind: 'table', pastKind: true })
  await settle(draw)
  p(draw()).onBack()
  assert.equal(here(draw()), 'Kind')
  assert.equal(p(draw()).title, 'New table', 'a table is still what is chosen')
  choose(draw(), 'blank')
  assert.equal(p(draw()).title, 'New layer')
  choose(draw(), 'tasks')
  assert.equal(p(draw()).title, 'New layer')
  choose(draw(), 'table')
  assert.equal(p(draw()).title, 'New table')
})

// ---- a task layer ----------------------------------------------------------------------------------------

test('a task layer shows what will be made, with the note about names in view and the rest folded', async () => {
  const draw = open({ initialKind: 'tasks', pastKind: true })
  const d = await settle(draw)
  // What a person sees: the part that holds the add-a-field form is on the page for a task layer too, hidden.
  const outOfSight = hidden(d).flatMap((part) => findAll(part, () => true))
  const names = (kind: string) => findAll(d, (n) => typeof n.type === 'function' && (n.type as { name: string }).name === kind && !outOfSight.includes(n))
  assert.match(textOf(d), /A point layer set up for tasks: Task, Status, Assigned to, Due date, Priority, Notes/)
  assert.equal(names('Callout').length, 1)
  assert.match(textOf(names('Callout')[0]), /a picklist everyone signed in can see/)
  assert.equal(names('Fold').length, 1)
  assert.match(textOf(names('Fold')[0]), /Share the layer with the crew, with editing on/)
})

test('a task layer left for its owner alone is one call to the template', async () => {
  const draw = open({ initialKind: 'tasks', pastKind: true })
  await settle(draw)
  const d = await forward(draw)
  assert.equal(here(d), 'Sharing', 'straight from Details to Sharing')
  p(d).onFinish()
  await settle(draw)
  assert.deepEqual(writes(), ['POST /layers/templates/tasks'])
  assert.equal(asked.find((r) => r.method === 'POST')?.body.display_name, 'Tasks')
  assert.deepEqual(made, [{ layerId: 'tal_tasks', kind: 'tasks' }])
  assert.equal(closed, 1)
})

const share = (d: Drawn, level: string) =>
  (findAll(d, (n) => typeof n.type === 'function' && (n.type as { name: string }).name === 'SharingSection')[0].props.onLevelChange as (l: string) => void)(level)

test('a task layer shared as it is made: the template, then the sharing', async () => {
  const draw = open({ initialKind: 'tasks', pastKind: true })
  await settle(draw)
  share(await forward(draw), 'org')
  p(draw()).onFinish()
  await settle(draw)
  assert.deepEqual(writes(), ['POST /layers/templates/tasks', 'PUT /layers/tal_tasks/shares'])
  assert.deepEqual(asked.at(-1)?.body, { organizationOnly: true, groups: [], publicAccess: false })
  assert.deepEqual(made, [{ layerId: 'tal_tasks', kind: 'tasks' }])
})

test('if the sharing is refused the task layer is kept, said to be unshared, and never made twice', async () => {
  sharesAnswer = 403
  const draw = open({ initialKind: 'tasks', pastKind: true })
  await settle(draw)
  share(await forward(draw), 'org')
  p(draw()).onFinish()
  const d = await settle(draw)
  // Taking the layer away from here would leave its pick lists behind, so nothing is deleted.
  assert.deepEqual(writes(), ['POST /layers/templates/tasks', 'PUT /layers/tal_tasks/shares'])
  assert.match(textOf(d), /The task layer was made, but its sharing could not be set: status 403\. Only you can see it until you share it from its Manage dialog\./)
  assert.deepEqual(made, [], 'nothing is opened unasked')
  assert.equal(p(d).step, p(d).steps.length, 'the steps are over')
  assert.equal(p(d).cancelLabel, 'Close')
  const openIt = findAll(p(d).actions as unknown as Drawn, (n) => n.type === 'button')[0] ?? (p(d).actions as unknown as Drawn)
  assert.equal(textOf(openIt), 'Open the layer')
  act(openIt, 'onClick')
  assert.deepEqual(made, [{ layerId: 'tal_tasks', kind: 'tasks' }])
  assert.deepEqual(writes().filter((w) => w.includes('templates')).length, 1)
})

test('a blank layer whose sharing is refused is taken away again, as before', async () => {
  sharesAnswer = 403
  const draw = open()
  await settle(draw)
  type(await forward(draw), 'Hydrants')
  share(await forward(draw, 3), 'org')
  p(draw()).onFinish()
  const d = await settle(draw)
  assert.deepEqual(writes(), ['POST /layers', 'PUT /layers/tal_new/shares', 'DELETE /layers/tal_new'])
  assert.deepEqual(made, [])
  assert.equal(closed, 0, 'the wizard stays, with what was entered')
  assert.match(textOf(d), /status 403/)
})

// Older: if taking the half-made layer away fails too (the same lost connection, a sign-in that lapsed), the
// layer stays, and the wizard said only what the first failure said: Create pressed again made a second
// layer of the same name.
test('a half-made layer that could not be taken away again is said, by name, with where to look', async () => {
  server((r) => {
    if (r.method === 'POST' && r.path === '/layers') return { layer_id: 'tal_new' }
    if (r.method === 'PUT' && r.path.endsWith('/shares')) return 403
    if (r.method === 'DELETE') return 503
    if (r.path.startsWith('/spatial-refs')) return { results: [{ srid: 4326, name: 'WGS 84' }] }
    if (r.path === '/org-settings') return { publicAnonAccessEnabled: false, nonadminCanSharePublic: false }
    return []
  })
  const draw = open()
  await settle(draw)
  type(await forward(draw), 'Hydrants')
  share(await forward(draw, 3), 'org')
  p(draw()).onFinish()
  const d = await settle(draw)
  assert.deepEqual(writes(), ['POST /layers', 'PUT /layers/tal_new/shares', 'DELETE /layers/tal_new'])
  assert.match(textOf(d), /status 403/, 'why it was not made')
  assert.match(textOf(d), /could not be taken away again: look for “Hydrants” in the Catalog/, 'and that a layer of that name may be there')
})

// ---- what the wizard says is seen ------------------------------------------------------------------------

const INCOMPLETE = /The field being added is incomplete/
const alerts = (d: Drawn) => findAll(d, (n) => n.props.role === 'alert')
/** The add-a-field form, which is not a plain function to React and so has no name to be found by. */
const formOf = (d: Drawn) => findAll(d, (n) => n.props.submitLabel === 'Add field')[0] as Drawn & { props: { ref: { current: unknown }; onSubmit: (f: unknown) => void } }
/** A field's form with an alias typed and no name, as the wizard reads it. What was typed is the form's own. */
function halfTyped(d: Drawn): void {
  formOf(d).props.ref.current = { isDirty: () => true, submit: async () => null }
}

test('a half-typed field stops the making: back on Fields, the reason above the form, with the keyboard on it', async () => {
  const draw = open()
  await settle(draw)
  type(await forward(draw), 'Hydrants')
  let d = await forward(draw, 3)
  assert.equal(here(d), 'Sharing')
  halfTyped(d)
  p(d).onFinish()
  d = await settle(draw)
  assert.deepEqual(writes(), [], 'nothing is made')
  assert.equal(here(d), 'Fields')
  assert.equal(alerts(d).length, 1, 'said once, and announced')
  assert.match(textOf(alerts(d)[0]), INCOMPLETE)
  assert.equal(hasKeyboard(alerts(d)[0]), true, 'the keyboard on it is what brings it into view')
  assert.equal(alerts(d)[0].props.tabIndex, -1, 'and it is no stop for Tab')
  const order = findAll(d, (n) => n === alerts(d)[0] || n === formOf(d))
  assert.equal(order[0], alerts(d)[0], 'above the form it is about, so the next Tab is the field’s name')

  // Finished and added, the field is incomplete no longer.
  formOf(d).props.onSubmit({ fieldKey: 'material', label: 'Material', dataType: 'text', required: false })
  d = draw()
  assert.equal(alerts(d).length, 0)
  assert.match(textOf(d), /material/)
})

test('a finished field refused as the layer is made: back on Fields, and only then is the form’s own message gone to', async () => {
  const draw = open()
  await settle(draw)
  type(await forward(draw), 'Hydrants')
  let d = await forward(draw, 3)
  let shown = here(d)
  const gone: string[] = []
  // A form that is ready and is then refused, a new pick list’s name being taken, say. It shows why itself.
  formOf(d).props.ref.current = { isDirty: () => true, submit: async () => null, toMessage: () => void gone.push(shown) }
  ;(formOf(d).props.onCanAddChange as unknown as (ready: boolean) => void)(true)
  const drawn = () => { const now = draw(); shown = here(now); return now }
  p(drawn()).onFinish()
  d = await settle(drawn)
  assert.deepEqual(writes(), [], 'nothing is made')
  assert.equal(here(d), 'Fields')
  assert.equal(gone.length, 1, 'the form is asked for its message, which it gave while its step was hidden')
  assert.equal(alerts(d).length, 0, 'and the wizard adds none of its own')
  p(d).onFinish()
  await settle(drawn)
  assert.equal(gone.length, 2, 'refused again, gone to again')
})

test('the same reason given again is brought into view again', async () => {
  const draw = open()
  await settle(draw)
  type(await forward(draw), 'Hydrants')
  let d = await forward(draw, 2)
  halfTyped(d)
  p(d).onFinish() // the last button, pressed on Fields itself
  await settle(draw)
  d = draw()
  leaveKeyboard() // the person goes on to something else
  assert.equal(hasKeyboard(alerts(d)[0]), false)
  p(d).onFinish()
  assert.equal(hasKeyboard(alerts(await settle(draw))[0]), true)
})

test('a refusal by the server is announced too, with the keyboard on it', async () => {
  sharesAnswer = 403
  const draw = open()
  await settle(draw)
  type(await forward(draw), 'Hydrants')
  share(await forward(draw, 3), 'org')
  p(draw()).onFinish()
  const d = await settle(draw)
  assert.match(textOf(alerts(d)[0]), /status 403/)
  assert.equal(hasKeyboard(alerts(d)[0]), true)
  formOf(d).props.onSubmit({ fieldKey: 'material', label: 'Material', dataType: 'text', required: false })
  assert.equal(alerts(draw()).length, 1, 'adding a field takes away only what was said of that field')
})

// ---- opened from a file on the map -----------------------------------------------------------------------

test('opened from a file there is no question of kind, and closing always asks first', async () => {
  const seed = { fileName: 'hydrants.gpkg', format: 'gpkg', geometry: 'point', detectedSrid: 4326, fields: [], featureCount: 12 }
  const draw = open({ seed })
  const d = await settle(draw)
  assert.deepEqual(p(d).steps, ['Details', 'Coordinate system', 'Fields', 'Sharing'])
  assert.equal(here(d), 'Details')
  assert.equal(p(d).dirty, true, 'a file was picked to get here')
  assert.match(textOf(d), /12 features will be imported after Create layer\./)
  assert.equal(findAll(d, (n) => n.type === 'select')[0].props.disabled, true, 'the geometry is the file’s')
  p(d).onFinish()
  await settle(draw)
  assert.deepEqual(made, [{ layerId: 'tal_new', kind: 'blank' }])
})

// The add-a-field form keeps what is typed in it for as long as it is on the page, so the part that holds it is
// hidden off its step and never taken away. Looking at what the Task layer card does must not take it away
// either: a field typed and not yet added would be gone on coming back to Blank layer.
test('choosing Task layer and coming back keeps the add-a-field form, and so what was typed in it', async () => {
  const draw = open()
  await settle(draw)
  const form = (d: Drawn): Drawn | undefined => formOf(d)
  assert.ok(form(draw()), 'there from the start, hidden')
  choose(draw(), 'tasks')
  const asTasks = draw()
  const kept = form(asTasks)
  assert.ok(kept, 'still on the page for a task layer')
  assert.ok(hidden(asTasks).some((part) => findAll(part, (c) => c === kept).length > 0), 'and out of sight')
  let d = await forward(draw, 2)
  assert.equal(p(d).steps.includes('Fields'), false, 'a task layer still has no Fields step')
  p(d).onBack()
  p(draw()).onBack()
  choose(draw(), 'blank')
  d = draw()
  assert.ok(form(d))
})
