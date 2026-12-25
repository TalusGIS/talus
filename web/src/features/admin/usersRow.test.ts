/// <reference types="node" />
// Admin ▸ Users: the search and the role filter, and that a person's row offers in its menu exactly the acts it
// offered as buttons.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { act, findAll, mount, parts, server, settle, textOf, type Drawn } from '../../testing/screen.ts'

const { userMatches } = await import('./usersFilter.ts')
const { default: UsersView } = await import('./UsersView.tsx')

const person = (id: string, over: Record<string, unknown> = {}) => ({
  id, username: id, email: `${id}@example.org`, display_name: `Person ${id}`, created_at: '2026-01-01T00:00:00Z', disabled_at: null,
  active: true, last_seen_at: null, role: 'talus-viewer', groups: [], can_sign_in: true, ...over,
})
const PEOPLE = [
  person('ana', { role: 'talus-admin', display_name: 'Ana Admin' }),
  person('bo', { role: 'talus-data-editor', display_name: 'Bo Editor', email: 'bo@roads.example.org' }),
  person('imported', { role: null, can_sign_in: false, display_name: 'Imported Author' }),
  person('gone', { active: false, disabled_at: '2026-06-01T00:00:00Z', display_name: 'Gone Away' }),
]
const serve = (): void =>
  server((r) => (r.path === '/admin/users' ? { users: PEOPLE } : r.path === '/groups' ? { groups: [] } : 404))
const rows = (d: Drawn): Drawn[] => findAll(d, (n) => n.type === 'tr').slice(1)
const names = (d: Drawn): string[] => rows(d).map((r) => textOf(findAll(r, (n) => n.props.className === 'users__name')[0]).replace(' (you)', ''))
/** What a row offers: the buttons in the row itself, then the acts in its menu, in order. */
const offers = (row: Drawn) => {
  const menu = parts(row, 'Menu')[0]
  const inRow = findAll(row, (n) => n.type === 'button').map(textOf)
  const inMenu = findAll(menu.props.children, (n) => typeof n.type !== 'string').map((n) => {
    const name = (n.type as { name: string }).name
    return name === 'MenuItem' ? textOf(n) : name === 'MenuRule' ? '—' : name
  })
  return { inRow, inMenu, menu }
}

test('the search looks in the name, the username and the email, whatever the case; the role filter narrows it', () => {
  const [ana, bo, imported] = PEOPLE
  assert.equal(userMatches(ana, '', ''), true)
  assert.equal(userMatches(ana, '  ADMIN ', ''), true, 'the name')
  assert.equal(userMatches(bo, 'roads', ''), true, 'the email')
  assert.equal(userMatches(bo, 'bo', ''), true, 'the username')
  assert.equal(userMatches(ana, 'roads', ''), false)
  assert.equal(userMatches(ana, '', 'talus-admin'), true)
  assert.equal(userMatches(bo, '', 'talus-admin'), false)
  assert.equal(userMatches(imported, '', 'unknown'), true, 'the people whose role is not known')
  assert.equal(userMatches(ana, '', 'unknown'), false)
  assert.equal(userMatches(ana, 'ana', 'talus-viewer'), false, 'both must hold')
})

test('typing in the search narrows the list and says how many are shown; no match offers the way back', async () => {
  serve()
  const draw = mount(UsersView, {})
  const d = await settle(draw)
  assert.deepEqual(names(d), ['Ana Admin', 'Bo Editor', 'Imported Author', 'Gone Away'])
  const search = findAll(d, (n) => n.type === 'input' && n.props.type === 'search')[0]
  assert.equal(search.props['aria-label'], 'Search users')
  act(search, 'onChange', { target: { value: 'editor' } })
  assert.deepEqual(names(draw()), ['Bo Editor'])
  assert.match(textOf(findAll(draw(), (n) => n.props.className === 'users__count')[0]), /^1 of 4$/)
  act(findAll(draw(), (n) => n.type === 'input' && n.props.type === 'search')[0], 'onChange', { target: { value: 'nobody at all' } })
  assert.equal(rows(draw()).length, 0)
  const back = findAll(draw(), (n) => n.type === 'button' && textOf(n) === 'Show everyone')[0]
  act(back, 'onClick')
  assert.equal(names(draw()).length, 4)
})

