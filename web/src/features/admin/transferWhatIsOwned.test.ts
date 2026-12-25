/// <reference types="node" />
// Transfer says what it is about to move before anything is pressed, groups included: the new owner of a group is
// let into it, and the administrator must be able to read that first. And a person who owns only groups can be
// transferred from, or the refusal to delete them would send the administrator to a button that is turned off.
// What a transfer cannot mend (a report the new owner cannot run, crews signed in as the person who left) is named
// with what to do about it; and what stops with an account is said before it is disabled.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, asked, findAll, mount, parts, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { default: UsersView } = await import('./UsersView.tsx')

const person = (id: string, name: string, active: boolean) => ({
  id, username: id, display_name: name, email: null, active, role: 'talus-viewer', can_sign_in: true, groups: [], last_seen_at: null,
})
const NONE = {
  maps: 0, layers: 0, rasters: 0, field_projects: 0, picklists: 0, dashboards: 0, stories: 0, reports: 0, groups: 0,
  scheduled_reports: 0, crew_projects: 0, live_project_files: 0,
}
const MOVED = {
  from_user: 'j', to_user: 's', moved_maps: [], moved_layers: [], moved_rasters: [], moved_field_projects: [],
  moved_picklists: [], moved_dashboards: [], moved_stories: [], moved_reports: [], moved_groups: [],
  blocked_reports: [], projects_to_remake: [], renamed_picklists: [], failed: [],
}

const button = (d: Drawn, said: string) => findAll(d, (n) => n.type === 'button' && textOf(n) === said)[0]
/** One of a person's acts. They are in the row's menu, all but Edit. */
const rowAct = (d: Drawn, said: string): void =>
  act(findAll(d, (n) => (n.type as { name?: string }).name === 'MenuItem' && textOf(n) === said)[0], 'onSelect')
const read = (d: Drawn) => textOf(d).replace(/\s+/g, ' ')

/** The Transfer dialog of a person who has left, or not yet, and owns this much. */
async function dialog(owned: unknown, answer: unknown = MOVED, active = false): Promise<() => Drawn> {
  server((r) => {
    if (r.path === '/admin/users') return { users: [person('j', 'Pat Example', active), person('s', 'Sam', true)] }
    if (r.path.endsWith('/owned-content')) return owned
    if (r.path.endsWith('/reassign-content')) return answer
    return { groups: [] }
  })
  const page = mount(UsersView as () => unknown, {})
  rowAct(await settle(page), 'Transfer…')
  const part = parts(page(), 'ReassignModal')[0]
  return mount(part.type as unknown as (p: unknown) => unknown, part.props)
}

async function transfer(draw: () => Drawn): Promise<Drawn> {
  act(parts(await settle(draw), 'select')[0], 'onChange', { target: { value: 's' } })
  act(button(draw(), 'Transfer'), 'onClick')
  return settle(draw)
}

test('it says which items and groups will move, and that the new owner is let into the groups', async () => {
  const said = read(await settle(await dialog({ ...NONE, maps: 1, layers: 3, rasters: 1, field_projects: 2, groups: 2 })))
  assert.match(said, /1 map, 3 layers, 1 raster and 2 field projects will be transferred\./)
  assert.match(said, /2 groups will be transferred\. The new owner becomes a member of each one, with a member’s access to everything shared with them\./)
  const one = read(await settle(await dialog({ ...NONE, groups: 1 })))
  assert.match(one, /1 group will be transferred\. The new owner becomes a member of it, with a member’s access to everything shared with it\./)
  assert.doesNotMatch(read(await settle(await dialog({ ...NONE, maps: 2 }))), /member/)
})

test('a person who owns only a group can be transferred from', async () => {
  const draw = await dialog({ ...NONE, groups: 1 }, { ...MOVED, moved_groups: ['parks'] })
  assert.equal(button(await settle(draw), 'Transfer').props.disabled, true, 'not before somebody is chosen')
  const d = await transfer(draw)
  assert.deepEqual(asked.filter((r) => r.method === 'POST').map((r) => [r.path, r.body]).pop(),
    ['/admin/users/j/reassign-content', { successor_id: 's' }])
  assert.match(read(d), /Moved 1 group to the new owner\./)
})

test('what could not be moved is said beside what was', async () => {
  const d = await transfer(await dialog({ ...NONE, maps: 1, rasters: 1 },
    { ...MOVED, moved_maps: ['m1'], failed: [{ type: 'raster', id: 'r1', error: 'x' }] }))
  assert.match(read(d), /Moved 1 map to the new owner\./)
  assert.match(read(d), /1 could not be moved completely\. Choose Transfer… for Pat Example again to move what is still theirs\./)
})

test('with nothing to move it says so, and a count that cannot be read is not said to be nothing', async () => {
  const none = await settle(await dialog(NONE))
  assert.match(read(none), /They own nothing that can be transferred\./)
  assert.equal(button(none, 'Transfer').props.disabled, true)
  const unread = read(await settle(await dialog(503)))
  assert.doesNotMatch(unread, /They own nothing|Counting/)
})

