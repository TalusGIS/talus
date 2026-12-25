/// <reference types="node" />
// The inspector's Form tab: three parts, each under its own heading with its Add button beside it; one sentence
// in view on each and the rest of the explanation folded; and a row of buttons that draws no stray count.
// The server is made up; nothing is sent anywhere.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, asked, findAll, mount, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: FormPanel } = await import('./FormPanel.tsx')
const { default: Fold } = await import('../../components/Fold.tsx')

const field = (fieldKey: string, label: string) => ({ id: fieldKey, fieldKey, label, dataType: 'text', required: false, defaultValue: null, sortOrder: 0, active: true, domainId: null, constraints: null, defaultKind: 'none', numericSubtype: null, parentFieldKey: null, contingentValues: null, createdAt: '', updatedAt: '' })

beforeEach(() => {
  asked.length = 0
  server((r) => {
    if (r.method === 'GET' && r.path.endsWith('/custom-fields')) return { fields: [field('status', 'Status'), field('crew', 'Crew')] }
    if (r.method === 'GET' && r.path.endsWith('/form')) return null
    return 503
  })
})

async function open(over: Record<string, unknown> = {}): Promise<() => Drawn> {
  const draw = mount(FormPanel, { layerId: 'tal_1', layerLabel: 'Hydrants', noun: 'point', accessToken: 't', initial: null, attachmentsEnabled: false, onSaved: () => {}, onClose: () => {}, ...over } as never)
  await settle(draw, 4)
  return draw
}
const blocks = (d: Drawn): Drawn[] => findAll(d, (n) => n.type === 'section')
const heading = (block: Drawn): Drawn => findAll(block, (n) => n.type === 'h4')[0]
const head = (block: Drawn): Drawn => findAll(block, (n) => n.props.className === 'form-block__head')[0]
const add = (block: Drawn): Drawn => findAll(head(block), (n) => n.type === 'button')[0]
const fields = (block: Drawn, name: string): Drawn[] => findAll(block, (n) => n.type === 'input' && n.props['aria-label'] === name)
const row = (d: Drawn): Drawn => findAll(d, (n) => n.props.className === 'sign-form__actions')[0]

test('the tab is three parts in order, each named by a heading that holds its one Add button', async () => {
  const d = (await open())()
  const parts = blocks(d)
  assert.deepEqual(parts.map((b) => textOf(heading(b)).trim()), ['Sections', 'Templates', 'Inboxes'])
  assert.deepEqual(parts.map((b) => textOf(add(b)).trim()), ['Add section', 'Add template', 'Add inbox'])
  for (const b of parts) {
    assert.equal(findAll(head(b), (n) => n.type === 'button').length, 1, 'one button in the head')
    assert.equal(b.props['aria-labelledby'], heading(b).props.id, 'the part is named by its heading')
    assert.doesNotMatch(String(add(b).props.className), /btn--primary/, 'the tab’s one filled button is Save to layer')
  }
  assert.equal(new Set(parts.map((b) => heading(b).props.id)).size, 3)
})

test('each Add adds one thing, to its own part, and sends nothing', async () => {
  const draw = await open()
  const names = ['Section title', 'Template name', 'Inbox name']
  for (let i = 0; i < 3; i++) {
    act(add(blocks(draw())[i]), 'onClick')
    const parts = blocks(draw())
    assert.deepEqual(parts.map((b) => fields(b, names[i]).length), [0, 1, 2].map((j) => (j === i ? 1 : 0)), `${names[i]} is in part ${i + 1} alone`)
  }
  assert.deepEqual(asked.filter((r) => r.method !== 'GET'), [], 'nothing is written until Save to layer')
})

test('one sentence stays in view on each part and the rest is folded; that a list is not a permission stays in view', async () => {
  const [sections, templates, inboxes] = blocks((await open())())
  const folds = (b: Drawn): Drawn[] => findAll(b, (n) => (n.type as unknown) === Fold)
  assert.equal(folds(sections).length, 1)
  assert.equal(folds(sections)[0].props.lead, 'Groups of fields, in the order the form shows them.')
  assert.equal(folds(sections)[0].props.startOpen, undefined, 'folded to begin with')
  assert.match(textOf(folds(sections)[0]), /“Other”.*Choose a field’s name/s)

  assert.equal(folds(templates).length, 0, 'one sentence, nothing to fold')
  assert.equal(textOf(findAll(templates, (n) => n.type === 'p')[0]), 'The “Add” choices a crew picks from. Each one fills in values.')

  assert.equal(folds(inboxes).length, 1)
  assert.match(String(folds(inboxes)[0].props.lead), /A list is not a permission\.$/)
  assert.match(textOf(folds(inboxes)[0]), /can still see every record.*up to 5 inboxes/s)
})

test('a layer with no form draws Cancel and Save to layer and nothing else; Reset comes with something to reset', async () => {
  const draw = await open()
  const bare = row(draw())
  assert.equal(textOf(bare).replace(/\s+/g, ''), 'CancelSavetolayer')
  assert.equal(findAll(bare, (n) => n.type === 'button').length, 2)
  // A count of none must not be handed to the page to draw.
  assert.ok(!(bare.props.children as unknown[]).some((c) => typeof c === 'number'), 'no number among what the row draws')

  act(add(blocks(draw())[0]), 'onClick')
  assert.match(textOf(row(draw())), /^Reset to default/)

  const saved = await open({ initial: { groups: [] } })
  assert.match(textOf(row(saved())), /^Reset to default/, 'a layer whose form is saved can be reset')
})

test('a sixth inbox is not offered', async () => {
  const draw = await open()
  for (let i = 0; i < 5; i++) {
    assert.equal(add(blocks(draw())[2]).props.disabled, false)
    act(add(blocks(draw())[2]), 'onClick')
  }
  const inboxes = blocks(draw())[2]
  assert.equal(fields(inboxes, 'Inbox name').length, 5)
  assert.equal(add(inboxes).props.disabled, true)
})
