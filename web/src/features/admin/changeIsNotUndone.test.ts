/// <reference types="node" />
// A list is read again at each renewal of the sign-in. A slow answer to such a read, begun before a change was made
// on the screen, must not put back what the change took away; nor may its failure be said over the newer list.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, held, mount, parts, renew, server, settle, textOf, type Asked, type Drawn } from '../../testing/screen.ts'

const { default: UsersView } = await import('./UsersView.tsx')
const { default: ServiceAccountsView } = await import('./ServiceAccountsView.tsx')
const { default: AccessTokens } = await import('../profile/AccessTokens.tsx')

const LISTS = {
  'a person disabled': {
    view: UsersView, path: '/admin/users', button: 'Disable', was: 'active', is: 'disabled',
    list: (on: boolean) => ({ users: [{ id: 'j', username: 'joe', display_name: 'Joe', email: null, active: on, role: 'talus-viewer', can_sign_in: true, groups: [], last_seen_at: null }] }),
  },
  'a service account disabled': {
    view: ServiceAccountsView, path: '/service-accounts', button: 'Disable', was: 'enabled', is: 'disabled',
    list: (on: boolean) => ({ service_accounts: [{ client_id: 'sa1', name: 'Nightly', created_at: '2026-01-01', access_mode: 'read-only', enabled: on, groups: [] }] }),
  },
  'a token revoked': {
    view: AccessTokens, path: '/me/tokens', button: 'Revoke', was: 'active', is: 'revoked',
    list: (on: boolean) => ({ tokens: [{ id: 't1', label: 'Pro', scope: 'read_only', created_at: '2026-01-01', expires_at: null, last_used_at: null, revoked_at: on ? null : '2026-01-02' }] }),
  },
}

for (const [name, l] of Object.entries(LISTS)) {
  test(`${name} stays so when an older read answers, or fails, after it`, async () => {
    for (const late of ['an old list', 'lost']) {
      let on = true
      let hold: Promise<unknown> | null = null
      const isList = (r: Asked) => r.method === 'GET' && r.path === l.path
      server((r) => {
        if (r.method !== 'GET') {
          on = false
          return {}
        }
        if (!isList(r)) return { groups: [] }
        const then = l.list(on)
        return hold ? hold.then((a) => a ?? then) : then
      })
      const props = { accessToken: 't1' }
      const draw = mount(l.view as (p: typeof props) => unknown, props)
      const state = (d: Drawn) => findAll(d, (n) => /^sa-badge sa-badge--(on|off)$/.test(String(n.props.className))).map(textOf).join()
      assert.equal(state(await settle(draw)), l.was)
      const slow = held()
      hold = slow.answer
      renew()
      props.accessToken = 't2'
      await settle(draw)
      hold = null
      // a button in the row, or (for a person) an act in the row's menu
      const [inMenu] = findAll(draw(), (n) => (n.type as { name?: string }).name === 'MenuItem' && textOf(n) === l.button)
      if (inMenu) act(inMenu, 'onSelect')
      else act(findAll(draw(), (n) => n.type === 'button' && textOf(n) === l.button)[0], 'onClick')
      act(parts(await settle(draw), 'ConfirmDialog')[0], 'onConfirm')
      assert.equal(state(await settle(draw)), l.is)
      slow.give(late === 'lost' ? 'lost' : undefined)
      const d = await settle(draw)
      assert.equal(state(d), l.is, late)
      assert.deepEqual(parts(d, 'ReadFailed'), [], late)
    }
  })
}
