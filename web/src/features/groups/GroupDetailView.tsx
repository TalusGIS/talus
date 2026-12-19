import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { useAuth } from 'react-oidc-context'
import { ArrowLeft } from 'lucide-react'

import {
  ApiError,
  addGroupItems,
  addGroupMembers,
  deleteGroup,
  fetchGroupDetail,
  fetchMyLayers,
  fetchMyRasters,
  fetchMyWebMaps,
  fetchTransferTargets,
  removeGroupItem,
  removeGroupMember,
  transferGroup,
  updateGroup,
} from '@/lib/api'
import type { GroupContentItem, GroupDetail, ShareableItemType } from '@/lib/api'
import ReadFailed from '@/components/ReadFailed'
import { LatestRead } from '@/lib/latestRead'
import { readFault } from '@/lib/readFault'

import { groupEdit, type GroupForm } from './groupEdit'

type Tab = 'overview' | 'members' | 'content'

/**
 * A single group's page (Groups management UI, decision-groups-ui.md). Overview / Members / Content
 * tabs, AGO-shaped but the on-thesis subset. Manage affordances (edit, delete, add/remove members,
 * transfer, add/remove content) render only for the owner or an admin — `myRole` is server-given and
 * every action is re-enforced server-side. The Content tab shows each layer's edit legibility for the
 * viewing member (the three-key model), so "editors + viewers in one group" is visible, not hidden.
 */
export default function GroupDetailView() {
  const { groupId = '' } = useParams()
  // This route stays mounted when the address goes from one group to another. Keyed, each group starts
  // clean: one group, or the answer to a slow read of it, is never shown as another.
  return <GroupPage key={groupId} groupId={groupId} />
}

function GroupPage({ groupId }: { groupId: string }) {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''
  const navigate = useNavigate()

  const [group, setGroup] = useState<GroupDetail | null>(null)
  const [loadError, setLoadError] = useState<{ why: string; gone: boolean } | null>(null) // cleared by the next good read
  const [tab, setTab] = useState<Tab>('overview')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [reads] = useState(() => new LatestRead())

  const here = useRef(true) // is this page still the one on the screen?
  useEffect(() => {
    here.current = true
    return () => {
      here.current = false
    }
  }, [])

  function refresh(): void {
    const counts = reads.begin()
    fetchGroupDetail(groupId, token)
      .then((g) => {
        if (!counts()) return
        setGroup(g)
        setLoadError(null)
      })
      .catch((e) => {
        if (!counts()) return
        const gone = e instanceof ApiError && e.status === 404
        // What was read of it goes too, or the next failure of another kind would show it again.
        if (gone) setGroup(null)
        setLoadError({ why: readFault(e), gone })
      })
  }
  function retry(): void {
    setLoadError(null)
    refresh()
  }
  useEffect(() => {
    refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, groupId])

  /** Run a mutation, surface errors, refresh on success. Never throws: it answers whether the change was
   *  made, and a caller that closes a form or leaves the page must ask, or a refusal looks like success. */
  async function run(fn: () => Promise<unknown>): Promise<boolean> {
    setBusy(true)
    setError(null)
    try {
      await fn()
      refresh()
      return true
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Action failed')
      return false
    } finally {
      setBusy(false)
    }
  }

  // A group that is gone, or no longer open to this person, takes the page: there is nothing left to
  // edit. Any other failure keeps a group already read on the screen, with whatever is being typed.
  if (loadError !== null && (loadError.gone || group === null))
    return (
      <div className="page">
        <p>
          <Link className="backlink" to="/groups">
            <ArrowLeft size={13} aria-hidden="true" />
            Groups
          </Link>
        </p>
        {loadError.gone ? (
          <p className="sign-form__error">This group doesn’t exist, or you don’t have access to it.</p>
        ) : (
          <ReadFailed what="This group" why={loadError.why} onRetry={retry} />
        )}
      </div>
    )
  if (group === null) return <div className="page"><p className="modal__muted">Loading…</p></div>

  const canManage = group.myRole === 'owner' || group.myRole === 'admin'

  return (
    <div className="page">
      <p>
          <Link className="backlink" to="/groups">
            <ArrowLeft size={13} aria-hidden="true" />
            Groups
          </Link>
        </p>
      <div className="page__head">
        <h1>
          {group.displayName}
          {group.system && <span className="modal__muted"> · system group</span>}
        </h1>
      </div>
      <p className="modal__muted">
        {group.owner ? <>Owned by {group.owner.displayName}</> : 'Administrator-managed'}
        {' · '}{group.members.length} member{group.members.length === 1 ? '' : 's'}
        {group.myRole && <> · you are {group.myRole === 'admin' ? 'an administrator' : group.myRole === 'owner' ? 'the owner' : 'a member'}</>}
        {group.deleteProtected && <> · 🔒 protected</>}
      </p>

      <div className="modal__tabs" role="tablist">
        {(['overview', 'members', 'content'] as Tab[]).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            className={`modal__tab${tab === t ? ' modal__tab--active' : ''}`}
            onClick={() => setTab(t)}
          >
            {t === 'overview' ? 'Overview' : t === 'members' ? `Members (${group.members.length})` : 'Content'}
          </button>
        ))}
      </div>

      {loadError !== null && <ReadFailed what="This group" why={loadError.why} stale onRetry={retry} />}
      {error !== null && <p className="sign-form__error">{error}</p>}

      {tab === 'overview' && (
        <OverviewTab group={group} canManage={canManage} busy={busy} token={token} run={run} onDeleted={() => { if (here.current) navigate('/groups') }} />
      )}
      {tab === 'members' && (
        <MembersTab group={group} canManage={canManage} busy={busy} token={token} run={run} />
      )}
      {tab === 'content' && (
        <ContentTab group={group} canManage={canManage} busy={busy} token={token} run={run} />
      )}
    </div>
  )
}

