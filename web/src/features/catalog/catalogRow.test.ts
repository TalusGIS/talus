/// <reference types="node" />
// A row of the Catalog's lists. On a narrow screen its styles put the name with its pills and sharing icon on one
// line, the owner and date under it, and the buttons beside or below: that rests on what is inside what.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'

import { findAll, mount, textOf, type Drawn } from '../../testing/screen.ts'

const { default: CatalogRow, ShareStatusIcon } = await import('./CatalogRow.tsx')

const draw = (over: object = {}) =>
  mount(CatalogRow, {
    icon: createElement('i', { className: 'the-icon' }),
    name: 'Monthly permits',
    tag: createElement('b', null, 'scheduled'),
    shareLevel: 'groups',
    owner: 'Pat Example',
    meta: 'Updated 12/23/2026',
    noun: 'report',
    onOpen: () => {},
    onEdit: () => {},
    onDelete: () => {},
    ...over,
  } as never)()
const cls = (d: Drawn, name: string) => findAll(d, (n) => n.props.className === name)[0]
const inside = (d: Drawn) => [d.props.children].flat().filter((n) => typeof n === 'object' && n !== null) as Drawn[]

test('the name, its pills and its sharing icon are one line; the owner and date are the next', () => {
  const d = draw()
  const [icon, title, meta] = inside(cls(d, 'catalog__item'))
  assert.equal(icon.props.className, 'the-icon')
  assert.equal(title, cls(d, 'catalog__title'))
  assert.equal(meta, cls(d, 'catalog__meta'))
  assert.equal(inside(cls(d, 'catalog__item')).length, 3, 'a fourth part would have no place on a narrow screen')
  assert.deepEqual(inside(title).map((n) => (n.type === ShareStatusIcon ? 'sharing' : textOf(n))), ['Monthly permits', 'scheduled', 'sharing'])
  assert.equal(textOf(meta).replace(/\s+/g, ' ').trim(), 'Owned by: Pat ExampleUpdated 12/23/2026')
})

test('the first button comes straight after the text, whichever buttons a row has', () => {
  for (const over of [{}, { onToggleFavorite: () => {}, onManage: () => {} }, { onEdit: undefined }]) {
    const [text, first] = inside(draw(over))
    assert.equal(text.props.className, 'catalog__item')
    assert.match(String(first.props.className), /^iact cact/, 'the one that pushes the buttons to the right on a phone')
  }
  assert.equal(inside(draw({ onEdit: undefined, onDelete: undefined })).length, 1, 'an item only shared with the person has none')
})