test('the role filter lists the roles, and "Role unknown" only when somebody’s is', async () => {
  serve()
  const d = await settle(mount(UsersView, {}))
  const options = findAll(findAll(d, (n) => n.type === 'select')[0], (n) => n.type === 'option').map(textOf)
  assert.deepEqual(options, ['All roles', 'Viewer', 'Editor', 'Publisher', 'Administrator', 'Role unknown'])
})

// "Role unknown" is offered only while somebody's role is not known. Chosen, it must stay in the list when
// the people are read again with every role known: a filter whose choice is gone reads "All roles" over a
// list that says "No one matches".
test('"Role unknown", once chosen, stays in the filter when the list is read again with every role known', async () => {
  serve()
  const draw = mount(UsersView, {})
  const filter = (d: Drawn) => findAll(d, (n) => n.type === 'select')[0]
  act(filter(await settle(draw)), 'onChange', { target: { value: 'unknown' } })
  assert.deepEqual(names(draw()), ['Imported Author'])
  server((r) => (r.path === '/admin/users' ? { users: PEOPLE.map((u) => ({ ...u, role: u.role ?? 'talus-viewer' })) } : r.path === '/groups' ? { groups: [] } : 404))
  act(findAll(rows(draw())[0], (n) => n.type === 'button' && textOf(n) === 'Edit')[0], 'onClick')
  act(parts(draw(), 'EditUserModal')[0], 'onSaved')
  const d = await settle(draw)
  assert.equal(rows(d).length, 0, 'nobody’s role is unknown now')
  const offered = findAll(filter(d), (n) => n.type === 'option').map((o) => o.props.value)
  assert.equal(filter(d).props.value, 'unknown')
  assert.ok(offered.includes('unknown'), 'the filter still shows the choice it is on')
  assert.ok(findAll(d, (n) => n.type === 'button' && textOf(n) === 'Show everyone')[0], 'with the way back beside it')
})

test('a row keeps Edit in view and puts the rest in its menu: exactly the acts the row had', async () => {
  serve()
  const d = await settle(mount(UsersView, {}))
  const [ana, , imported, gone] = rows(d).map(offers)
  assert.deepEqual(ana.inRow, ['Edit'])
  assert.equal(ana.menu.props.label, 'More actions for Ana Admin')
  assert.deepEqual(ana.inMenu, ['Transfer…', 'Reset password', 'FieldDevicesAction', '—', 'Disable'])
  assert.deepEqual(imported.inMenu, ['Transfer…', '—', 'Disable'], 'no sign-in account: no password to reset, no devices')
  assert.deepEqual(gone.inMenu, ['Transfer…', 'Reset password', 'FieldDevicesAction', '—', 'Re-enable', 'Delete'], 'Delete only once disabled')
})

// A dialog written inside the menu's list is hidden with the list the moment its act is chosen, and still holds
// the keyboard. So the act only asks, and the page draws the dialog where it draws the other acts' dialogs.
test('Devices only asks: the page draws its dialog, outside every menu, for the person whose row it was', async () => {
  serve()
  const draw = mount(UsersView, {})
  const d = await settle(draw)
  const inAMenu = (tree: Drawn): Drawn[] => parts(tree, 'Menu').flatMap((m) => parts(m.props.children, 'FieldDevicesDialog'))
  assert.equal(parts(d, 'FieldDevicesDialog').length, 0, 'nothing until it is asked for')
  const act1 = parts(rows(d)[1], 'FieldDevicesAction')[0]
  assert.equal(act1.props.userId, 'bo')
  ;(act1.props.onOpen as () => void)()
  const [dialog, ...more] = parts(draw(), 'FieldDevicesDialog')
  assert.equal(more.length, 0)
  assert.deepEqual([dialog.props.userId, dialog.props.userLabel], ['bo', 'Bo Editor'])
  assert.equal(inAMenu(draw()).length, 0, 'not among the acts of a menu')
  assert.equal(findAll(draw(), (n) => n.type === 'table').flatMap((t) => parts(t, 'FieldDevicesDialog')).length, 0, 'nor in a row, which may be dimmed')
  const seenBefore = act1.props.seen
  act(dialog, 'onClose')
  assert.equal(parts(draw(), 'FieldDevicesDialog').length, 0)
  const again = parts(rows(draw())[1], 'FieldDevicesAction')[0]
  assert.notEqual(again.props.seen, seenBefore, 'the act counts the devices again once the dialog has closed')
  assert.equal(parts(rows(draw())[0], 'FieldDevicesAction')[0].props.seen, parts(rows(d)[0], 'FieldDevicesAction')[0].props.seen, 'and nobody else’s')
})