// --- Overview -------------------------------------------------------------------

function OverviewTab({
  group, canManage, busy, token, run, onDeleted,
}: {
  group: GroupDetail; canManage: boolean; busy: boolean; token: string
  run: (fn: () => Promise<unknown>) => Promise<boolean>; onDeleted: () => void
}) {
  const [opened, setOpened] = useState<GroupForm | null>(null) // what the form was opened with; null = closed
  const editing = opened !== null
  const [name, setName] = useState('')
  const [summary, setSummary] = useState('')
  const [protect, setProtect] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)

  function edit(): void {
    const form = { name: group.displayName, summary: group.summary ?? '', protect: group.deleteProtected }
    setName(form.name)
    setSummary(form.summary)
    setProtect(form.protect)
    setOpened(form)
  }
  async function save(): Promise<void> {
    const patch = opened && groupEdit(opened, { name, summary, protect })
    if (patch === null || (await run(() => updateGroup(group.groupId, patch, token)))) setOpened(null)
  }

  return (
    <section className="modal__section">
      <h3 className="modal__section-title">Summary</h3>
      {!editing ? (
        <p className={group.summary ? '' : 'modal__muted'}>{group.summary || 'No summary.'}</p>
      ) : (
        <>
          <label className="sign-form__field">
            <span>Name *</span>
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="sign-form__field">
            <span>Summary</span>
            <input type="text" value={summary} onChange={(e) => setSummary(e.target.value)} />
          </label>
          <label className="share-dialog__row">
            <input type="checkbox" checked={protect} onChange={(e) => setProtect(e.target.checked)} />
            <span className="share-dialog__text">
              <span className="share-dialog__name">Protect from deletion</span>
              <span className="share-dialog__hint">
                While on, this group can’t be deleted by anyone — including administrators — until you turn protection off.
              </span>
            </span>
          </label>
          <div className="sign-form__actions">
            <button type="button" className="btn btn--sm" disabled={busy || name.trim() === ''}
              onClick={() => void save()}>
              {busy ? 'Saving…' : 'Save'}
            </button>
            <button type="button" className="btn btn--ghost btn--sm" onClick={() => setOpened(null)}>Cancel</button>
          </div>
        </>
      )}

      {canManage && !editing && (
        <div className="sign-form__actions" style={{ marginTop: '1rem' }}>
          {!group.system && (
            <button type="button" className="btn btn--sm" onClick={edit}>
              Edit details
            </button>
          )}
          {!group.system && !confirmDelete && (
            group.deleteProtected ? (
              <span className="modal__muted">🔒 Protected from deletion — uncheck it in Edit details to delete.</span>
            ) : (
              <button type="button" className="btn btn--danger btn--sm" onClick={() => setConfirmDelete(true)}>Delete group</button>
            )
          )}
          {confirmDelete && (
            <>
              <span className="modal__muted">Delete this group? Members lose access to its shared content.</span>
              <button type="button" className="btn btn--danger btn--sm" disabled={busy}
                onClick={() => void run(() => deleteGroup(group.groupId, token)).then((deleted) => { if (deleted) onDeleted() })}>
                {busy ? 'Deleting…' : 'Confirm delete'}
              </button>
              <button type="button" className="btn btn--ghost btn--sm" onClick={() => setConfirmDelete(false)}>Cancel</button>
            </>
          )}
        </div>
      )}
      {group.system && <p className="modal__muted">System groups are managed by Talus and can’t be renamed or deleted here.</p>}
    </section>
  )
}

