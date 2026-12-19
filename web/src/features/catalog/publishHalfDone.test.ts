/// <reference types="node" />
// Works the Open Data tab and the Manage dialogs against a made-up server that makes an item public and then
// fails, or whose answer is lost. What the screen says afterwards must be how the item stands.
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

import { setDrive } from '../../testing/portalModules.ts'

setDrive(true)
registerHooks({
  resolve: (specifier, context, next) =>
    specifier === '@/lib/auth/roles'
      ? { url: 'data:text/javascript,export const useIsAdmin = () => true; export const useIsPublisher = () => true', format: 'module', shortCircuit: true }
      : next(specifier, context),
})
Object.assign(globalThis, { window: { location: { host: 'talus.example.org', origin: 'https://talus.example.org', protocol: 'https:' } } })
const { mount, findAll, textOf } = await import('../../testing/standInReact.ts')
const { default: CurateSection } = await import('./CurateSection.tsx')
const { default: SharingSection } = await import('./SharingSection.tsx')
const { default: ManageTabs } = await import('./ManageTabs.tsx')
const { default: ManageLayerDialog } = await import('./ManageLayerDialog.tsx')
const { default: ManageRasterDialog } = await import('./ManageRasterDialog.tsx')
const { default: ManageMapDialog } = await import('./ManageMapDialog.tsx')

/** Where a publish stops. `lost`: all of it is done and only the answer does not arrive. */
type Stop = 'before' | 'half' | 'lost' | null

const world = { public: false, curated: false, stop: null as Stop, readable: true, refused: new Set<string>(), lost: new Set<string>(), shared: new Set<string>(), asked: [] as string[] }
const start = (now: Partial<typeof world> = {}): void => void Object.assign(world, { public: false, curated: false, stop: null, readable: true, refused: new Set(), lost: new Set(), shared: new Set(), asked: [] }, now)

const curation = () => ({ curated: world.curated, public: world.public, metadataComplete: true, missing: [], canManage: true, canCurate: true, publicSharePermitted: true })

globalThis.fetch = (async (url: string | URL, init?: RequestInit) => {
  const path = new URL(String(url)).pathname
  const method = init?.method ?? 'GET'
  world.asked.push(`${method} ${path}`)
  const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
  const away = () => answer({ detail: 'authorization service unavailable' }, 503)
  if (path.endsWith('/curate')) {
    const publish = method === 'POST'
    if (world.stop === 'before') return answer({ detail: 'not now' }, 422)
    if (publish) world.public = true
    if (world.stop === 'half') return away()
    world.curated = publish
    if (world.stop === 'lost') throw new TypeError('Failed to fetch')
    return answer(curation())
  }
  if (path.endsWith('/public-share')) {
    const id = path.split('/').at(-2)!
    if (world.refused.has(id)) return away()
    world.shared.add(id)
    if (world.lost.has(id)) throw new TypeError('Failed to fetch')
    return answer({ publicAccess: true, canManage: true })
  }
  if (!world.readable) return away()
  if (path.endsWith('/curation')) return answer(curation())
  if (path.endsWith('/public-layer-review')) {
    const layer = (n: number) => ({ layerId: `tal_0000000${n}`, title: `Layer ${n}`, isPublic: world.shared.has(`tal_0000000${n}`), canManage: true })
    return answer({ layers: [layer(1), layer(2)], rasters: [{ rasterId: 'r1', title: 'Photo', isPublic: world.shared.has('r1'), canManage: true }] })
  }
  if (path.endsWith('/shares')) {
    if (method === 'PUT') world.public = (JSON.parse(String(init?.body)) as { publicAccess: boolean }).publicAccess
    return answer({ organizationOnly: false, publicAccess: world.public, groups: [] })
  }
  if (path.endsWith('/settings')) return answer({ publicAnonAccessEnabled: true, nonadminCanSharePublic: true, nonadminCanTransferOwnership: true, downloadable: true })
  return answer([])
}) as typeof fetch

const settle = () => new Promise((done) => setTimeout(done, 10))

