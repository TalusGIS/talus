import { Search } from 'lucide-react'
import { type ChangeEvent, useCallback, useEffect, useState } from 'react'
import { useAuth } from 'react-oidc-context'

import ConfirmDialog from '@/components/ConfirmDialog'
import {
  ApiError,
  bulkImportUsers,
  createUser,
  deleteUser,
  disableUser,
  enableUser,
  fetchGroups,
  fetchUserOwnedContent,
  fetchUsers,
  reassignUserContent,
  resetUserPassword,
  updateUserGroups,
  updateUserRole,
  type AdminUser,
  type ImportResult,
  type ImportRowStatus,
  type OwnedContent,
  type ReassignResult,
  type SaGroup,
} from '@/lib/api'
import Menu, { MenuItem, MenuRule } from '@/components/Menu'
import ReadFailed from '@/components/ReadFailed'
import { LatestRead } from '@/lib/latestRead'
import { readFault } from '@/lib/readFault'
import { FieldDevicesAction, FieldDevicesDialog, fieldOffboardingNote } from '@paid'
import FilePicker from '@/components/FilePicker'
import Dialog, { DialogActions, DialogError } from '@/components/Dialog'
import { leftToDo, movedKinds, ownedAll, ownedItems, stopsWithAccount } from './ownedText'
import AdminHead from '@/features/admin/AdminHead'
import { userMatches, type RoleFilter } from './usersFilter'

/**
 * Admin → Users (Talus 27). The thin in-portal flow to onboard/offboard PEOPLE without the
 * Keycloak console: list · create · disable/re-enable · reset password · edit role & groups ·
 * offboard-reassign. Roles/groups are the EXISTING set (a single role tier + registered groups) —
 * deliberately NOT an identity/IAM console, deliberately. Keycloak issues the identity +
 * the one-time temporary password, shown ONCE here and never stored. Every endpoint is admin-gated
 * server-side; this screen sits behind RequireAdmin.
 */
const ROLE_OPTIONS: ReadonlyArray<{ value: string; label: string; hint: string }> = [
  { value: 'talus-viewer', label: 'Viewer', hint: 'read shared content' },
  { value: 'talus-data-editor', label: 'Editor', hint: 'edit features on layers they can reach' },
  { value: 'talus-publisher', label: 'Publisher', hint: 'create & own layers and maps' },
  { value: 'talus-admin', label: 'Administrator', hint: 'full administration' },
]

function roleLabel(role: string | null): string {
  if (role === null) return 'unknown'
  return ROLE_OPTIONS.find((r) => r.value === role)?.label ?? role
}