// --- Members --------------------------------------------------------------------

function MembersTab({
  group, canManage, busy, token, run,
}: {
  group: GroupDetail; canManage: boolean; busy: boolean; token: string
  run: (fn: () => Promise<unknown>) => Promise<boolean>
}) {
  const [adding, setAdding] = useState(false)
  const [candidates, setCandidates] = useState<{ id: string; display_name: string }[] | null>(null)
  const [unread, setUnread] = useState<string | null>(null) // why the people could not be read
  const memberIds = useMemo(() => new Set(group.members.map((m) => m.userId)), [group.members])

  function openAdd(): void {
    setAdding(true)
    setUnread(null)
    if (candidates === null)
      fetchTransferTargets(token).then(setCandidates).catch((e) => setUnread(readFault(e)))
  }
  const addable = (candidates ?? []).filter((c) => !memberIds.has(c.id))

  return (
    <section className="modal__section">
      <h3 className="modal__section-title">Members</h3>
      <ul className="cf-fieldlist">
        {group.members.map((m) => (
          <li key={m.userId} className="cf-field" style={{ opacity: m.disabled ? 0.55 : 1 }}>
            <div className="cf-field__info">
              <strong>{m.displayName}</strong>
              {m.isOwner && <span className="modal__muted"> · owner</span>}
              {m.disabled && <span className="modal__muted"> · disabled</span>}
              {m.username && <div className="modal__muted"><code>{m.username}</code></div>}
            </div>
            {canManage && !m.isOwner && (
              <div className="cf-field__actions">
                <button type="button" className="btn btn--xs" disabled={busy}
                  onClick={() => void run(() => transferGroup(group.groupId, m.userId, token))}>
                  Make owner
                </button>
                <button type="button" className="btn btn--danger btn--xs" disabled={busy}
                  onClick={() => void run(() => removeGroupMember(group.groupId, m.userId, token))}>
                  Remove
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>

      {canManage && (
        adding ? (
          <div style={{ marginTop: '0.75rem' }}>
            <h4 className="modal__section-title">Add a member</h4>
            {candidates === null ? (
              unread !== null ? (
                <ReadFailed what="The list of people" why={unread} onRetry={openAdd} />
              ) : (
                <p className="modal__muted">Loading users…</p>
              )
            ) : addable.length === 0 ? (
              <p className="modal__muted">Everyone is already a member.</p>
            ) : (
              <ul className="cf-fieldlist">
                {addable.map((c) => (
                  <li key={c.id} className="cf-field">
                    <div className="cf-field__info"><strong>{c.display_name}</strong></div>
                    <div className="cf-field__actions">
                      <button type="button" className="btn btn--xs" disabled={busy}
                        onClick={() => void run(() => addGroupMembers(group.groupId, [c.id], token))}>
                        + Add
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <div className="sign-form__actions">
              <button type="button" className="btn btn--ghost btn--sm" onClick={() => setAdding(false)}>Done</button>
              <button type="button" className="btn btn--danger btn--sm" onClick={() => setAdding(false)}>Cancel</button>
            </div>
          </div>
        ) : (
          <div className="sign-form__actions" style={{ marginTop: '0.75rem' }}>
            <button type="button" className="btn btn--success btn--sm" onClick={openAdd}>+ Add members</button>
          </div>
        )
      )}
    </section>
  )
}

// --- Content --------------------------------------------------------------------

interface PickItem { itemType: ShareableItemType; id: string; title: string }

function ContentTab({
  group, canManage, busy, token, run,
}: {
  group: GroupDetail; canManage: boolean; busy: boolean; token: string
  run: (fn: () => Promise<unknown>) => Promise<boolean>
}) {
  const isContributor = group.myRole !== null // member, owner, or admin
  const [adding, setAdding] = useState(false)
  const [myItems, setMyItems] = useState<PickItem[] | null>(null)
  const [unread, setUnread] = useState<string | null>(null) // why a part of them could not be read

  const sharedIds = useMemo(() => {
    const s = new Set<string>()
    group.content.layers.forEach((i) => s.add(`layer:${i.id}`))
    group.content.maps.forEach((i) => s.add(`web_map:${i.id}`))
    group.content.rasters.forEach((i) => s.add(`raster:${i.id}`))
    return s
  }, [group.content])

  function openAdd(): void {
    setAdding(true)
    if (myItems !== null && unread === null) return
    setUnread(null)
    setMyItems(null)
    void Promise.allSettled([
      fetchMyLayers(token).then((r) => r.layers.filter((l) => l.owner).map((l): PickItem => ({ itemType: 'layer', id: l.id, title: l.displayName ?? l.id }))),
      fetchMyWebMaps(token).then((r) => r.owned.map((m): PickItem => ({ itemType: 'web_map', id: m.id, title: m.title }))),
      fetchMyRasters(token).then((r) => r.owned.map((rs): PickItem => ({ itemType: 'raster', id: rs.id, title: rs.title }))),
    ]).then((lists) => {
      const failed = lists.find((l) => l.status === 'rejected')
      setUnread(failed ? readFault(failed.reason) : null)
      setMyItems(lists.flatMap((l) => (l.status === 'fulfilled' ? l.value : [])))
    })
  }
  const addable = (myItems ?? []).filter((i) => !sharedIds.has(`${i.itemType}:${i.id}`))

  return (
    <section className="modal__section">
      <h3 className="modal__section-title">Shared with this group</h3>

      <ContentList label="Layers" items={group.content.layers} kind="layer" canManage={canManage} busy={busy} token={token} groupId={group.groupId} run={run} showEdit />
      <ContentList label="Maps" items={group.content.maps} kind="web_map" canManage={canManage} busy={busy} token={token} groupId={group.groupId} run={run} />
      <ContentList label="Rasters" items={group.content.rasters} kind="raster" canManage={canManage} busy={busy} token={token} groupId={group.groupId} run={run} />

      {isContributor && (
        adding ? (
          <div style={{ marginTop: '0.75rem' }}>
            <h4 className="modal__section-title">Add an item you own</h4>
            {unread !== null && <ReadFailed what="Some of your items" why={unread} onRetry={openAdd} />}
            {myItems === null ? (
              <p className="modal__muted">Loading your items…</p>
            ) : addable.length === 0 ? (
              unread === null && <p className="modal__muted">You have no other items to add.</p>
            ) : (
              <ul className="cf-fieldlist">
                {addable.map((i) => (
                  <li key={`${i.itemType}:${i.id}`} className="cf-field">
                    <div className="cf-field__info">
                      <strong>{i.title}</strong>
                      <span className="modal__muted"> · {i.itemType === 'web_map' ? 'map' : i.itemType}</span>
                    </div>
                    <div className="cf-field__actions">
                      <button type="button" className="btn btn--xs" disabled={busy}
                        onClick={() => void run(() => addGroupItems(group.groupId, [{ itemType: i.itemType, id: i.id }], token))}>
                        + Add
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <div className="sign-form__actions">
              <button type="button" className="btn btn--ghost btn--sm" onClick={() => setAdding(false)}>Done</button>
              <button type="button" className="btn btn--danger btn--sm" onClick={() => setAdding(false)}>Cancel</button>
            </div>
          </div>
        ) : (
          <div className="sign-form__actions" style={{ marginTop: '0.75rem' }}>
            <button type="button" className="btn btn--success btn--sm" onClick={openAdd}>+ Add items</button>
          </div>
        )
      )}
    </section>
  )
}

function ContentList({
  label, items, kind, canManage, busy, token, groupId, run, showEdit = false,
}: {
  label: string; items: GroupContentItem[]; kind: ShareableItemType; canManage: boolean
  busy: boolean; token: string; groupId: string; run: (fn: () => Promise<unknown>) => Promise<boolean>
  showEdit?: boolean
}) {
  if (items.length === 0) return null
  return (
    <>
      <h4 className="modal__section-title" style={{ marginTop: '0.75rem' }}>{label}</h4>
      <ul className="cf-fieldlist">
        {items.map((i) => (
          <li key={i.id} className="cf-field">
            <div className="cf-field__info">
              <strong>{i.title}</strong>
              {showEdit && (
                i.editable
                  ? <span className="modal__muted"> · editable{i.canEdit ? ' · you can edit' : ' · view-only for you'}</span>
                  : <span className="modal__muted"> · read-only</span>
              )}
            </div>
            {canManage && (
              <div className="cf-field__actions">
                <button type="button" className="btn btn--danger btn--xs" disabled={busy}
                  onClick={() => void run(() => removeGroupItem(groupId, kind, i.id, token))}>
                  Remove
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </>
  )
}
