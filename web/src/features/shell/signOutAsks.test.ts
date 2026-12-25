/// <reference types="node" />
// Sign out with unsaved work on the page. The browser's own "Leave site?" was the only question, and its Cancel
// kept nothing: by then the sign-in had been taken away and the editor with it. So the portal asks first, with
// its own question, and signs out only on the answer.
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

import { act, hasKeyboard, mount, parts, settle, standIn, type Drawn } from '../../testing/screen.ts'

const did: string[] = []
const claims = Buffer.from(JSON.stringify({ sub: 'ana', realm_access: { roles: ['talus-publisher'] } })).toString('base64url')
Object.assign(globalThis, {
  __auth: {
    isAuthenticated: true, isLoading: false, user: { access_token: `a.${claims}.s`, profile: { sub: 'ana', name: 'Ana' } },
    signoutRedirect: async () => void did.push('signed out'),
  },
})
standIn('react-oidc-context', 'export const useAuth = () => globalThis.__auth')
standIn('@/lib/theme', 'export const useTheme = () => ({ theme: "light", toggle: () => {} })')
standIn('@/lib/offline/signOutCaches', 'export const dropSignOutCaches = async () => {}')
const { default: NavBar } = await import('./NavBar.tsx')
const { goingAnyway, holdsWork } = await import('../../components/unsavedWork.ts')

beforeEach(() => void (did.length = 0))

async function pressSignOut(draw: () => Drawn): Promise<void> {
  const chip = parts(draw(), 'button').find((b) => String(b.props.className).includes('navbar__identity') || b.props['aria-haspopup'] === 'menu' && !String(b.props.className).includes('navbar__new'))!
  act(chip, 'onClick', { currentTarget: { getBoundingClientRect: () => ({ left: 10, bottom: 40, right: 200 }) } })
  const menu = parts(draw(), 'LayerContextMenu').find((m) => m.props.ariaLabel === 'Account')!
  ;(menu.props.items as { label: string; onSelect: () => void }[]).find((i) => i.label === 'Sign out')!.onSelect()
  await settle(draw)
}
const question = (d: Drawn): Drawn | undefined => parts(d, 'ConfirmDialog')[0]

test('with nothing unsaved, Sign out signs out at once', async () => {
  const draw = mount(NavBar as never, {} as never) as () => Drawn
  await settle(draw)
  await pressSignOut(draw)
  assert.equal(question(draw()), undefined)
  assert.deepEqual(did, ['signed out'])
})

test('with unsaved work, Sign out asks first; Cancel keeps everything, and the answer signs out with no second warning', async () => {
  const off = holdsWork('dashboard', () => true)
  try {
    const draw = mount(NavBar as never, {} as never) as () => Drawn
    await settle(draw)
    await pressSignOut(draw)
    const asked = question(draw())!
    assert.equal(asked.props.title, 'Sign out without saving?')
    assert.equal(hasKeyboard(parts(draw(), 'button').find((b) => b.props.className === 'navbar__user-chip')), true, 'the question gives the keyboard back to the button, not to the entry that went with its menu')
    assert.match(String(asked.props.consequence), /Your changes to this dashboard are not saved\. They will be lost if you sign out\./)
    assert.equal(asked.props.confirmLabel, 'Sign out')
    assert.deepEqual(did, [], 'nothing is signed out before the answer')
    act(asked, 'onCancel')
    assert.equal(question(draw()), undefined)
    assert.deepEqual(did, [], 'Cancel keeps the sign-in, and the work with it')
    assert.equal(goingAnyway(), false)
    await pressSignOut(draw)
    act(question(draw()), 'onConfirm')
    await settle(draw)
    assert.deepEqual(did, ['signed out'])
    assert.equal(goingAnyway(), true, 'the browser is not made to ask again as the page leaves')
  } finally {
    off()
  }
})
