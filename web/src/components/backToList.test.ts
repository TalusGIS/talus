/// <reference types="node" />
// The way back from one item's page to the list it is in.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { mount, textOf } from '../testing/screen.ts'

const { default: BackToList } = await import('./BackToList.tsx')

test('it is a link to the list, named for the list', () => {
  const d = mount(BackToList, { to: '/catalog?tab=dashboards', label: 'Dashboards' } as never)()
  assert.equal(d.props.to, '/catalog?tab=dashboards')
  assert.equal(textOf(d).trim(), 'Dashboards')
})
