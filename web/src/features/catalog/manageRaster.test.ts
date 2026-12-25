/// <reference types="node" />
// A raster's Manage: the download setting is read by itself, so its read can fail by itself and must then be
// able to be asked for again, and a good read must take the old failure off the screen. And the line under the
// name must not go back to how the item was shared when Manage opened, once Open Data has changed that here.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, server, settle, standIn, type Drawn } from '../../testing/screen.ts'

standIn('react-dom', 'export const createPortal = (what) => what')
Object.assign(globalThis, { document: { body: {}, activeElement: null }, window: { location: { origin: 'https://portal.example.org' } } })
const { default: ManageRasterDialog } = await import('./ManageRasterDialog.tsx')
const { default: ManageLayerDialog } = await import('./ManageLayerDialog.tsx')
const { default: ManageFrame } = await import('./ManageFrame.tsx')
const { aboutShare } = await import('./aboutShare.ts')

const RASTER = { id: 'r1', title: 'Elevation', ownerId: 'u1', ownerName: 'Ana', shareLevel: 'owner' }
const SHARES = { organizationOnly: false, publicAccess: false, groups: [] }
const frame = (d: Drawn) => findAll(d, (n) => (n.type as unknown) === ManageFrame)[0].props as { about: Drawn; onChange: (id: string) => void }
const switches = (d: Drawn): Drawn[] => parts(d, 'SettingRow')

/** A server whose answer about the download setting can be turned from a refusal to an answer. */
function serve(settings: { ok: boolean }): void {
  server((r) => {
    if (r.path === '/rasters/r1/settings') return settings.ok ? { downloadable: true } : 503
    if (r.path.endsWith('/shares')) return SHARES
    if (r.path === '/org-settings') return { publicAnonAccessEnabled: true, nonadminCanSharePublic: true, nonadminCanTransferOwnership: false }
    return []
  })
}
const open = () => {
  const props = { raster: RASTER, accessToken: 'token-1', onClose: () => {} }
  return { props, draw: mount(ManageRasterDialog as never, props as never) as () => Drawn }
}

test('the download setting’s read failed: it says so with a way to ask again, and a good answer takes the failure away', async () => {
  const settings = { ok: false }
  serve(settings)
  const { draw } = open()
  await settle(draw)
  frame(draw()).onChange('settings')
  let d = await settle(draw)
  const failed = parts(d, 'ReadFailed')[0]
  assert.ok(failed, 'the failed read is said, with Try again')
  assert.equal(failed.props.what, 'This raster’s download setting')
  assert.equal(failed.props.stale ?? false, false, 'nothing was read before')
  assert.equal(switches(d).length, 0, 'and no row saying "Loading…" beside it')
  settings.ok = true
  act(failed, 'onRetry')
  d = await settle(draw)
  assert.equal(switches(d)[0].props.checked, true, 'the switch is drawn as the server answered')
  assert.equal(switches(d)[0].props.error ?? null, null, 'with no failure left under it')
  assert.equal(parts(d, 'ReadFailed').length, 0)
})

test('a later read that succeeds by itself (a renewed sign-in) leaves no old failure under the switch', async () => {
  const settings = { ok: false }
  serve(settings)
  const { draw, props } = open()
  await settle(draw)
  frame(draw()).onChange('settings')
  await settle(draw)
  settings.ok = true
  props.accessToken = 'token-2' // what a renewal of the sign-in hands the dialog
  const d = await settle(draw)
  assert.equal(switches(d)[0].props.checked, true)
  assert.equal(switches(d)[0].props.error ?? null, null)
  assert.equal(parts(d, 'ReadFailed').length, 0)
})

// ---- the line under the name --------------------------------------------------------------------------------

test('how the line says an item is shared: what was read; else what Open Data left; else the row’s own', () => {
  assert.equal(aboutShare('groups', undefined, 'owner'), 'groups', 'what this dialog read')
  assert.equal(aboutShare(null, undefined, 'owner'), 'owner', 'not read yet: the row it was opened from')
  assert.equal(aboutShare(null, undefined, undefined), null)
  assert.equal(aboutShare(null, { public: true }, 'owner'), 'public', 'Open Data made it public: not the row’s "Not shared"')
  assert.equal(aboutShare(null, { public: false }, 'public'), null, 'Open Data changed it and it is not public: not known until read')
  assert.equal(aboutShare(null, null, 'owner'), null, 'it may have changed: not known')
  assert.equal(aboutShare('organization', { public: true }, 'owner'), 'organization', 'a read always wins')
})

for (const [kind, Dialog, item] of [
  ['a raster', ManageRasterDialog, { raster: RASTER }],
  ['a layer', ManageLayerDialog, { layer: { id: 'tal_a', displayName: 'Hydrants', geomType: 'point', owner: true, ownerId: 'u1', ownerName: 'Ana', shareLevel: 'owner', renderMode: 'tiles' } }],
] as const) {
  test(`${kind} made public in Open Data: while its sharing is read again the line says Public, not what the row said`, async () => {
    const shares = { ok: true }
    server((r) => {
      if (r.path.endsWith('/shares')) return shares.ok ? SHARES : 503
      if (r.path === '/org-settings') return { publicAnonAccessEnabled: true, nonadminCanSharePublic: true, nonadminCanTransferOwnership: false }
      if (r.path.endsWith('/settings')) return { downloadable: true }
      return []
    })
    const draw = mount(Dialog as never, { ...item, accessToken: 't', onClose: () => {} } as never) as () => Drawn
    await settle(draw)
    assert.equal(frame(draw()).about.props.sharedAs, 'owner', 'as read')
    frame(draw()).onChange('opendata')
    const curate = parts(await settle(draw), 'CurateSection')[0]
    shares.ok = false // the read that follows fails, so the line has only what it was told
    act(curate, 'onCuratedChange', { curated: true, public: true })
    const d = await settle(draw)
    assert.equal(frame(d).about.props.sharedAs, 'public')
  })
}