export default function UsersView() {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''
  const myId = auth.user?.profile?.sub ?? ''

  const [users, setUsers] = useState<AdminUser[] | null>(null)
  const [groups, setGroups] = useState<SaGroup[]>([])
  const [error, setError] = useState<string | null>(null)
  // A short-lived confirmation of what a delete actually did (F5) — distinct from `error`.
  const [notice, setNotice] = useState<string | null>(null)
  const [showCreate, setShowCreate] = useState(false)
  const [showImport, setShowImport] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null) // why the last read failed; cleared by the next good one
  const [actingOn, setActingOn] = useState<string | null>(null)
  const [editUser, setEditUser] = useState<AdminUser | null>(null)
  const [reassignUser, setReassignUser] = useState<AdminUser | null>(null)
  const [devicesFor, setDevicesFor] = useState<AdminUser | null>(null) // whose field devices are shown
  const [devicesSeen, setDevicesSeen] = useState<Record<string, number>>({}) // per person: times their devices dialog was closed
  // What the search box and the role filter narrow the list to. The summary above counts everyone.
  const [query, setQuery] = useState('')
  const [role, setRole] = useState<RoleFilter>('')
  // One-time temp-password reveal (from create or reset). Once dismissed it is gone forever.
  const [reveal, setReveal] = useState<{
    title: string
    username: string
    password: string | null
    // Is the reset target the signed-in admin? The generated-TEMPORARY copy below is written for
    // resetting SOMEONE ELSE and reads as nonsense when the target is yourself (F5 re-run finding
    // #3). The path is unchanged — only the words are (decision-first-ten-minutes.md F4).
    self?: boolean
  } | null>(null)

  const [reads] = useState(() => new LatestRead()) // a slower answer to an earlier read must not undo a change made here
  const reload = useCallback(async () => {
    if (!token) return
    const counts = reads.begin()
    try {
      const [us, grps] = await Promise.all([fetchUsers(token), fetchGroups(token)])
      if (!counts()) return
      setUsers(us)
      setGroups(grps)
      setError(null)
      setLoadError(null)
    } catch (err) {
      if (counts()) setLoadError(readFault(err)) // the list already read stays: "No users yet" would be untrue
    }
  }, [reads, token])

  useEffect(() => {
    void reload()
  }, [reload])

  // The pending row action awaiting its ConfirmDialog (§5). Re-enable never confirms.
  const [confirm, setConfirm] = useState<{
    kind: 'disable' | 'delete' | 'reset'
    user: AdminUser
  } | null>(null)

  async function toggleEnabled(u: AdminUser): Promise<void> {
    const verb = u.active ? 'Disable' : 'Re-enable'
    setActingOn(u.id)
    setError(null)
    try {
      if (u.active) await disableUser(u.id, token)
      else await enableUser(u.id, token)
      await reload()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : `${verb} failed`)
    } finally {
      setActingOn(null)
      setConfirm(null)
    }
  }

  async function remove(u: AdminUser): Promise<void> {
    // Deliberately not a one-click action: the button only exists on an already-disabled account
    // (the PAT model — revoke, then Delete), and the dialog spells out what survives. The server
    // is the real gate; the confirm is about informed consent, not enforcement.
    setActingOn(u.id)
    setError(null)
    try {
      const r = await deleteUser(u.id, token)
      // F5: say which of the two things happened. Never imply an erase that did not occur.
      setNotice(
        r.outcome === 'deleted'
          ? `${u.display_name} was deleted. Nothing referenced this account, so no record of it remains.`
          : `${u.display_name} was removed from the directory. Their sign-in account is gone; their name is kept on the edits they made so that history still reads correctly.`,
      )
      await reload()
    } catch (err) {
      // A 409 carries the actionable reason — most often "still owns N maps; transfer first".
      setError(err instanceof ApiError ? err.message : 'Delete failed')
    } finally {
      setActingOn(null)
      setConfirm(null)
    }
  }

  async function reset(u: AdminUser): Promise<void> {
    const isSelf = u.id === myId
    setActingOn(u.id)
    setError(null)
    try {
      const r = await resetUserPassword(u.id, token)
      setReveal({ title: 'Password reset', username: u.username, password: r.temp_password, self: isSelf })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Reset failed')
    } finally {
      setActingOn(null)
      setConfirm(null)
    }
  }

  const shown = (users ?? []).filter((u) => userMatches(u, query, role))

  return (
    <div className="admin">
      <AdminHead
        page="users"
        intro="The people in your organization."
        more={
          <p>
            Create an account, assign a role and groups, reset a password, or disable someone who has left — no
            Keycloak console needed. To remove a departed person for good: disable them, transfer anything they
            own, then delete.
          </p>
        }
        actions={
          <>
            <button type="button" className="btn" onClick={() => setShowImport(true)}>
              Bulk import
            </button>
            <button type="button" className="btn btn--primary" onClick={() => setShowCreate(true)}>
              New user
            </button>
          </>
        }
      />

      {error !== null && <p className="sa__error">{error}</p>}
      {notice !== null && (
        <p className="sa-warn" role="status">
          {notice}{' '}
          <button type="button" className="btn btn--sm btn--ghost" onClick={() => setNotice(null)}>
            Dismiss
          </button>
        </p>
      )}

      {loadError !== null && (
        <ReadFailed what="The users" why={loadError} stale={users !== null} onRetry={() => { setLoadError(null); void reload() }} />
      )}

      {users !== null && users.length > 0 && <MembersSummary users={users} />}

      {users === null ? (
        loadError === null && <p className="sa__muted">Loading…</p>
      ) : users.length === 0 ? (
        <p className="sa__muted">No users yet.</p>
      ) : (
        <>
          <div className="users__find">
            <div className="mp-search">
              <span className="mp-search__icon">
                <Search size={15} aria-hidden="true" />
              </span>
              <input
                className="field"
                type="search"
                placeholder="Search by name, username or email…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Search users"
              />
            </div>
            <select aria-label="Role" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">All roles</option>
              {ROLE_OPTIONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
              {/* Offered while somebody's role is not known, and for as long as it is the choice made:
                  a filter whose choice has left its list would read "All roles" over a narrowed list. */}
              {(role === 'unknown' || users.some((u) => u.role === null)) && <option value="unknown">Role unknown</option>}
            </select>
            {shown.length !== users.length && (
              <span className="users__count" role="status">
                {shown.length} of {users.length}
              </span>
            )}
          </div>

          {shown.length === 0 ? (
            <p className="users__none">
              No one matches.{' '}
              <button type="button" className="btn btn--sm" onClick={() => { setQuery(''); setRole('') }}>
                Show everyone
              </button>
            </p>
          ) : (
            <table className="data-table users">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Role</th>
                  <th>Groups</th>
                  <th>Status</th>
                  <th aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {shown.map((u) => (
                  <tr key={u.id} className={u.active ? undefined : 'is-disabled'}>
                    <td>
                      <div className="users__name">
                        {u.display_name}
                        {u.id === myId && <span className="users__you"> (you)</span>}
                      </div>
                      <div className="users__id">
                        <code className="sa-code">{u.username}</code> · {u.email}
                      </div>
                    </td>
                    <td>{roleLabel(u.role)}</td>
                    <td>
                      {u.groups_known === false ? (
                        <span className="users__you">unknown</span>
                      ) : u.groups.length === 0 ? (
                        <span className="users__you">—</span>
                      ) : (
                        <span className="sa-chips">
                          {u.groups.map((g) => (
                            <span key={g.group_id} className="sa-chip">
                              {g.display_name}
                            </span>
                          ))}
                        </span>
                      )}
                    </td>
                    <td>
                      {u.active ? (
                        <span className="sa-badge sa-badge--on">active</span>
                      ) : (
                        <span className="sa-badge sa-badge--off">disabled</span>
                      )}
                      {/* This row is a record, not an account: it exists so imported edits have an
                          author. Saying so answers "why is this person here and why can't I reset
                          their password?" before it becomes a support question. */}
                      {!u.can_sign_in && (
                        <div className="users__id" title="No sign-in account — this record exists so imported edits have an author">
                          cannot sign in
                        </div>
                      )}
                    </td>
                    <td className="data-table__acts">
                      {/* Edit is the common act and stays in the row; the rest are one press away. The
                          menu offers a person exactly the acts their row has: someone with no sign-in
                          account has no password to reset and no devices. */}
                      <div className="users__acts">
                        <button
                          type="button"
                          className="btn btn--sm"
                          disabled={actingOn === u.id}
                          onClick={() => setEditUser(u)}
                        >
                          Edit
                        </button>
                        <Menu label={`More actions for ${u.display_name}`} disabled={actingOn === u.id}>
                          <MenuItem onSelect={() => setReassignUser(u)}>Transfer…</MenuItem>
                          {u.can_sign_in && (
                            <MenuItem onSelect={() => setConfirm({ kind: 'reset', user: u })}>Reset password</MenuItem>
                          )}
                          {/* The phones holding this person's field packs: the Talus+ build's own act,
                              and nothing at all in a build without it. Its dialog is drawn below. */}
                          {u.can_sign_in && (
                            <FieldDevicesAction userId={u.id} seen={devicesSeen[u.id] ?? 0} onOpen={() => setDevicesFor(u)} />
                          )}
                          <MenuRule />
                          <MenuItem
                            danger={u.active}
                            onSelect={() => (u.active ? setConfirm({ kind: 'disable', user: u }) : void toggleEnabled(u))}
                          >
                            {u.active ? 'Disable' : 'Re-enable'}
                          </MenuItem>
                          {/* Delete appears only once the account is disabled, as with an access token
                              (revoke, then delete). The server still refuses if they own anything, and
                              says what. */}
                          {!u.active && (
                            <MenuItem danger onSelect={() => setConfirm({ kind: 'delete', user: u })}>
                              Delete
                            </MenuItem>
                          )}
                        </Menu>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}

      {confirm !== null &&
        (() => {
          const u = confirm.user
          const busy = actingOn === u.id
          const close = () => setConfirm(null)
          switch (confirm.kind) {
            case 'disable':
              return (
                <ConfirmDialog
                  title={`Disable ${u.display_name}?`}
                  confirmLabel="Disable"
                  busy={busy}
                  onConfirm={() => void toggleEnabled(u)}
                  onCancel={close}
                  consequence="They will be signed out and can't sign in again until re-enabled."
                >
                  <p>Their content and attribution are preserved.</p>
                  <StopsWithAccount userId={u.id} accessToken={token} />
                  {fieldOffboardingNote() && <p>{fieldOffboardingNote()}</p>}
                </ConfirmDialog>
              )
            case 'delete':
              return (
                <ConfirmDialog
                  title={`Delete ${u.display_name}?`}
                  confirmLabel="Delete"
                  tone="danger"
                  busy={busy}
                  onConfirm={() => void remove(u)}
                  onCancel={close}
                  consequence="This cannot be undone."
                >
                  <p>
                    Their sign-in account is deleted permanently and they leave this list for
                    good. Anything they previously edited keeps their name in its history.
                  </p>
                </ConfirmDialog>
              )
            case 'reset':
              return u.id === myId ? (
                <ConfirmDialog
                  title="Reset your own password?"
                  confirmLabel="Reset password"
                  busy={busy}
                  onConfirm={() => void reset(u)}
                  onCancel={close}
                  consequence="Your current password stops working immediately and you must set a new one at your next sign-in."
                >
                  <p>
                    If you just want to choose a new password, cancel this and use Profile →
                    Password instead.
                  </p>
                </ConfirmDialog>
              ) : (
                <ConfirmDialog
                  title={`Reset ${u.display_name}'s password?`}
                  confirmLabel="Reset password"
                  busy={busy}
                  onConfirm={() => void reset(u)}
                  onCancel={close}
                  consequence="Their current password stops working and they must set a new one at next sign-in."
                />
              )
          }
        })()}

      {/* Drawn here with the other acts' dialogs, not by the act in the row's menu: the menu's list is
          hidden once an act is chosen, and a dialog inside it would be hidden too while holding the
          keyboard. Closing it has that person's act count their devices again. */}
      {devicesFor !== null && (
        <FieldDevicesDialog
          userId={devicesFor.id}
          userLabel={devicesFor.display_name}
          onClose={() => {
            setDevicesSeen((seen) => ({ ...seen, [devicesFor.id]: (seen[devicesFor.id] ?? 0) + 1 }))
            setDevicesFor(null)
          }}
        />
      )}

      {showCreate && (
        <CreateUserModal
          groups={groups}
          accessToken={token}
          onClose={() => setShowCreate(false)}
          onCreated={(username, password) => {
            setShowCreate(false)
            setReveal({ title: 'User created', username, password })
            void reload()
          }}
        />
      )}

      {editUser !== null && (
        <EditUserModal
          user={editUser}
          groups={groups}
          accessToken={token}
          onClose={() => setEditUser(null)}
          onSaved={() => {
            setEditUser(null)
            void reload()
          }}
        />
      )}

      {reassignUser !== null && (
        <ReassignModal
          user={reassignUser}
          // Somebody who can sign in: a record with no sign-in account (kept so that imported edits
          // have an author) could never open, share or hand on what it was given.
          candidates={(users ?? []).filter((u) => u.active && u.can_sign_in && u.id !== reassignUser.id)}
          accessToken={token}
          onClose={() => setReassignUser(null)}
          onDone={() => {
            setReassignUser(null)
            void reload()
          }}
        />
      )}

      {showImport && (
        <BulkImportModal
          accessToken={token}
          onClose={() => setShowImport(false)}
          onImported={() => void reload()}
        />
      )}

      {reveal !== null && <TempPasswordReveal reveal={reveal} onDone={() => setReveal(null)} />}
    </div>
  )
}

// --- members summary card -------------------------------------------------------

/**
 * Members summary atop Admin → Users (Talus 28). Counts only — Talus has no per-seat licensing,
 * so unlike the AGO/HubSpot card there are no assigned/available bars. Derived entirely from the
 * already-loaded list, so the numbers can never disagree with the table below.
 */
function MembersSummary({ users }: { users: AdminUser[] }) {
  const total = users.length
  const pending = users.filter((u) => u.last_seen_at === null).length
  const disabled = users.filter((u) => !u.active).length

  const counts = new Map<string, number>()
  for (const u of users) {
    const key = u.role ?? 'unassigned'
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  // The four tiers always show (even at 0); "Unassigned" only when some human holds no role.
  const roleRows = [
    ...ROLE_OPTIONS.map((r) => ({ label: r.label, count: counts.get(r.value) ?? 0 })),
    { label: 'Unassigned', count: counts.get('unassigned') ?? 0 },
  ].filter((r) => r.label !== 'Unassigned' || r.count > 0)

  return (
    <section className="members-summary" aria-label="Members summary">
      <div className="members-summary__stats">
        <div className="members-summary__stat">
          <span className="members-summary__num members-summary__num--accent">{total}</span>
          <span className="members-summary__label">Total members</span>
        </div>
        <div className="members-summary__stat">
          <span className="members-summary__num members-summary__num--muted">{pending}</span>
          <span className="members-summary__label">Pending (never signed in)</span>
        </div>
        <div className="members-summary__stat">
          <span className="members-summary__num members-summary__num--muted">{disabled}</span>
          <span className="members-summary__label">Disabled</span>
        </div>
      </div>
      <div className="members-summary__divider" />
      <p className="members-summary__subhead">Members per user type</p>
      <div className="members-summary__roles">
        {roleRows.map((r) => (
          <div key={r.label} className="members-summary__role">
            <span className="members-summary__role-count">{r.count}</span>
            <span className="members-summary__role-name">{r.label}</span>
          </div>
        ))}
      </div>
    </section>
  )
}

// --- create modal ---------------------------------------------------------------

function CreateUserModal({
  groups,
  accessToken,
  onClose,
  onCreated,
}: {
  groups: SaGroup[]
  accessToken: string
  onClose: () => void
  onCreated: (username: string, password: string | null) => void
}) {
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [role, setRole] = useState('talus-viewer')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [federated, setFederated] = useState(false)
  const [touched, setTouched] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const missing = username.trim() === '' || email.trim() === '' || displayName.trim() === ''

  function toggle(id: string): void {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  async function submit(): Promise<void> {
    if (missing) {
      setTouched(true)
      return
    }
    setBusy(true)
    setError(null)
    try {
      const created = await createUser(
        {
          username: username.trim(),
          email: email.trim(),
          display_name: displayName.trim(),
          role,
          groups: [...selected],
          federated,
        },
        accessToken,
      )
      onCreated(created.username, created.temp_password)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Create failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      title="New user"
      onClose={onClose}
      busy={busy}
      dirty={username.trim() !== '' || email.trim() !== '' || displayName.trim() !== ''}
    >
      <section className="modal__section">
        <label className="sign-form__field">
          <span>Full name *</span>
          <input
            type="text"
            value={displayName}
            placeholder="e.g. Dana Lee"
            onChange={(e) => setDisplayName(e.target.value)}
            onBlur={() => setTouched(true)}
            autoFocus
          />
        </label>
        <label className="sign-form__field">
          <span>Username *</span>
          <input
            type="text"
            value={username}
            placeholder="e.g. dana.lee"
            onChange={(e) => setUsername(e.target.value)}
            onBlur={() => setTouched(true)}
          />
        </label>
        <label className="sign-form__field">
          <span>Email *</span>
          <input
            type="email"
            value={email}
            placeholder="e.g. dana.lee@example.org"
            onChange={(e) => setEmail(e.target.value)}
            onBlur={() => setTouched(true)}
          />
        </label>
        {touched && missing && <p className="modal__field-error">Name, username, and email are required</p>}
      </section>

      <section className="modal__section">
        <h3 className="modal__section-title">Role</h3>
        {ROLE_OPTIONS.map((r) => (
          <label key={r.value} className="sa-check">
            <input
              type="radio"
              name="new-user-role"
              checked={role === r.value}
              onChange={() => setRole(r.value)}
            />
            <span>
              {r.label} — {r.hint}
            </span>
          </label>
        ))}
      </section>

      <section className="modal__section">
        <h3 className="modal__section-title">Groups</h3>
        <p className="modal__muted">The user can reach content shared to these groups.</p>
        {groups.length === 0 ? (
          <p className="modal__muted">No groups exist yet — create one via the publisher tools first.</p>
        ) : (
          <div className="sa-checklist">
            {groups.map((g) => (
              <label key={g.group_id} className="sa-check">
                <input
                  type="checkbox"
                  checked={selected.has(g.group_id)}
                  onChange={() => toggle(g.group_id)}
                />
                <span>{g.display_name}</span>
              </label>
            ))}
          </div>
        )}
      </section>

      <section className="modal__section">
        <h3 className="modal__section-title">Sign-in method</h3>
        <label className="sa-check">
          <input
            type="checkbox"
            checked={federated}
            onChange={(e) => setFederated(e.target.checked)}
          />
          <span>
            SSO user — signs in through your organization&rsquo;s identity provider. No local password
            is created; configure the provider in Keycloak (see the SSO runbook). Match the email above
            to what the provider asserts.
          </span>
        </label>
      </section>

      <DialogError>{error}</DialogError>

      <DialogActions>
        <button type="button" className="btn btn--primary" onClick={() => void submit()} disabled={busy || missing}>
          {busy ? 'Creating…' : 'Create'}
        </button>
      </DialogActions>
    </Dialog>
  )
}

// --- edit modal (role + groups) -------------------------------------------------

function EditUserModal({
  user,
  groups,
  accessToken,
  onClose,
  onSaved,
}: {
  user: AdminUser
  groups: SaGroup[]
  accessToken: string
  onClose: () => void
  onSaved: () => void
}) {
  // Null while the role is not known and none has been chosen here: no choice is shown as theirs, and none is
  // sent. The server puts the role it is sent in place of whatever the person has.
  const [role, setRole] = useState<string | null>(user.role)
  // The role the person has now: the one they were opened with, or the one a Save here has stored since. Save
  // writes the role and then the groups; if the groups are refused, the role is stored all the same. Null while
  // it is not known: before the first answer, or after a write whose answer was lost, when either may be so.
  const [storedRole, setStoredRole] = useState(user.role)
  const [selected, setSelected] = useState<Set<string>>(
    new Set(user.groups.map((g) => g.group_id)),
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // After even half a save the page's list is behind: closing then reads it again.
  const close = storedRole === user.role ? onClose : onSaved

  function toggle(id: string): void {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const roleChanged = role !== null && role !== storedRole
  // Saving groups replaces them all, so where the person's own could not be read they are not changed here.
  const groupsKnown = user.groups_known !== false
  const before = new Set(user.groups.map((g) => g.group_id))
  const groupsChanged = before.size !== selected.size || [...selected].some((g) => !before.has(g))

  async function save(): Promise<void> {
    setBusy(true)
    setError(null)
    try {
      // Role first (it carries the last-admin demote guard) — if it 409s, groups are left untouched.
      if (roleChanged && role !== null) {
        setStoredRole(null)
        await updateUserRole(user.id, role, accessToken)
        setStoredRole(role)
      }
      if (groupsChanged) await updateUserGroups(user.id, [...selected], accessToken)
      onSaved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Save failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog title={<>Edit {user.display_name}</>} onClose={close} busy={busy} dirty={roleChanged || groupsChanged}>
      <section className="modal__section">
        <h3 className="modal__section-title">Role</h3>
        {user.role === null && user.can_sign_in && (
          <p className="modal__muted">No role is known for this person. It stays as it is unless you choose one here.</p>
        )}
        {!user.can_sign_in && <p className="modal__muted">This record has no sign-in account, so it has no role.</p>}
        {user.can_sign_in && ROLE_OPTIONS.map((r) => (
          <label key={r.value} className="sa-check">
            <input
              type="radio"
              name="edit-user-role"
              checked={role === r.value}
              onChange={() => setRole(r.value)}
            />
            <span>
              {r.label} — {r.hint}
            </span>
          </label>
        ))}
      </section>

      <section className="modal__section">
        <h3 className="modal__section-title">Groups</h3>
        {!groupsKnown ? (
          <p className="modal__muted">
            This person’s groups could not be read, so they cannot be changed now. Reload the page to read them again.
          </p>
        ) : groups.length === 0 ? (
          <p className="modal__muted">No groups exist yet.</p>
        ) : (
          <div className="sa-checklist">
            {groups.map((g) => (
              <label key={g.group_id} className="sa-check">
                <input
                  type="checkbox"
                  checked={selected.has(g.group_id)}
                  onChange={() => toggle(g.group_id)}
                />
                <span>{g.display_name}</span>
              </label>
            ))}
          </div>
        )}
      </section>

      <DialogError>{error}</DialogError>

      <DialogActions>
        <button
          type="button"
          className="btn btn--primary"
          onClick={() => void save()}
          disabled={busy || (!roleChanged && !groupsChanged)}
        >
          {busy ? 'Saving…' : 'Save'}
        </button>
      </DialogActions>
    </Dialog>
  )
}

// --- what stops with an account ---------------------------------------------------

/** Said before an account is disabled, since that is when it happens and nobody is told otherwise. */
function StopsWithAccount({ userId, accessToken }: { userId: string; accessToken: string }) {
  // null until the server has answered: "nothing stops" draws nothing, so "not read yet" must say so.
  const [said, setSaid] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    fetchUserOwnedContent(userId, accessToken)
      .then((c) => active && setSaid(stopsWithAccount(c)))
      .catch(() => active && setSaid('Whether field projects or scheduled reports stop with it could not be read.'))
    return () => {
      active = false
    }
  }, [userId, accessToken])

  if (said === null) return <p className="modal__muted">Checking what stops with this account…</p>
  return said === '' ? null : <p>{said}</p>
}

// --- reassign modal -------------------------------------------------------------

function ReassignModal({
  user,
  candidates,
  accessToken,
  onClose,
  onDone,
}: {
  user: AdminUser
  candidates: AdminUser[]
  accessToken: string
  onClose: () => void
  onDone: () => void
}) {
  const [counts, setCounts] = useState<OwnedContent | null>(null)
  const [successor, setSuccessor] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ReassignResult | null>(null)

  useEffect(() => {
    let live = true
    fetchUserOwnedContent(user.id, accessToken)
      .then((c) => {
        if (live) setCounts(c)
      })
      .catch((err: unknown) => {
        if (live) setError(err instanceof ApiError ? err.message : 'Could not load owned content')
      })
    return () => {
      live = false
    }
  }, [user.id, accessToken])

  const items = counts ? ownedItems(counts) : ''
  const nothing = counts === null || ownedAll(counts) === ''

  async function submit(): Promise<void> {
    if (successor === '') return
    setBusy(true)
    setError(null)
    try {
      const r = await reassignUserContent(user.id, successor, accessToken)
      setResult(r)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Transfer failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      title="Transfer content"
      onClose={onClose}
      busy={busy}
      dirty={result === null && successor !== ''}
      cancelLabel={result !== null ? null : 'Cancel'}
    >
      {result !== null ? (
        <section className="modal__section">
          <p>
            {ownedAll(movedKinds(result)) === ''
              ? 'Nothing was moved.'
              : `Moved ${ownedAll(movedKinds(result))} to the new owner.`}
          </p>
          {leftToDo(result).map((said) => (
            <p key={said}>{said}</p>
          ))}
          {result.failed.length > 0 && (
            <p className="sign-form__error">
              {result.failed.length} could not be moved completely. Choose Transfer… for {user.display_name} again to
              move what is still theirs.
            </p>
          )}
          <DialogActions>
            <button type="button" className="btn btn--primary" onClick={onDone}>
              Done
            </button>
          </DialogActions>
        </section>
      ) : (
        <>
          <section className="modal__section">
            <p className="modal__muted">
              Move <strong>all</strong> items and groups owned by <strong>{user.display_name}</strong> to one
              successor. Shares and creator attribution are preserved.
            </p>
            {counts === null ? (
              error === null && <p className="sa__muted">Counting what they own…</p>
            ) : nothing ? (
              <p>They own nothing that can be transferred.</p>
            ) : (
              <>
                {items !== '' && <p>{items} will be transferred.</p>}
                {counts.reports > 0 && (
                  <p>
                    {counts.reports === 1 ? 'The report' : 'Each report'} then runs as the new owner, and shows its
                    readers what the new owner can see. The new owner can open its earlier documents.
                  </p>
                )}
                {counts.live_project_files > 0 && (
                  <p>
                    A generated field project signs in as whoever generated it while that account is active. The new
                    owner gets that file, and through it can see what that person can, and edit as them where the
                    project allows it.
                  </p>
                )}
                {counts.groups > 0 && (
                  <p>
                    {counts.groups} {counts.groups === 1 ? 'group' : 'groups'} will be transferred. The new owner
                    becomes a member of {counts.groups === 1 ? 'it' : 'each one'}, with a member’s access to everything
                    shared with {counts.groups === 1 ? 'it' : 'them'}.
                  </p>
                )}
              </>
            )}
          </section>

          <section className="modal__section">
            <h3 className="modal__section-title">New owner</h3>
            {candidates.length === 0 ? (
              <p className="modal__muted">No other active users to receive the content.</p>
            ) : (
              <label className="sign-form__field">
                <span>Successor</span>
                <select value={successor} onChange={(e) => setSuccessor(e.target.value)}>
                  <option value="">Select a user…</option>
                  {candidates.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.display_name} ({c.username})
                    </option>
                  ))}
                </select>
              </label>
            )}
          </section>

          {error !== null && <p className="sign-form__error">{error}</p>}

          <DialogActions>
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => void submit()}
              disabled={busy || successor === '' || nothing}
            >
              {busy ? 'Transferring…' : 'Transfer'}
            </button>
          </DialogActions>
        </>
      )}
    </Dialog>
  )
}

// --- temp-password reveal (shown once) ------------------------------------------

function TempPasswordReveal({
  reveal,
  onDone,
}: {
  reveal: { title: string; username: string; password: string | null; self?: boolean }
  onDone: () => void
}) {
  const [copied, setCopied] = useState(false)
  const password = reveal.password
  return (
    // Shown once: no close button and no Escape, so it cannot be dismissed before the password is copied.
    <Dialog title={reveal.title} onClose={onDone} closable={false} cancelLabel={null}>
      {password === null ? (
        // Federated/SSO user (Talus 48): there is no local password to reveal.
        <>
          <p className="sa-warn">
            This is an SSO user — they sign in through your organization&rsquo;s identity provider.
            There is no temporary password to share.
          </p>
          <section className="modal__section">
            <h3 className="modal__section-title">Username</h3>
            <div className="sa-copyrow">
              <code className="sa-code">{reveal.username}</code>
            </div>
          </section>
        </>
      ) : (
        <>
          <p className="sa-warn">
            {reveal.self === true
              ? 'Copy this temporary password now — it is shown once and cannot be retrieved. It is YOURS: your old password no longer works, and you will be asked to set a new one at your next sign-in. (To choose a password directly next time, use Profile → Password.)'
              : 'Copy the temporary password now — it is shown once and cannot be retrieved. The user must change it at first sign-in. If lost, reset it.'}
          </p>
          <section className="modal__section">
            <h3 className="modal__section-title">Username</h3>
            <div className="sa-copyrow">
              <code className="sa-code">{reveal.username}</code>
            </div>
            <h3 className="modal__section-title" style={{ marginTop: '0.75rem' }}>
              Temporary password
            </h3>
            <div className="sa-copyrow">
              <code className="sa-code sa-code--secret">{password}</code>
              <button
                type="button"
                className="btn btn--sm"
                onClick={() => {
                  void navigator.clipboard?.writeText(password)
                  setCopied(true)
                  window.setTimeout(() => setCopied(false), 1500)
                }}
              >
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </section>
        </>
      )}
      <DialogActions>
        <button type="button" className="btn btn--primary" onClick={onDone}>
          Done
        </button>
      </DialogActions>
    </Dialog>
  )
}

// --- bulk CSV import (decision-bulk-user-import.md) ------------------------------

const IMPORT_TEMPLATE =
  'full_name,username,email,role,groups\n' +
  'Dana Lee,dana.lee,dana.lee@example.org,Editor,Public Works;Parks\n' +
  'Sam Rivers,sam.rivers,sam.rivers@example.org,Viewer,\n'

const STATUS_LABEL: Record<ImportRowStatus, string> = {
  ok: 'will create',
  created: 'created',
  skip_exists: 'skip — exists',
  error: 'error',
  failed: 'failed',
}

/** Map a row verdict onto the EXISTING badge tokens (no new colors): green for ok/created, blue
 *  for an idempotent skip, red for error/failed. */
function statusBadgeClass(s: ImportRowStatus): string {
  if (s === 'ok' || s === 'created') return 'sa-badge sa-badge--on'
  if (s === 'skip_exists') return 'sa-badge sa-badge--ro'
  return 'sa-badge sa-badge--off'
}

/** Trigger a client-side CSV download (the import template, or the one-time credentials file). */
function downloadCsv(filename: string, content: string): void {
  const blob = new Blob([content], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

function Stat({ num, label }: { num: number; label: string }) {
  return (
    <div className="import-stat">
      <span className="import-stat__num">{num}</span>
      <span className="import-stat__label">{label}</span>
    </div>
  )
}

/**
 * Admin → Users bulk import. A validate-first flow (decision-bulk-user-import.md): upload/paste a
 * CSV → Validate (dry run, no writes) → review the per-row preview → Create the valid rows → download
 * the one-time credentials CSV. The server is the authority both passes; this is the cosmetic driver.
 */
export function BulkImportModal({
  accessToken,
  onClose,
  onImported,
}: {
  accessToken: string
  onClose: () => void
  onImported: () => void
}) {
  const [csvText, setCsvText] = useState('')
  const [fileName, setFileName] = useState<string | null>(null)
  const [report, setReport] = useState<ImportResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // input (no report) → preview (validated, not committed) → results (committed).
  const phase = report === null ? 'input' : report.committed ? 'results' : 'preview'

  async function onPickFile(e: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = e.target.files?.[0]
    if (!file) return
    setFileName(file.name)
    setReport(null)
    setError(null)
    setCsvText(await file.text())
  }

  async function run(commit: boolean): Promise<void> {
    if (csvText.trim() === '') {
      setError('Choose a CSV file first.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const r = await bulkImportUsers(csvText, commit, accessToken)
      setReport(r)
      if (commit && r.summary.created > 0) onImported()
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : `${commit ? 'Import' : 'Validation'} failed`,
      )
    } finally {
      setBusy(false)
    }
  }

  function downloadCredentials(rep: ImportResult): void {
    const lines = ['username,temporary_password']
    for (const c of rep.credentials) lines.push(`${c.username},${c.temp_password}`)
    downloadCsv('talus-new-user-credentials.csv', lines.join('\n') + '\n')
  }

  return (
    <Dialog
      title="Bulk import users"
      size="md"
      onClose={onClose}
      busy={busy}
      dirty={phase !== 'results' && csvText.trim() !== ''}
      cancelLabel={phase === 'results' ? null : 'Cancel'}
      // Each new person's one-time password is shown here once. While they are on screen there is no
      // close button and no Escape, as in the dialogs that show one new secret: Done is the way out.
      closable={!(phase === 'results' && (report?.credentials.length ?? 0) > 0)}
    >
      {phase === 'input' && (
        <section className="modal__section">
          <p className="modal__muted">
            Upload a CSV with columns{' '}
            <code className="sa-code">full_name, username, email, role, groups</code>. Role is
            Viewer / Editor / Publisher / Administrator (blank = Viewer); groups are existing group
            names separated by “;”. Nothing is created until you confirm.
          </p>
          <label className="sign-form__field">
            <span>CSV file</span>
            <FilePicker accept=".csv,text/csv" onChange={(e) => void onPickFile(e)} />
          </label>
          <p className="modal__muted">
            {fileName ? `Loaded ${fileName}. ` : ''}
            <button
              type="button"
              className="linklike"
              onClick={() => downloadCsv('talus-user-import-template.csv', IMPORT_TEMPLATE)}
            >
              Download template
            </button>
          </p>
        </section>
      )}

      {report && (
        <section className="modal__section">
          <div className="import-stats">
            {report.committed ? (
              <Stat num={report.summary.created} label="Created" />
            ) : (
              <Stat num={report.summary.to_create} label="To create" />
            )}
            <Stat num={report.summary.to_skip} label="Already exist" />
            <Stat
              num={report.committed ? report.summary.failed : report.summary.errors}
              label={report.committed ? 'Failed' : 'Errors'}
            />
          </div>

          {report.committed && report.credentials.length > 0 && (
            <p className="sa-warn">
              Download the credentials now — each temporary password is shown once and cannot be
              retrieved. Every user must change it at first sign-in.
            </p>
          )}

          <div className="import-rows">
            <table className="data-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>User</th>
                  <th>Role</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {report.rows.map((row) => (
                  <tr key={row.line}>
                    <td>{row.line}</td>
                    <td>
                      {row.display_name ?? '—'}
                      <div className="sa__muted">
                        {row.username ?? '—'}
                        {row.email ? ` · ${row.email}` : ''}
                      </div>
                    </td>
                    <td>
                      {row.role ?? '—'}
                      {row.groups.length > 0 && (
                        <div className="sa__muted">{row.groups.join(', ')}</div>
                      )}
                    </td>
                    <td>
                      <span className={statusBadgeClass(row.status)}>
                        {STATUS_LABEL[row.status]}
                      </span>
                      {row.message && <div className="sa__muted">{row.message}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {error !== null && <p className="sign-form__error">{error}</p>}

      <DialogActions>
        {phase === 'input' && (
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => void run(false)}
            disabled={busy || csvText.trim() === ''}
          >
            {busy ? 'Validating…' : 'Validate'}
          </button>
        )}

        {phase === 'preview' && report && (
          <>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setReport(null)
                setError(null)
              }}
              disabled={busy}
            >
              Back
            </button>
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => void run(true)}
              disabled={busy || report.summary.to_create === 0}
            >
              {busy
                ? 'Creating…'
                : `Create ${report.summary.to_create} user${report.summary.to_create === 1 ? '' : 's'}`}
            </button>
          </>
        )}

        {phase === 'results' && report && (
          <>
            {report.credentials.length > 0 && (
              <button
                type="button"
                className="btn"
                onClick={() => downloadCredentials(report)}
              >
                Download credentials CSV
              </button>
            )}
            <button type="button" className="btn btn--primary" onClick={onClose}>
              Done
            </button>
          </>
        )}
      </DialogActions>
    </Dialog>
  )
}
