/// <reference types="node" />
// Manage stays open after a save, so what it was opened with grows old while it is open. Two things must not be
// drawn from that: the Catalog's row for a reference, after its Details are saved (the row may have changed
// since, by a Sharing save in the same sitting), and the name in Manage's own title, after a rename.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, asked, findAll, mount, parts, server, settle, standIn, textOf, type Drawn } from '../../testing/screen.ts'

standIn('react-dom', 'export const createPortal = (what) => what')
Object.assign(globalThis, { document: { body: {}, activeElement: null } })
const { default: ManageExternalRefDialog } = await import('./ManageExternalRefDialog.tsx')
const { default: ManageFieldProjectDialog } = await import('./ManageFieldProjectDialog.tsx')
const { default: ManageFrame } = await import('./ManageFrame.tsx')
const { withRefUpdate } = await import('./refRow.ts')

const SPEC = { id: 'x1', title: 'Parcels', description: null, externalKind: 'geojson', url: 'https://example.org/parcels.geojson', geometryType: 'polygon', color: '#2563eb', where: null, updated_at: '2026-01-01T00:00:00Z' }
const ROW = { ...SPEC, owner: true, sharedWithMe: false, favorite: false, canManage: true, shareLevel: 'owner', ownerId: 'u1', ownerName: 'Ana' }
const SHARES = { organizationOnly: false, publicAccess: false, groups: [] }

const frame = (d: Drawn) => findAll(d, (n) => (n.type as unknown) === ManageFrame)[0].props as { title: unknown; onChange: (id: string) => void }
const field = (d: Drawn, holds: string): Drawn => findAll(d, (n) => n.type === 'input' && n.props.value === holds)[0]
const press = (d: Drawn, label: string): void => act(findAll(d, (n) => n.type === 'button' && textOf(n) === label)[0], 'onClick')

test('a reference: Details hands the Catalog what the server answered, and nothing it was opened with', async () => {
  server((r) => {
    if (r.path.endsWith('/shares')) return SHARES
    if (r.method === 'PUT') return { ...SPEC, title: String(r.body.title), updated_at: '2026-06-01T00:00:00Z' }
    return r.path === '/external-refs/x1' ? SPEC : { groups: [] }
  })
  const handed: Record<string, unknown>[] = []
  const draw = mount(ManageExternalRefDialog as never, { refItem: ROW, accessToken: 't', onUpdated: (r: Record<string, unknown>) => void handed.push(r), onClose: () => {} } as never) as () => Drawn
  await settle(draw)
  frame(draw()).onChange('details')
  act(field(draw(), 'Parcels'), 'onChange', { target: { value: 'Parcels 2026' } })
  press(draw(), 'Save details')
  const d = await settle(draw)
  assert.equal(asked.filter((r) => r.method === 'PUT').length, 1)
  assert.equal(handed.length, 1)
  assert.equal(handed[0].title, 'Parcels 2026')
  for (const mine of ['shareLevel', 'favorite', 'ownerName', 'canManage'])
    assert.equal(mine in handed[0], false, `${mine} is the list's to know, as it stands now`)
  assert.equal(textOf(frame(d).title), 'Manage “Parcels 2026”', 'the title follows the rename')
})

test('the Catalog lays that answer over the row as it is now: sharing saved a moment ago stays', () => {
  // Opened as its owner's alone; Sharing saved as public; then Details saved.
  const opened = [ROW, { ...ROW, id: 'x2', title: 'Other' }]
  const afterSharing = opened.map((r) => (r.id === 'x1' ? { ...r, shareLevel: 'public' } : r))
  const afterDetails = withRefUpdate(afterSharing as never, { ...SPEC, title: 'Parcels 2026' } as never) as unknown as typeof opened
  assert.equal(afterDetails[0].title, 'Parcels 2026')
  assert.equal(afterDetails[0].shareLevel, 'public', 'not back to what it was when Manage opened')
  assert.equal(afterDetails[0].ownerName, 'Ana')
  assert.equal(afterDetails[1], afterSharing[1], 'no other row is touched')
  assert.equal(withRefUpdate(null, SPEC as never), null, 'a list not read yet stays unread')
})