test('Disable and Delete still ask first, and Re-enable does not', async () => {
  serve()
  const draw = mount(UsersView, {})
  const d = await settle(draw)
  const item = (row: Drawn, said: string): Drawn => findAll(row, (n) => (n.type as { name?: string }).name === 'MenuItem' && textOf(n) === said)[0]
  const asking = (): string[] => parts(draw(), 'ConfirmDialog').map((c) => String(c.props.title))
  ;(item(rows(d)[0], 'Disable').props.onSelect as () => void)()
  assert.deepEqual(asking(), ['Disable Ana Admin?'])
  act(parts(draw(), 'ConfirmDialog')[0], 'onCancel')
  ;(item(rows(draw())[3], 'Delete').props.onSelect as () => void)()
  assert.deepEqual(asking(), ['Delete Gone Away?'])
  act(parts(draw(), 'ConfirmDialog')[0], 'onCancel')
  assert.equal(item(rows(draw())[3], 'Re-enable').props.danger, false)
  assert.equal(item(rows(draw())[0], 'Disable').props.danger, true)
})

// Disable says first what will stop with the account. That is read from the server, and until it has answered
// the question must say so: nothing drawn is also what "nothing stops" looks like.
test('the Disable question says it is still checking what stops, then what stops, or nothing when nothing does', async () => {
  const { held } = await import('../../testing/screen.ts')
  const owned = held()
  server((r) => (r.path === '/admin/users' ? { users: PEOPLE } : r.path === '/groups' ? { groups: [] } : r.path.endsWith('/owned-content') ? owned.answer : 404))
  const draw = mount(UsersView, {})
  const d = await settle(draw)
  ;(findAll(rows(d)[0], (n) => (n.type as { name?: string }).name === 'MenuItem' && textOf(n) === 'Disable')[0].props.onSelect as () => void)()
  const stops = parts(draw(), 'StopsWithAccount')[0]
  const say = mount(stops.type as never, stops.props as never) as () => Drawn | null
  assert.match(textOf(say()), /^Checking what stops with this account…$/)
  owned.give({ maps: [], layers: [], rasters: [], fieldProjects: [], picklists: [], dashboards: [], stories: [], reports: [], groups: [], crewSignIns: 0, crewFiles: 0, scheduledReports: 0 })
  await new Promise((r) => setTimeout(r, 5))
  assert.doesNotMatch(textOf(say()), /Checking/, 'read: the checking line is gone')
})

// Closing asks about a role chosen here or a group ticked here, and not about a person nobody touched: one whose
// role is not known has none shown as theirs.
test('Edit asks before closing only when the role or the groups were changed here', async () => {
  const { edit } = await editing({ role: null })
  const entered = (): unknown => parts(edit(), 'Dialog')[0].props.dirty
  assert.equal(entered(), false, 'a person with no known role, nothing touched')
  act(findAll(edit(), (n) => n.type === 'input' && n.props.type === 'radio')[2], 'onChange') // Publisher
  assert.equal(entered(), true)
})