/** Publish from the Open Data tab; what the screen says after it, and what the dialog around it is told. */
async function act(itemKind: 'layer' | 'raster', button: 'publish' | 'remove', times = 1) {
  const told: unknown[] = []
  const draw = mount(CurateSection, {
    layerId: 'i1', itemKind, accessToken: 't', publicEnabled: true, onGoToMetadata: () => {}, onCuratedChange: (now: unknown) => void told.push(now),
  })
  const press = (name: string): void => {
    const [b] = findAll(draw(), (n) => n.type === 'button' && textOf(n).startsWith(name))
    assert.ok(b, name)
    ;(b.props.onClick as () => void)()
  }
  draw()
  await settle()
  if (button === 'publish') {
    press('Curate into Open Data')
    for (; times > 0; times--) {
      press('Yes, publish publicly')
      await settle()
    }
  } else press('Remove from Open Data')
  await settle()
  return { told, says: textOf(draw()) }
}

for (const kind of ['layer', 'raster'] as const) {
  test(`${kind}: a publish that stops half way says that it is public now, and the dialog is told`, async () => {
    start({ stop: 'half' })
    const { told, says } = await act(kind, 'publish')
    assert.equal(told.length, 1)
    assert.equal((told[0] as { public: boolean }).public, true)
    assert.match(says, /authorization service unavailable/)
    const still = /This is public now\. Publish again to finish, or make it private under Sharing\./
    assert.match(says, still)

    start({ stop: 'half' })
    const twice = await act(kind, 'publish', 2)
    assert.equal(twice.told.length, 1, 'the second try changed nothing')
    assert.match(twice.says, still)
  })

  test(`${kind}: a publish whose answer was lost is shown as what it is: published`, async () => {
    start({ stop: 'lost' })
    const { told, says } = await act(kind, 'publish')
    assert.equal(told.length, 1)
    assert.match(says, /Published to Open Data/)
    assert.doesNotMatch(says, /failed|public now/i)
  })

  test(`${kind}: a refusal that changed nothing does not reach the Sharing tab, where a choice may wait to be saved`, async () => {
    for (const before of [{}, { public: true }]) {
      start({ stop: 'before', ...before })
      const { told, says } = await act(kind, 'publish')
      assert.deepEqual(told, [])
      assert.match(says, /not now/)
      assert.doesNotMatch(says, /public now/, 'nothing became public by it')
    }
  })

  test(`${kind}: when it cannot be found out, the screen says so and the dialog reads the sharing again`, async () => {
    start({ stop: 'half' })
    const real = globalThis.fetch
    globalThis.fetch = (async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') world.readable = false
      return real(url, init)
    }) as typeof fetch
    try {
      const { told, says } = await act(kind, 'publish')
      assert.deepEqual(told, [null])
      assert.match(says, /This may be public now\. Look under Sharing to see how it stands\./)
    } finally {
      globalThis.fetch = real
    }
  })

  test(`${kind}: a publish that went through after all is not called failed once that has been read`, async () => {
    start()
    const real = globalThis.fetch
    globalThis.fetch = (async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') Object.assign(world, { public: true, curated: true, readable: false })
      if (init?.method === 'POST') throw new TypeError('Failed to fetch')
      return real(url, init)
    }) as typeof fetch
    try {
      const props = { layerId: 'i1', itemKind: kind, accessToken: 't', publicEnabled: true, onGoToMetadata: () => {} }
      const draw = mount(CurateSection, props)
      const press = (name: string) => (findAll(draw(), (n) => n.type === 'button' && textOf(n).startsWith(name))[0].props.onClick as () => void)()
      draw()
      await settle()
      press('Curate into Open Data')
      press('Yes, publish publicly')
      await settle()
      assert.match(textOf(draw()), /Action failed.*This may be public now/)
      world.readable = true
      props.accessToken = 'renewed'
      draw()
      await settle()
      assert.match(textOf(draw()), /Published to Open Data/)
      assert.doesNotMatch(textOf(draw()), /failed|public now/i)
    } finally {
      globalThis.fetch = real
    }
  })

  test(`${kind}: taken out of Open Data with the answer lost, it is shown as taken out`, async () => {
    start({ public: true, curated: true, stop: 'lost' })
    const { told, says } = await act(kind, 'remove')
    assert.equal(told.length, 1)
    assert.doesNotMatch(says, /Published to Open Data|failed|public now/i)
  })

  test(`${kind}: the dialog shows the sharing as it stands after a publish, and the catalog row follows`, async () => {
    start()
    const badges: (string | null)[] = []
    const props = { accessToken: 't', onClose: () => {}, onSharesChange: (level: string | null) => void badges.push(level) }
    const draw = kind === 'layer'
      ? mount(ManageLayerDialog, { ...props, layer: { id: 'tal_00000001', geomType: 'point' } } as never)
      : mount(ManageRasterDialog, { ...props, raster: { id: 'r1', title: 'Photo' } } as never)
    const part = (type: unknown) => findAll(draw(), (n) => n.type === type)[0]
    const tab = (name: string) => (part(ManageTabs).props.onChange as (t: string) => void)(name)
    draw()
    await settle()
    ;(part(SharingSection).props.onLevelChange as (l: string) => void)('org') // a choice not yet saved
    tab('opendata')
    assert.ok(part(CurateSection))
    tab('sharing')
    assert.equal(part(SharingSection).props.level, 'org', 'looking at the other tab does not drop it')

    tab('opendata')
    const changed = part(CurateSection).props.onCuratedChange as (now: unknown) => void
    world.public = true
    changed({ public: true })
    assert.equal(badges.at(-1), 'public', 'at once, also if the dialog is closed now')
    tab('sharing')
    assert.equal(part(SharingSection), undefined, 'no choices until it has been read again')
    await settle()
    assert.equal(part(SharingSection).props.level, 'public')

    tab('opendata')
    world.public = false
    ;(part(CurateSection).props.onCuratedChange as (now: unknown) => void)(null) // it could not be found out
    assert.equal(badges.at(-1), null, 'no badge rather than one that may be untrue')
    draw()
    await settle()
    assert.equal(badges.at(-1), 'owner', 'the row is given what the dialog then read')
  })
}

