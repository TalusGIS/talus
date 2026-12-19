/// <reference types="node" />
// The editor of a calculated field reads three lists to choose from. A lost one was taken for an empty one, with
// "None to choose", and never asked for again while the editor was open.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, server, settle, textOf, type Asked, type Drawn } from '../../testing/screen.ts'

const { default: FieldCalcEditor } = await import('./FieldCalcEditor.tsx')

const field = (fieldKey: string, dataType: string, domainId: string | null = null) => ({ id: fieldKey, fieldKey, label: fieldKey, dataType, domainId, active: true, sortOrder: 1 })
const target = { ...field('zone', 'coded', 'zones'), calc: { op: 'lookup', layer: 'wards', layerKey: 'ward', key: 'ward', take: 'zone' }, calcMode: 'always' }
const good = (r: Asked): unknown =>
  r.path.startsWith('/me/layers') ? { layers: [{ id: 'wards', displayName: 'Wards', canManage: true, geomType: 'polygon', sourceLayerId: null }] }
    : r.path.startsWith('/custom-domains') ? { values: [{ code: 'z1', label: 'Zone 1' }] }
      : { fields: [field('ward', 'text'), field('zone', 'coded', 'zones')] }
const LOST: Record<string, [(r: Asked) => boolean, string]> = {
  layers: [(r) => r.path.startsWith('/me/layers'), 'Your layers'],
  fields: [(r) => r.path.startsWith('/layers/wards'), 'That layer’s fields'],
  codes: [(r) => r.path.startsWith('/custom-domains'), 'A pick list'],
}
const line = (d: Drawn) => parts(d, 'ReadFailed').map((n) => `${String(n.props.what)} ${String(n.props.why)}`)
const options = (d: Drawn, label: string) => findAll(findAll(d, (n) => n.type === 'select' && n.props['aria-label'] === label), (n) => n.type === 'option').map(textOf)

const open = () => {
  const props = { layerId: 'hyd', field: target, fields: [field('ward', 'text')], isPoint: true, located: true, accessToken: 'a', onClose() {}, onSaved() {} }
  return { props, draw: mount(FieldCalcEditor as unknown as (p: typeof props) => unknown, props) }
}

for (const [name, [isIt, what]] of Object.entries(LOST)) {
  test(`${name}: a lost list is said to be lost, and is asked for again`, async () => {
    for (const again of ['Try again', 'a renewal']) {
      server((r) => (isIt(r) ? 503 : good(r)))
      const { props, draw } = open()
      let d = await settle(draw)
      assert.deepEqual(line(d), [`${what} status 503`])
      assert.doesNotMatch(textOf(d), /None to choose|Loading…/)
      server(good)
      if (again === 'Try again') act(parts(d, 'ReadFailed')[0], 'onRetry')
      else props.accessToken = 'b'
      d = await settle(draw)
      assert.deepEqual(line(d), [], again)
      assert.deepEqual(options(d, 'Other layer'), ['choose a layer…', 'Wards'])
      assert.deepEqual(options(d, 'Field to copy'), ['choose a field…', 'zone'])
    }
  })
}

test('what was read stays when it cannot be read again, and a refused pick list is not a lost one', async () => {
  server((r) => (LOST.codes[0](r) ? 404 : good(r)))
  const { props, draw } = open()
  assert.deepEqual(line(await settle(draw)), [])
  server(() => 503)
  props.accessToken = 'b'
  const d = await settle(draw)
  assert.deepEqual(options(d, 'Field to copy'), ['choose a field…', 'zone'])
  assert.deepEqual(line(d), [])
})