test('a field project: the title follows a rename saved in Details', async () => {
  server((r) => (r.path.endsWith('/shares') ? SHARES : r.method === 'PATCH' ? {} : { groups: [] }))
  const draw = mount(ManageFieldProjectDialog as never, { accessToken: 't', project: { id: 'p1', title: 'Crew', description: '' }, onClose: () => {} } as never) as () => Drawn
  await settle(draw)
  frame(draw()).onChange('details')
  act(field(draw(), 'Crew'), 'onChange', { target: { value: 'Crew north' } })
  assert.equal(textOf(frame(draw()).title), 'Manage “Crew”', 'not while it is only typed')
  press(draw(), 'Save details')
  assert.equal(textOf(frame(await settle(draw)).title), 'Manage “Crew north”')
})

// A member may transfer what they own where the organization allows it, and that is read from the server. Until
// it has been read, "An administrator can transfer this reference" is not known to be true of this person.
test('a reference’s Settings does not say only an administrator can transfer it before that is known', async () => {
  const { renew, held } = await import('../../testing/screen.ts')
  renew(['talus-publisher'])
  const settings = held()
  server((r) => (r.path.endsWith('/shares') ? SHARES : r.path === '/org-settings' ? settings.answer : r.path === '/external-refs/x1' ? SPEC : { groups: [] }))
  const draw = mount(ManageExternalRefDialog as never, { refItem: ROW, accessToken: 't', onClose: () => {} } as never) as () => Drawn
  await settle(draw)
  frame(draw()).onChange('settings')
  assert.doesNotMatch(textOf(draw()), /An administrator can transfer/, 'not said while the organization’s rule is unread')
  settings.give({ publicAnonAccessEnabled: false, nonadminCanSharePublic: false, nonadminCanTransferOwnership: false })
  assert.match(textOf(await settle(draw)), /An administrator can transfer this reference to another owner\./, 'said once it is known')
  renew(['talus-admin', 'talus-publisher', 'talus-data-editor'])
})

// Saving a reference's Details asks its own server first whether the new address answers, and that server may
// take as long as it likes. While it is being asked nothing has been written, so Manage is not held: it can be
// closed, or the change discarded, and an answer that comes afterwards saves nothing.
test('while a reference’s new address is being checked Manage can be left, and nothing is saved afterwards', async () => {
  const { renew, held } = await import('../../testing/screen.ts')
  renew(['talus-admin', 'talus-publisher', 'talus-data-editor'])
  const remote = held()
  server((r) => {
    if (r.path.endsWith('/shares')) return SHARES
    if (r.path === '/external-refs/x1') return r.method === 'PUT' ? { ...SPEC, url: String(r.body.url) } : SPEC
    if (r.path === '/other.geojson') return remote.answer
    return { groups: [] }
  })
  asked.length = 0
  const draw = mount(ManageExternalRefDialog as never, { refItem: ROW, accessToken: 't', onClose: () => {} } as never) as () => Drawn
  await settle(draw)
  frame(draw()).onChange('details')
  act(field(draw(), SPEC.url), 'onChange', { target: { value: 'https://example.org/other.geojson' } })
  press(draw(), 'Save details')
  await settle(draw)
  const held1 = frame(draw()) as unknown as { busy: boolean; onDiscard: () => void }
  assert.equal(held1.busy, false, 'not held while the other server is asked')
  assert.equal(findAll(draw(), (n) => n.type === 'button' && /Checking|Saving/.test(textOf(n)))[0]?.props.disabled, true, 'the button itself waits')
  held1.onDiscard() // the person gives the change up
  remote.give({ type: 'FeatureCollection', features: [] })
  await settle(draw)
  assert.equal(asked.filter((r) => r.method === 'PUT').length, 0, 'the late answer saves nothing')
})