// Bulk import shows each new person's one-time password once, to be downloaded. Until Done is pressed, a slip
// of Escape or the close button must not take them away: this dialog then has neither, as the two that show a
// single new secret have neither.
test('once Bulk import has made accounts, only Done closes it; before that it closes as any dialog', async () => {
  const answerOf = (commit: boolean) => ({
    committed: commit, summary: { total: 1, to_create: 1, created: commit ? 1 : 0, skipped: 0, errors: 0 }, rows: [],
    credentials: commit ? [{ username: 'cy', temp_password: 'shown-once' }] : [],
  })
  server((r) => (r.path === '/admin/users/import' ? answerOf(r.body.commit === true) : 404))
  const { BulkImportModal } = await import('./UsersView.tsx')
  const draw = mount(BulkImportModal as never, { accessToken: 't', onClose: () => {}, onImported: () => {} } as never) as () => Drawn
  const dialog = (): Drawn => parts(draw(), 'Dialog')[0]
  const press = async (starts: string): Promise<void> => {
    act(findAll(draw(), (n) => n.type === 'button' && textOf(n).trim().startsWith(starts))[0], 'onClick')
    await settle(draw)
  }
  assert.notEqual(dialog().props.closable, false, 'before anything is made it closes as any dialog')
  act(parts(draw(), 'FilePicker')[0], 'onChange', { target: { files: [new File(['full_name,username,email,role,groups\nCy,cy,cy@example.org,,'], 'people.csv')] } })
  await settle(draw)
  await press('Validate')
  assert.notEqual(dialog().props.closable, false, 'a preview makes nothing')
  await press('Create 1 user')
  assert.equal(dialog().props.closable, false, 'no close button and no Escape while the one-time passwords are on screen')
  assert.ok(findAll(draw(), (n) => n.type === 'button' && textOf(n).trim() === 'Done')[0], 'Done is the way out')
})

// The server puts the role and the groups it is sent in place of whatever the person has. So what the page could
// not read is never sent: a publisher whose role was not answered for became a viewer when only a group was
// ticked, and a person whose groups were not read was taken out of all but the one ticked.
async function editing(who: Record<string, unknown>, refused = new Set<string>()) {
  const { asked } = await import('../../testing/screen.ts')
  server((r) =>
    r.method === 'PUT' && refused.has(r.path.split('/').pop()!) ? 503
    : r.path === '/admin/users' ? { users: [person('ana', { role: 'talus-admin' }), person('cy', who)] }
      : r.path === '/groups' ? { groups: [{ group_id: 'parks', display_name: 'Parks' }, { group_id: 'water', display_name: 'Water' }] }
        : {})
  const draw = mount(UsersView, {})
  const d = await settle(draw)
  act(findAll(rows(d)[1], (n) => n.type === 'button' && textOf(n) === 'Edit')[0], 'onClick')
  const modal = parts(draw(), 'EditUserModal')[0]
  const left: string[] = []
  // The page itself is not drawn any more, so what it does once Edit has saved is left out.
  const edit = mount(modal.type as never, { ...modal.props, onSaved: () => void left.push('saved'), onClose: () => void left.push('closed') } as never) as () => Drawn
  asked.length = 0
  const inputs = (type: string): Drawn[] => findAll(edit(), (n) => n.type === 'input' && n.props.type === type)
  const save = (): Drawn => findAll(edit(), (n) => n.type === 'button' && textOf(n) === 'Save')[0]
  return { row: rows(d)[1], left, edit, radios: () => inputs('radio'), boxes: () => inputs('checkbox'), save, puts: () => asked.filter((r) => r.method === 'PUT').map((r) => [r.path.split('/').pop(), r.body]) }
}

test('Edit, a role that is not known: none is shown as theirs, and saving a group sends the groups alone', async () => {
  const e = await editing({ role: null })
  assert.deepEqual(e.radios().map((r) => r.props.checked), [false, false, false, false])
  assert.match(textOf(e.edit()), /No role is known for this person\. It stays as it is unless you choose one here/)
  assert.equal(e.save().props.disabled, true, 'nothing was changed')
  act(e.boxes()[0], 'onChange')
  act(e.save(), 'onClick')
  await settle(e.edit)
  assert.deepEqual(e.puts(), [['groups', { groups: ['parks'] }]])
})

