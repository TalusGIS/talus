/// <reference types="node" />
// The top bar's New menu. Choosing an entry takes the menu off the page, and the entry with it; the keyboard is
// given to the New button, which is in the bar on every page, so that a wizard the entry opens has somewhere to
// give the keyboard back to when it closes.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, hasKeyboard, mount, parts, renew, server, settle, standIn, wentTo, type Drawn } from '../../testing/screen.ts'

// The bar reads the theme and the release notice; neither is what is tested here.
standIn('@/lib/theme', 'export const useTheme = () => ({ theme: "light", toggle: () => {} })')
const { default: NavBar } = await import('./NavBar.tsx')

const newButton = (d: Drawn): Drawn => findAll(d, (n) => n.type === 'button' && n.props['aria-haspopup'] === 'menu' && String(n.props.className).includes('navbar__new'))[0]

test('choosing an entry of the New menu puts the keyboard on the New button and goes where the entry leads', async () => {
  renew(['talus-publisher'])
  server(() => 404)
  const draw = mount(NavBar as never, {} as never) as () => Drawn
  await settle(draw)
  act(newButton(draw()), 'onClick', { currentTarget: { getBoundingClientRect: () => ({ left: 10, bottom: 40 }) } })
  const menu = parts(draw(), 'LayerContextMenu')[0]
  const entries = menu.props.items as { label: string; onSelect: () => void }[]
  assert.equal(hasKeyboard(newButton(draw())), false)
  entries.find((e) => e.label === 'Layer')!.onSelect()
  assert.equal(parts(draw(), 'LayerContextMenu').length, 0, 'the menu is gone')
  assert.equal(hasKeyboard(newButton(draw())), true)
  assert.deepEqual(wentTo, ['/catalog?new=layer'])
})
