/// <reference types="node" />
// Manage's Settings and its smaller pieces: a setting is one row with a switch, no switch is drawn before the
// setting has been read, the link in Sharing says what it is, and no section folds its explanation by a way of
// its own.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { act, findAll, mount, textOf, type Drawn } from '../../testing/screen.ts'

const { default: SettingRow } = await import('./SettingRow.tsx')
const { default: SharingPanel } = await import('./SharingPanel.tsx')
const { default: Fold } = await import('../../components/Fold.tsx')

const row = (props: Record<string, unknown>): Drawn =>
  mount(SettingRow, { name: 'Attachments', line: 'While on, editors can attach photos.', onChange: () => {}, ...props } as never)()
const switches = (d: Drawn): Drawn[] => findAll(d, (n) => n.type === 'input' && n.props.type === 'checkbox')

test('no switch is drawn until the setting has been read', () => {
  const unread = row({ checked: null })
  assert.equal(switches(unread).length, 0, 'a switch drawn off would say what is not known')
  assert.match(textOf(unread), /Attachments.*While on, editors can attach photos\..*Loading…/)

  const failed = row({ checked: null, error: 'authorization service unavailable' })
  assert.equal(switches(failed).length, 0)
  assert.doesNotMatch(textOf(failed), /Loading/)
  assert.match(textOf(failed), /authorization service unavailable/)
})

test('a setting that has been read is a switch showing how it stands, and a change is passed on at once', () => {
  const said: boolean[] = []
  const d = row({ checked: true, onChange: (next: boolean) => void said.push(next) })
  const [box] = switches(d)
  assert.equal(box.props.checked, true)
  const label = findAll(d, (n) => n.type === 'label')[0]
  assert.ok(findAll(label, (n) => n === box).length, 'the name and the line are the switch’s own label')
  assert.match(textOf(label), /^AttachmentsWhile on/)
  act(box, 'onChange', { target: { checked: false } })
  assert.deepEqual(said, [false])
  assert.equal(switches(row({ checked: false, disabled: true }))[0].props.disabled, true)
})

test('the rest of a setting’s explanation is folded, and a note on why it cannot be used stays in view', () => {
  const d = row({ checked: false, more: 'Images and PDF, 25 MB each.', moreLabel: 'What can be attached', note: 'Kept up to date from elsewhere.' })
  const [fold] = findAll(d, (n) => n.type === Fold)
  assert.equal(fold.props.label, 'What can be attached')
  assert.equal(fold.props.startOpen, undefined, 'folded to begin with')
  assert.equal(textOf(fold), 'Images and PDF, 25 MB each.')
  const outside = findAll(d, (n) => n.type === 'p').map(textOf)
  assert.ok(outside.includes('Kept up to date from elsewhere.'))
  assert.equal(findAll(row({ checked: false }), (n) => n.type === Fold).length, 0, 'nothing to fold, no fold')
})

test('the link in Sharing has a label a person can see, and it is the field’s own', () => {
  const sharing = { groups: null, shared: null, loadError: null, saving: false, ready: false, saved: false, error: null }
  const d = mount(SharingPanel, { itemNoun: 'layer', sharing, link: 'https://talus.example.org/catalog/1', onSave: () => {} } as never)()
  const [label] = findAll(d, (n) => n.type === 'label')
  assert.equal(textOf(label).trim(), 'Link to this layer')
  const [field] = findAll(d, (n) => n.type === 'input')
  assert.equal(field.props.value, 'https://talus.example.org/catalog/1')
  assert.equal(label.props.htmlFor, field.props.id)
  const none = mount(SharingPanel, { itemNoun: 'raster', sharing, onSave: () => {} } as never)()
  assert.equal(findAll(none, (n) => n.type === 'label').length, 0, 'a kind with no address of its own has no link')
})

test('no section of Manage folds its explanation by a way of its own, or marks a notice with a typed sign', () => {
  const files = [
    'AttachmentsToggle', 'CreateViewSection', 'CurateSection', 'CustomFieldsSection', 'DeleteProtectionToggle', 'EditingToggle',
    'MakeFieldProjectSection', 'ManageFieldProjectDialog', 'ManageRasterDialog', 'RelatesSection', 'SharingPanel',
  ]
  for (const name of files) {
    const source = readFileSync(new URL(`./${name}.tsx`, import.meta.url), 'utf8')
    assert.doesNotMatch(source, /<details|<summary/, `${name}: the shared fold, not the browser's`)
  }
  const openData = readFileSync(new URL('./CurateSection.tsx', import.meta.url), 'utf8')
  assert.doesNotMatch(openData, /[⚠✓]/, 'an icon says it, drawn by the callout')
  for (const name of ['AttachmentsToggle', 'DeleteProtectionToggle', 'EditingToggle']) {
    const source = readFileSync(new URL(`./${name}.tsx`, import.meta.url), 'utf8')
    assert.match(source, /<SettingRow/, `${name}: on the shared row`)
  }
})
