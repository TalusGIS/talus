/// <reference types="node" />
// Admin's pages: each has one name, the rail's, and every page draws the shared page head with it.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { findAll, mount, type Drawn } from '../../testing/screen.ts'

const { ADMIN_GROUPS, ADMIN_PAGES } = await import('../shell/adminPages.ts')
const { default: AdminHead } = await import('./AdminHead.tsx')
const { default: PageHeader } = await import('../../components/PageHeader.tsx')

const VIEWS: Record<string, string> = {
  health: 'HealthView', backups: 'BackupsView', export: 'ExportView', maintenance: 'MaintenanceView', usage: 'UsageView',
  users: 'UsersView', 'service-accounts': 'ServiceAccountsView', notices: 'NoticesView', sharing: 'SharingView',
  home: 'HomePageView', connections: 'ConnectionsView', basemap: 'BasemapView', geocoders: 'GeocodersView',
  'database-sources': 'DatabaseSourcesView',
}
const source = (name: string): string => readFileSync(new URL(`./${name}.tsx`, import.meta.url), 'utf8')

test('the rail lists every page once, in its group, in the order of the table', () => {
  assert.deepEqual(ADMIN_GROUPS.map((g) => g.label), ['Operations', 'People', 'Organization', 'Map data'])
  const listed = ADMIN_GROUPS.flatMap((g) => g.pages)
  assert.deepEqual(listed, Object.keys(ADMIN_PAGES))
  assert.equal(new Set(listed).size, listed.length)
  for (const g of ADMIN_GROUPS) for (const p of g.pages) assert.equal(ADMIN_PAGES[p].group, g.label)
})

test('a page’s head carries its group and the rail’s own name for it', () => {
  const head = (page: string, more: Record<string, unknown> = {}): Drawn =>
    findAll(mount(AdminHead, { page, ...more } as never)(), (n) => n.type === PageHeader)[0]
  assert.equal(head('backups').props.title, 'Backups & recovery')
  assert.equal(head('backups').props.eyebrow, 'Administration · Operations')
  assert.equal(head('users').props.eyebrow, 'Administration · People')
  const full = head('geocoders', { intro: 'One line.', more: 'The rest.', actions: 'a button' })
  assert.deepEqual([full.props.intro, full.props.more, full.props.actions], ['One line.', 'The rest.', 'a button'])
})

test('every page draws the shared head for its own place, and none a title of its own', () => {
  assert.deepEqual(Object.keys(VIEWS), Object.keys(ADMIN_PAGES), 'a page added to the rail is added here')
  for (const [page, view] of Object.entries(VIEWS)) {
    const s = source(view)
    assert.match(s, new RegExp(`<AdminHead\\s+page="${page}"`), `${view}: the shared head, as ${page}`)
    assert.doesNotMatch(s, /<h1\b/, `${view}: no title of its own`)
  }
})

test('the rail takes its names from the table, so a page cannot be called two things', () => {
  const rail = readFileSync(new URL('../shell/AdminView.tsx', import.meta.url), 'utf8')
  assert.match(rail, /ADMIN_PAGES\[page\]\.label/)
  assert.doesNotMatch(rail, /label: '/, 'no name written into the rail itself')
})