test('Edit, a role that is not known: one chosen here is sent', async () => {
  const e = await editing({ role: null })
  act(e.radios()[0], 'onChange')
  act(e.save(), 'onClick')
  await settle(e.edit)
  assert.equal(e.puts().length, 1)
  assert.equal(e.puts()[0][0], 'role')
})

test('Edit, groups that could not be read: the row says so, and they cannot be changed; the role still can', async () => {
  const e = await editing({ groups: [], groups_known: false })
  assert.match(textOf(e.row), /unknown/, 'not the mark of somebody in no groups')
  assert.equal(e.boxes().length, 0)
  assert.match(textOf(e.edit()), /groups could not be read, so they cannot be changed now/)
  act(e.radios()[2], 'onChange')
  act(e.save(), 'onClick')
  await settle(e.edit)
  assert.deepEqual(e.puts().map(([what]) => what), ['role'])
})

test('Edit, a record with no sign-in account: no role is offered, and its groups can be saved', async () => {
  const e = await editing({ role: null, can_sign_in: false })
  assert.equal(e.radios().length, 0)
  act(e.boxes()[1], 'onChange')
  act(e.save(), 'onClick')
  await settle(e.edit)
  assert.deepEqual(e.puts(), [['groups', { groups: ['water'] }]])
})

// Save writes the role and then the groups. Refused halfway, the role is stored; the dialog must go on from that,
// or choosing the old role again changes nothing and the person is left with the one just given.
test('Edit, the role stored and the groups refused: the old role can be put back, and closing reads the list again', async () => {
  const refused = new Set(['groups'])
  const e = await editing({ role: 'talus-viewer' }, refused)
  const at = (value: string): number => e.radios().findIndex((_, i) => ['talus-viewer', 'talus-data-editor', 'talus-publisher', 'talus-admin'][i] === value)
  act(e.radios()[at('talus-admin')], 'onChange')
  act(e.boxes()[0], 'onChange')
  act(e.save(), 'onClick')
  await settle(e.edit)
  assert.deepEqual(e.left, [], 'the refusal keeps the dialog open')
  act(e.radios()[at('talus-viewer')], 'onChange')
  refused.clear()
  act(e.save(), 'onClick')
  await settle(e.edit)
  assert.deepEqual(e.puts(), [
    ['role', { role: 'talus-admin' }], ['groups', { groups: ['parks'] }],
    ['role', { role: 'talus-viewer' }], ['groups', { groups: ['parks'] }],
  ])

  const half = await editing({ role: 'talus-viewer' }, new Set(['groups']))
  act(half.radios()[at('talus-admin')], 'onChange')
  act(half.boxes()[0], 'onChange')
  act(half.save(), 'onClick')
  await settle(half.edit)
  ;(parts(half.edit(), 'Dialog')[0].props.onClose as () => void)()
  assert.deepEqual(half.left, ['saved'], 'closed after half a save: the page reads its list again')
  const none = await editing({ role: 'talus-viewer' })
  ;(parts(none.edit(), 'Dialog')[0].props.onClose as () => void)()
  assert.deepEqual(none.left, ['closed'])
})

test('Edit, the answer to the role lost: it may be stored, so the old role chosen again is sent', async () => {
  const refused = new Set(['role'])
  const e = await editing({ role: 'talus-viewer' }, refused)
  act(e.radios()[3], 'onChange') // Administrator
  act(e.save(), 'onClick')
  await settle(e.edit)
  act(e.radios()[0], 'onChange') // Viewer, as they were
  refused.clear()
  act(e.save(), 'onClick')
  await settle(e.edit)
  assert.deepEqual(e.puts(), [['role', { role: 'talus-admin' }], ['role', { role: 'talus-viewer' }]])
})