// "Discard what you entered?" says that the change has not been saved. So a save whose check has come back waits
// while Manage is asking, and what it does then is what the person answered.
type Held = { busy: boolean; onDiscard: () => void; onAsking: (now: boolean) => void }
async function checkingAnAddress({ title = '', now = () => SPEC as unknown } = {}) {
  const { renew, held } = await import('../../testing/screen.ts')
  renew(['talus-admin', 'talus-publisher', 'talus-data-editor'])
  const remote = held()
  server((r) => {
    if (r.path.endsWith('/shares')) return SHARES
    if (r.path === '/external-refs/x1') return r.method === 'PUT' ? { ...SPEC, url: String(r.body.url) } : now()
    if (r.path === '/other.geojson') return remote.answer
    if (r.path === '/third.geojson') return { type: 'FeatureCollection', features: [] }
    return { groups: [] }
  })
  asked.length = 0
  const draw = mount(ManageExternalRefDialog as never, { refItem: ROW, accessToken: 't', onClose: () => {} } as never) as () => Drawn
  await settle(draw)
  frame(draw()).onChange('details')
  act(field(draw(), SPEC.url), 'onChange', { target: { value: 'https://example.org/other.geojson' } })
  if (title) act(field(draw(), SPEC.title), 'onChange', { target: { value: title } })
  press(draw(), 'Save details')
  await settle(draw)
  return {
    draw,
    answers: async () => { remote.give({ type: 'FeatureCollection', features: [] }); await settle(draw) },
    manage: () => frame(draw()) as unknown as Held,
    saves: () => asked.filter((r) => r.method === 'PUT').length,
  }
}

test('a checked address is not saved behind the question; "Keep editing" lets the save go on', async () => {
  const c = await checkingAnAddress()
  c.manage().onAsking(true) // Close was pressed: Manage asks
  await c.answers()
  assert.equal(c.saves(), 0, 'nothing is saved while the question says that nothing has been')
  assert.equal(c.manage().busy, false, 'and Manage is not held')
  c.manage().onAsking(false) // "Keep editing"
  await settle(c.draw)
  assert.equal(c.saves(), 1, 'the save that was pressed goes on')
  assert.match(textOf(findAll(c.draw(), (n) => n.type === 'button' && /Save details/.test(textOf(n)))[0]), /Save details/)
})

test('"Discard", pressed after the other server has answered, saves nothing', async () => {
  const c = await checkingAnAddress()
  c.manage().onAsking(true) // another section was pressed
  await c.answers()
  c.manage().onDiscard()
  c.manage().onAsking(false)
  await settle(c.draw)
  assert.equal(c.saves(), 0)
})

test('an address changed while it was being checked is not saved, and that is said; put back, nothing is said', async () => {
  const other = 'https://example.org/other.geojson'
  const said = (d: Drawn): string => parts(d, 'DialogError').map(textOf).join('')
  const changed = await checkingAnAddress()
  act(field(changed.draw(), other), 'onChange', { target: { value: 'https://example.org/third.geojson' } })
  await changed.answers()
  assert.equal(changed.saves(), 0, 'the address checked is no longer the one in the form')
  assert.match(said(changed.draw()), /^The address was changed while it was being checked, so nothing was saved\./)
  assert.equal(findAll(changed.draw(), (n) => n.type === 'button' && textOf(n) === 'Save details')[0].props.disabled, false, 'it can be pressed again')

  // The title was changed as well: the address is put back, the title is still unsaved, and that is said.
  const both = await checkingAnAddress({ title: 'Parcels 2026' })
  act(field(both.draw(), other), 'onChange', { target: { value: SPEC.url } })
  await both.answers()
  assert.equal(both.saves(), 0)
  assert.match(said(both.draw()), /nothing was saved/)

  const spaced = await checkingAnAddress()
  act(field(spaced.draw(), other), 'onChange', { target: { value: `${other} ` } })
  await spaced.answers()
  assert.equal(spaced.saves(), 1, 'a space after it is the same address')

  const back = await checkingAnAddress()
  act(field(back.draw(), other), 'onChange', { target: { value: SPEC.url } })
  await back.answers()
  assert.equal(back.saves(), 0, 'the person took the change back')
  assert.equal(said(back.draw()), '')
})