/** A map made public, at the step that offers to make its two layers and its raster public too. */
async function review() {
  const rows: string[] = []
  const closed: true[] = []
  const draw = mount(ManageMapDialog, {
    map: { id: 'm1', title: 'Roads' }, accessToken: 't', onClose: () => void closed.push(true), onItemPublic: (kind: string, id: string) => void rows.push(`${kind} ${id}`),
  } as never)
  const press = async (name: string): Promise<void> => {
    const [b] = findAll(draw(), (n) => n.type === 'button' && textOf(n) === name)
    assert.ok(b, name)
    ;(b.props.onClick as () => void)()
    await settle()
  }
  draw()
  await settle()
  ;(findAll(draw(), (n) => n.type === SharingSection)[0].props.onLevelChange as (l: string) => void)('public')
  await press('Save')
  return { rows: () => [...new Set(rows)], closed, press, says: () => textOf(draw()) }
}

test('layers and rasters made public from a map: each row follows, also when a later one fails', async () => {
  for (const readable of [true, false]) {
    start({ refused: new Set(['tal_00000002']) })
    const d = await review()
    world.readable = readable // whether it can be read afterwards which of them are public
    await d.press('Update sharing')
    assert.deepEqual(d.rows(), ['layer tal_00000001'])
    assert.match(d.says(), /authorization service unavailable/)
    assert.doesNotMatch(d.says(), /Layer 1/, 'it is public: not listed as not')
    assert.match(d.says(), /Layer 2.*Photo/)

    world.readable = true
    world.refused.clear()
    await d.press('Update sharing')
    assert.deepEqual(d.rows(), ['layer tal_00000001', 'layer tal_00000002', 'raster r1'])
    assert.equal(d.closed.length, 1)
  }
})

test('one made public from a map with only the answer lost is not listed as not public, and its row follows', async () => {
  start({ lost: new Set(['tal_00000002']) })
  const d = await review()
  await d.press('Update sharing')
  assert.deepEqual(d.rows(), ['layer tal_00000001', 'layer tal_00000002'])
  assert.match(d.says(), /Failed to fetch/)
  assert.doesNotMatch(d.says(), /Layer [12]/)
  assert.match(d.says(), /Photo/)

  start({ lost: new Set(['r1']) }) // the last one: then all of it is done
  const last = await review()
  await last.press('Update sharing')
  assert.deepEqual(last.rows(), ['layer tal_00000001', 'layer tal_00000002', 'raster r1'])
  assert.equal(last.closed.length, 1)
})