test('dashboards, stories, reports and picklists are counted, and a report is said to run as its new owner', async () => {
  const said = read(await settle(await dialog({ ...NONE, picklists: 2, dashboards: 1, stories: 2, reports: 1 })))
  assert.match(said, /2 picklists, 1 dashboard, 2 stories and 1 report will be transferred\./)
  assert.match(said, /The report then runs as the new owner, and shows its readers what the new owner can see\. The new owner can open its earlier documents\./)
  assert.match(read(await settle(await dialog({ ...NONE, reports: 3 }))), /Each report then runs as the new owner/)
  assert.doesNotMatch(read(await settle(await dialog({ ...NONE, stories: 1 }))), /runs as/)
})

test('what a transfer leaves to be done is said with the item it is about', async () => {
  const answer = {
    ...MOVED, moved_reports: ['q1', 'q2'], moved_field_projects: ['f1'], moved_picklists: ['p1'],
    blocked_reports: [
      { id: 'q1', title: 'Monthly permits', layers: ['Permits', 'Wells'], deleted_layers: 0 },
      { id: 'q2', title: 'Hydrants', layers: ['Mains'], deleted_layers: 1 }, { id: 'q3', title: 'Old', layers: [], deleted_layers: 2 },
    ],
    projects_to_remake: [{ title: 'Flushing', signs_in_as: 'Pat Example', still_works: false }, { title: 'Valves', signs_in_as: 'C. Diaz', still_works: true }, { title: 'Mains', signs_in_as: null, still_works: false }], renamed_picklists: [{ old: 'Condition', new: 'Condition (2)' }],
  }
  const said = read(await transfer(await dialog({ ...NONE, reports: 2, field_projects: 1, picklists: 1 }, answer)))
  assert.match(said, /Moved 1 field project, 1 picklist and 2 reports to the new owner\./)
  assert.match(said, /“Monthly permits” will not run yet\. A report has only its owner’s own access, and Permits and Wells are not shared with the new owner\. Share them with the new owner, then run the report\./)
  assert.match(said, /Mains is not shared with the new owner\. Share it with/)
  assert.match(said, /“Hydrants” reads a layer that has been deleted\. Edit it before it can run\./)
  assert.match(said, /“Old” reads layers that have been deleted/)
  assert.doesNotMatch(said, /“Old” will not run yet|“Monthly permits” reads/)
  assert.match(said, /“Flushing” connects its crews as Pat Example, which no longer works\. Generate a new one from its map and send crews the new file\./)
  assert.match(said, /The new owner already has a picklist called “Condition”, so this one is now “Condition \(2\)”\./)
  assert.match(said, /“Mains” can no longer connect its crews\. Generate a new one from its map/)
  assert.match(said, /“Valves” connects its crews as C\. Diaz, so it stops working when that account is disabled\. Generate/)
})

test('a file that signs in as somebody is said to be handed over, whoever that is', async () => {
  const one = { ...NONE, field_projects: 1 }
  assert.match(read(await settle(await dialog({ ...one, live_project_files: 1 }))),
    /signs in as whoever generated it while that account is active\. The new owner gets that file, and through it can see what that person can, and edit as them where the project allows it\./)
  // Crews this person signs in may be in a project somebody else owns, which is not being handed over.
  assert.doesNotMatch(read(await settle(await dialog({ ...one, crew_projects: 1 }, MOVED, true))), /signs in as/)
})

/** What the Disable confirmation says about a person whose account runs this much. */
async function disabling(owned: unknown): Promise<string> {
  server((r) => {
    if (r.path === '/admin/users') return { users: [person('j', 'Pat Example', true)] }
    if (r.path.endsWith('/owned-content')) return owned
    return { groups: [] }
  })
  const page = mount(UsersView as () => unknown, {})
  rowAct(await settle(page), 'Disable')
  const part = parts(page(), 'StopsWithAccount')[0]
  return read(await settle(mount(part.type as unknown as (p: unknown) => unknown, part.props)))
}

test('what stops with an account is said before it is disabled', async () => {
  assert.equal(await disabling({ ...NONE, crew_projects: 2, scheduled_reports: 3 }),
    'When the account is disabled, the crews of 2 field projects lose their connection, and 3 scheduled reports pause.')
  assert.equal(await disabling({ ...NONE, scheduled_reports: 1 }), 'When the account is disabled, 1 scheduled report pauses.')
  assert.equal(await disabling({ ...NONE, reports: 4, field_projects: 2 }), '', 'owning them is not enough')
  assert.match(await disabling(503), /could not be read/)
})

// Older: the list of people to transfer to held everybody not disabled, among them a person with no sign-in
// account, who could then never open, share or hand on what they were given.
test('Transfer offers only people who can sign in', async () => {
  server((r) => {
    if (r.path === '/admin/users') return { users: [person('j', 'Pat Example', false), person('s', 'Sam', true), { ...person('n', 'No Account', true), can_sign_in: false }] }
    if (r.path.endsWith('/owned-content')) return { ...NONE, maps: 1 }
    return { groups: [] }
  })
  const draw = mount(UsersView, {})
  rowAct(await settle(draw), 'Transfer…')
  const offered = (parts(await settle(draw), 'ReassignModal')[0].props.candidates as { id: string }[]).map((c) => c.id)
  assert.deepEqual(offered, ['s'])
})