test('two checks answered while the question is up: the one given up does not keep the other waiting', async () => {
  const c = await checkingAnAddress()
  c.manage().onDiscard() // the first check is given up, still out
  act(field(c.draw(), SPEC.url), 'onChange', { target: { value: 'https://example.org/third.geojson' } })
  const { held } = await import('../../testing/screen.ts')
  const second = held()
  server((r) => (r.path === '/third.geojson' ? second.answer : r.path === '/external-refs/x1' ? SPEC : r.path.endsWith('/shares') ? SHARES : { groups: [] }))
  press(c.draw(), 'Save details')
  await settle(c.draw)
  c.manage().onAsking(true)
  second.give({ type: 'FeatureCollection', features: [] })
  await settle(c.draw)
  await c.answers() // the first one last
  assert.equal(c.saves(), 0)
  c.manage().onAsking(false)
  await settle(c.draw)
  assert.equal(c.saves(), 1, 'the live one is saved, once')
  assert.equal(findAll(c.draw(), (n) => n.type === 'button' && /Checking/.test(textOf(n))).length, 0, 'and nothing is left waiting')
})

test('what somebody else changed while the address was being checked is kept', async () => {
  let title = SPEC.title
  const c = await checkingAnAddress({ now: () => ({ ...SPEC, title }) })
  title = 'Renamed by Bo'
  await c.answers()
  const put = asked.find((r) => r.method === 'PUT')!
  assert.equal(put.body.title, 'Renamed by Bo')
  assert.equal(put.body.url, 'https://example.org/other.geojson')
})

test('a failed check of an address the person has since taken away is not said', async () => {
  const { held } = await import('../../testing/screen.ts')
  const c = await checkingAnAddress()
  c.manage().onDiscard()
  const bad = held()
  server((r) => (r.path === '/other.geojson' ? bad.answer : r.path === '/external-refs/x1' ? SPEC : r.path.endsWith('/shares') ? SHARES : { groups: [] }))
  act(field(c.draw(), SPEC.url), 'onChange', { target: { value: 'https://example.org/other.geojson' } })
  press(c.draw(), 'Save details')
  await settle(c.draw)
  act(field(c.draw(), 'https://example.org/other.geojson'), 'onChange', { target: { value: SPEC.url } })
  bad.give(503)
  await settle(c.draw)
  assert.equal(parts(c.draw(), 'DialogError').map(textOf).join(''), '')
  assert.equal(c.saves(), 0)
})

test('an address somebody else changed during the check is not saved unchecked with the filter changed here', async () => {
  const { held } = await import('../../testing/screen.ts')
  const LAYER = { ...SPEC, externalKind: 'arcgis-feature', url: 'https://example.org/arcgis/rest/services/P/FeatureServer/0', where: 'a=1' }
  const remote = held()
  let url = LAYER.url
  server((r) => {
    if (r.path.endsWith('/shares')) return SHARES
    if (r.path === '/external-refs/x1') return { ...LAYER, url }
    if (r.path.startsWith('/arcgis/')) return remote.answer
    return { groups: [] }
  })
  asked.length = 0
  const draw = mount(ManageExternalRefDialog as never, { refItem: { ...ROW, ...LAYER }, accessToken: 't', onClose: () => {} } as never) as () => Drawn
  await settle(draw)
  frame(draw()).onChange('details')
  act(field(draw(), 'a=1'), 'onChange', { target: { value: 'a=2' } })
  press(draw(), 'Save details')
  await settle(draw)
  url = 'https://example.org/arcgis/rest/services/Q/FeatureServer/0' // somebody else, meanwhile
  remote.give({ type: 'Feature Layer', name: 'P', geometryType: 'esriGeometryPolygon', supportedQueryFormats: 'JSON, geoJSON', count: 1, features: [] })
  await settle(draw, 12)
  assert.equal(asked.filter((r) => r.method === 'PUT').length, 0)
  assert.match(parts(draw(), 'DialogError').map(textOf).join(''), /nothing was saved/)
})

test('Manage closed, or a question answered with Discard, during the last read: nothing is saved', async () => {
  const { held } = await import('../../testing/screen.ts')
  let reads = 0
  const last = held()
  const c = await checkingAnAddress({ now: () => (++reads === 1 ? SPEC : last.answer) })
  await c.answers()
  assert.equal(reads, 2, 'the reference is being read again')
  assert.equal(c.manage().busy, false, 'and Manage can still be left')
  c.manage().onAsking(true)
  last.give(SPEC)
  await settle(c.draw)
  assert.equal(c.saves(), 0, 'a question that came up during the read is waited for')
  c.manage().onDiscard()
  c.manage().onAsking(false)
  await settle(c.draw)
  assert.equal(c.saves(), 0)
})
