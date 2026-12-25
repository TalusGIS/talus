/// <reference types="node" />
// The bar above every list of the Catalog, the split of an empty list's message, and the New menu's entries
// that open the Catalog's two wizards.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'

import { act, findAll, mount, standIn, textOf, type Drawn } from '../../testing/screen.ts'

// The nav bar draws links; nothing here follows one.
standIn('react-router', 'export const Link = () => null; export const NavLink = () => null; export const useNavigate = () => () => {}')
// Nor does it need a page to read the theme from, or a release to ask after.
standIn('./releaseCheck', 'export const useReleaseCheck = () => null')
standIn('@/lib/theme', "export const useTheme = () => ({ theme: 'light', toggle: () => {} })")

const { default: CatalogToolbar } = await import('./CatalogToolbar.tsx')
const { emptyParts } = await import('./catalogFilters.ts')
const { default: NavBar } = await import('../shell/NavBar.tsx')

const classed = (d: unknown, name: string): Drawn[] => findAll(d, (n) => String(n.props.className ?? '').split(' ').includes(name))
const said: string[] = []
const bar = (over: Record<string, unknown> = {}) =>
  mount(CatalogToolbar, {
    search: '', onSearch: (t: string) => void said.push(`search ${t}`),
    scope: 'all', onScope: (s: string) => void said.push(`scope ${s}`), scopeLabel: 'Scope',
    favoritesOnly: false, onFavoritesOnly: (on: boolean) => void said.push(`favorites ${on}`),
    shareFilter: 'all', onShareFilter: (f: string) => void said.push(`sharing ${f}`),
    sortDesc: true, onSortDesc: (d: boolean) => void said.push(`newest first ${d}`),
    ...over,
  } as never)()

test('the search and the tab’s actions share the first row; the filters have the second', () => {
  const actions = [createElement('button', { key: 'a', className: 'btn btn--sm' }, 'Import'), createElement('button', { key: 'b', className: 'btn btn--sm btn--primary' }, 'New layer')]
  const d = bar({ actions })
  const [top, filters] = d.props.children as Drawn[]
  assert.equal(top.props.className, 'catalog__toolbar-top')
  assert.equal(findAll(top, (n) => n.type === 'input')[0].props.type, 'search')
  assert.deepEqual(findAll(classed(top, 'catalog__actions')[0], (n) => n.type === 'button').map((b) => [textOf(b), b.props.className]), [['Import', 'btn btn--sm'], ['New layer', 'btn btn--sm btn--primary']], 'the filled button is last')
  assert.equal(filters.props.className, 'catalog__filters')
  assert.deepEqual(findAll(filters, (n) => n.type === 'button').map((b) => textOf(b).trim()), ['All', 'Owned by me', 'Shared with me', 'Favorites', 'Modified'])
  assert.equal(findAll(filters, (n) => n.type === 'select').length, 1)
})

test('a tab with nothing to make, or a person who may not, has no place kept for actions', () => {
  assert.equal(classed(bar(), 'catalog__actions').length, 0)
  assert.equal(classed(bar({ actions: false }), 'catalog__actions').length, 0)
})

test('each control tells the tab what was asked of it', () => {
  said.length = 0
  const d = bar()
  act(findAll(d, (n) => n.type === 'input')[0], 'onChange', { target: { value: 'hydr' } })
  act(findAll(d, (n) => n.type === 'button' && textOf(n) === 'Owned by me')[0], 'onClick')
  act(findAll(d, (n) => n.type === 'button' && textOf(n).trim() === 'Favorites')[0], 'onClick')
  act(findAll(d, (n) => n.type === 'select')[0], 'onChange', { target: { value: 'public' } })
  act(classed(d, 'catalog__sort')[0], 'onClick')
  assert.deepEqual(said, ['search hydr', 'scope owned', 'favorites true', 'sharing public', 'newest first false'])
})

test('a list with no stars has no star filter', () => {
  const d = bar({ onFavoritesOnly: undefined })
  assert.equal(findAll(d, (n) => n.type === 'button' && textOf(n).trim() === 'Favorites').length, 0)
})

test('an empty list’s message: the first sentence is that it is empty, the rest is how to put the first thing there', () => {
  assert.deepEqual(emptyParts('No layers yet. Add one with Import.'), { title: 'No layers yet.', detail: 'Add one with Import.' })
  assert.deepEqual(emptyParts('No layers owned by you yet.'), { title: 'No layers owned by you yet.' })
  assert.deepEqual(emptyParts('No favorites yet — tap a layer’s star to add one.'), { title: 'No favorites yet — tap a layer’s star to add one.' })
  // What the person typed is not cut at its own full stop, and offers nothing to press.
  assert.deepEqual(emptyParts('No layers match “st. james”.'), { title: 'No layers match “st. james”.' })
})

test('the New menu holds the Catalog’s two ways in for a publisher: Layer among the things made, Import among those brought in', () => {
  const draw = mount(NavBar, {} as never)
  const trigger = findAll(draw(), (n) => n.type === 'button' && n.props['aria-haspopup'] === 'menu' && textOf(n).trim() === 'New')[0]
  assert.ok(trigger, 'a publisher has the menu')
  act(trigger, 'onClick', { currentTarget: { getBoundingClientRect: () => ({ left: 10, bottom: 40 }) } })
  const menu = findAll(draw(), (n) => n.props.ariaLabel === 'New')[0]
  assert.deepEqual((menu.props.items as { label: string }[]).map((i) => i.label), ['Map', 'Layer', 'Import', 'Database pull'])
})
