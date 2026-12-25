import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Plus } from 'lucide-react'
import { useAuth } from 'react-oidc-context'

import { Highlight } from '@/lib/highlight'

import {
  ApiError,
  USAGE_DISCLAIMER,
  addDomainValue,
  createCustomDomain,
  deleteCustomDomain,
  deleteDomainValue,
  fetchOrgSettings,
  getCustomDomain,
  getDomainUsage,
  listCustomDomains,
  updateDomainValue,
} from '@/lib/api'
import type { CustomDomain, DomainBinding, DomainValue } from '@/lib/api'
import { useIsAdmin, useIsPublisher } from '@/lib/auth/roles'
import { LatestRead } from '@/lib/latestRead'
import { readFault } from '@/lib/readFault'
import Caret from '@/components/Caret'
import ReadFailed from '@/components/ReadFailed'
import useConfirm from '@/components/useConfirm'
import Dialog, { DialogActions } from '@/components/Dialog'
import PageHeader from '@/components/PageHeader'
import EmptyState from '@/components/EmptyState'
import TransferOwnershipSection from '@/features/catalog/TransferOwnershipSection'
import { afterTransfer } from '@/features/catalog/handedOver'

/**
 * The org-wide **Domains** management page (data-owner-independence arc, slice 2b). Reusable coded-value
 * picklists ("domains") are define-once / bind-everywhere; this is where a data owner manages them at
 * scale. Anyone may browse (org-wide reuse); only a publisher or an admin may create one (the button is
 * hidden otherwise — UI gating only, the API enforces); only a domain's owner or an admin may edit it
 * (`canEdit`, server-authoritative — the API re-enforces). Each domain shows its value count + how many
 * fields bind it ("where used" — the server lists only bindings on layers the caller can view, so a
 * non-admin's list carries the standard where-used disclaimer); values support add / relabel /
 * retire-restore / reorder / delete, with
 * the server's guards surfaced (a value in use, or a bound domain, can't be hard-deleted — retire/unbind).
 *
 * Refreshed (06-main-pages.md): the shared page-header + a NEW search that matches on domain NAME or
 * any VALUE (label/code) and auto-expands every match. Value lists load lazily per card, so value
 * search uses a LAZY-EAGER strategy: while there is something in the box, every domain's values are
 * batch-fetched once for each read of the list — a normal visit stays a single list request.
 */
function SearchGlyph() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <circle cx="11" cy="11" r="8" />
      <path d="m21 21-4.3-4.3" />
    </svg>
  )
}

export default function DomainsView() {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''
  const canCreate = useIsPublisher()
  const isAdmin = useIsAdmin()

  const [domains, setDomains] = useState<CustomDomain[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null) // why the last read failed; cleared by the next good one
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [showNew, setShowNew] = useState(false)
  const [newName, setNewName] = useState('')
  const [newDesc, setNewDesc] = useState('')
  const [query, setQuery] = useState('')

  // Lazy-eager value cache for value-search: read while a search is on, once for each list read.
  const [valuesById, setValuesById] = useState<Record<string, DomainValue[]>>({})
  const [valuesLoading, setValuesLoading] = useState(false)
  const [valuesError, setValuesError] = useState<string | null>(null) // why the values of some could not be read

  const [reads] = useState(() => new LatestRead())
  function refresh(): void {
    const counts = reads.begin()
    listCustomDomains(token)
      .then((d) => {
        if (!counts()) return
        setDomains(d)
        setLoadError(null)
      })
      .catch((e) => {
        if (counts()) setLoadError(readFault(e))
      })
  }
  useEffect(() => {
    refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])

  // Whether an owner may hand a domain on is the organization's choice. Asked only by somebody it is about;
  // not knowing leaves the button out, and the server decides either way.
  const [ownersMayTransfer, setOwnersMayTransfer] = useState(false)
  const ownsOne = !isAdmin && (domains?.some((d) => d.canEdit) ?? false)
  useEffect(() => {
    if (!ownsOne) return
    let active = true
    fetchOrgSettings(token)
      .then((org) => active && setOwnersMayTransfer(org.nonadminCanTransferOwnership))
      .catch(() => {})
    return () => {
      active = false
    }
  }, [ownsOne, token])

  const [valueReads] = useState(() => new LatestRead())
  async function loadAllValues(list: CustomDomain[]): Promise<void> {
    const counts = valueReads.begin()
    setValuesLoading(true)
    const answers = await Promise.allSettled(list.map((d) => getCustomDomain(d.id, token)))
    if (!counts()) return
    // Values already read stay when they cannot be read again: without them a domain that matches only
    // by a value would leave the list, with whatever is being typed on its card.
    setValuesById((prev) =>
      Object.fromEntries(
        list.flatMap((d, i) => {
          const a = answers[i]
          const values = a.status === 'fulfilled' ? a.value.values : prev[d.id]
          return values === undefined ? [] : [[d.id, values]]
        }),
      ),
    )
    const failed = answers.find((a) => a.status === 'rejected')
    setValuesError(failed ? readFault(failed.reason) : null)
    setValuesLoading(false)
  }

  // The first search keystroke reads every domain's values, and so does each new list while a search is
  // on. In an effect, because the list may still be on its way when the first letter is typed.
  const searching = query.trim() !== ''
  const valuesReadFor = useRef<CustomDomain[] | null>(null)
  useEffect(() => {
    if (!searching || domains === null || valuesReadFor.current === domains) return
    valuesReadFor.current = domains
    void loadAllValues(domains)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searching, domains])

  async function createDomain(): Promise<void> {
    if (newName.trim() === '') return
    setBusy(true)
    setError(null)
    try {
      await createCustomDomain({ name: newName.trim(), description: newDesc.trim() || null }, token)
      setNewName('')
      setNewDesc('')
      setShowNew(false)
      refresh()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Create failed')
    } finally {
      setBusy(false)
    }
  }

  const q = query.trim().toLowerCase()
  const matched =
    domains === null
      ? null
      : !q
        ? domains
        : domains.filter(
            (d) =>
              d.name.toLowerCase().includes(q) ||
              (valuesById[d.id]?.some(
                (v) => v.label.toLowerCase().includes(q) || v.code.toLowerCase().includes(q),
              ) ??
                false),
          )

  return (
    <div className="mp-page">
      <PageHeader
        eyebrow="Data model"
        title="Domains"
        intro={
          <>
            Reusable picklists. Define a domain once and bind it to fields on any layer — editing it updates
            everywhere it’s used. You can edit the domains you own; anyone can reuse them.
            {!canCreate && ' A publisher or an administrator can add a new one.'}
          </>
        }
        actions={
          canCreate && (
            <button type="button" className={`btn ${showNew ? 'btn--ghost' : 'btn--primary'}`} onClick={() => setShowNew((s) => !s)} disabled={busy}>
              {showNew ? 'Cancel' : <><Plus size={16} aria-hidden="true" />New domain</>}
            </button>
          )
        }
      />

      {showNew && canCreate && (
        <div className="grp-newform">
          <h3 className="grp-newform__title">New domain</h3>
          <label className="grp-newform__field">
            <span>Name *</span>
            <input className="field" type="text" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Condition" />
          </label>
          <label className="grp-newform__field">
            <span>Description <span className="grp-newform__opt">(optional)</span></span>
            <input className="field" type="text" value={newDesc} onChange={(e) => setNewDesc(e.target.value)} />
          </label>
          {error !== null && <p className="sign-form__error">{error}</p>}
          <div>
            <button type="button" className="btn btn--sm btn--primary" disabled={busy || newName.trim() === ''} onClick={() => void createDomain()}>
              {busy ? 'Saving…' : 'Create domain'}
            </button>
          </div>
        </div>
      )}

      <div className="mp-search dm-search">
        <span className="mp-search__icon">
          <SearchGlyph />
        </span>
        <input
          className="field"
          type="search"
          placeholder="Search by domain name or value…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search domains by name or value"
        />
        {valuesLoading && <span className="dm-search__hint">Loading values…</span>}
      </div>

      {loadError !== null && (
        <ReadFailed what="The domains" why={loadError} stale={domains !== null} onRetry={() => { setLoadError(null); refresh() }} />
      )}
      {searching && valuesError !== null && domains !== null && (
        <ReadFailed what="The values of some domains" why={valuesError} onRetry={() => { setValuesError(null); void loadAllValues(domains) }} />
      )}
      {matched === null ? (
        loadError === null && <p className="mp-intro" style={{ margin: 0 }}>Loading…</p>
      ) : matched.length === 0 ? (
        // Not while the values are still being read: the match may be one of them.
        !(searching && valuesLoading) && (
          <EmptyState className="empty-state--card" title={q ? `No domains matching “${query.trim()}”.` : 'No domains yet.'} />
        )
      ) : (
        <div className="dm-list">
          {matched.map((d) => (
            <DomainCard
              key={d.id}
              domain={d}
              token={token}
              mayTransfer={d.canEdit === true && (isAdmin || ownersMayTransfer)}
              onChanged={refresh}
              forceOpen={q !== ''}
              preloadedValues={searching ? valuesById[d.id] : undefined}
              query={query}
            />
          ))}
        </div>
      )}
    </div>
  )
}

/** Hands a domain to another member. Fields on every layer go on using it. */
function TransferDomainDialog({
  domain,
  token,
  onClose,
  onChanged,
}: {
  domain: CustomDomain
  token: string
  onClose: () => void
  onChanged: () => void
}) {
  const [handedOver, setHandedOver] = useState<string[] | null>(null) // it has a new owner, and this is left to read
  // The list is read again only when this closes: the card may lose its actions, and this dialog with them.
  function close(): void {
    if (handedOver) onChanged()
    onClose()
  }
  return (
    <Dialog title={handedOver ? 'Ownership transferred' : <>Transfer “{domain.name}”</>} onClose={close} cancelLabel={handedOver ? null : 'Cancel'}>
      {handedOver ? (
        <>
          {handedOver.map((said) => (
            <p key={said}>{said}</p>
          ))}
          <DialogActions>
            <button type="button" className="btn btn--primary" onClick={close}>
              Done
            </button>
          </DialogActions>
        </>
      ) : (
        <TransferOwnershipSection
          itemType="picklist"
          itemId={domain.id}
          itemNoun="domain"
          currentOwnerId={domain.ownerId}
          accessToken={token}
          onTransferred={(result) => {
            const said = afterTransfer(result, domain.name)
            if (said.length > 0) return setHandedOver(said)
            onChanged()
            onClose()
          }}
        />
      )}
    </Dialog>
  )
}

function DomainCard({
  domain,
  token,
  mayTransfer,
  onChanged,
  forceOpen = false,
  preloadedValues,
  query = '',
}: {
  domain: CustomDomain
  token: string
  mayTransfer: boolean
  onChanged: () => void
  /** Search auto-expands every match. */
  forceOpen?: boolean
  /** Values from the parent's lazy-eager batch — avoids a redundant per-card fetch on auto-expand. */
  preloadedValues?: DomainValue[]
  /** Active search text — used to highlight the matching name / value substrings. */
  query?: string
}) {
  const [openState, setOpenState] = useState(false)
  // The card's own last read: the values, why the last one failed, and the parent's batch it was made
  // beside. A batch read since then is newer than all of it.
  const [own, setOwn] = useState<{ values: DomainValue[] | null; why: string | null; beside: DomainValue[] | undefined }>(
    { values: null, why: null, beside: undefined },
  )
  const [usage, setUsage] = useState<DomainBinding[] | null>(null)
  // A failed usage read must not render as "not bound": an empty list means that only when it loaded.
  const [usageFailed, setUsageFailed] = useState(false)
  const isAdmin = useIsAdmin()
  const boundCount = domain.boundFieldCount ?? 0
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [newCode, setNewCode] = useState('')
  const [newLabel, setNewLabel] = useState('')
  const [transferring, setTransferring] = useState(false)
  const canEdit = domain.canEdit === true
  const open = forceOpen || openState
  const ownIsNewest = own.beside === preloadedValues
  const shownValues = (ownIsNewest ? (own.values ?? preloadedValues) : (preloadedValues ?? own.values)) ?? null
  const valuesError = ownIsNewest ? own.why : null
  const { confirm, confirmDialog } = useConfirm()

  function loadUsage(): void {
    getDomainUsage(domain.id, token)
      .then((u) => {
        setUsage(u)
        setUsageFailed(false)
      })
      .catch(() => {
        setUsage([])
        setUsageFailed(true)
      })
  }

  const [reads] = useState(() => new LatestRead())
  function loadValues(): void {
    const counts = reads.begin()
    getCustomDomain(domain.id, token)
      .then((d) => {
        if (counts()) setOwn({ values: d.values, why: null, beside: preloadedValues })
      })
      .catch((e) => {
        if (!counts()) return
        // What was read before stays. Nothing read is not the same as no values.
        setOwn((prev) => ({
          values: preloadedValues === undefined || prev.beside === preloadedValues ? prev.values : null,
          why: readFault(e),
          beside: preloadedValues,
        }))
      })
  }
  function load(): void {
    loadValues()
    loadUsage()
  }

  // Read on open, and again at each renewal while open: somebody else may have changed the values, or the
  // last read may have failed. While searching they come free from the parent's batch.
  const batched = preloadedValues !== undefined
  useEffect(() => {
    if (!open) return
    if (!batched) loadValues()
    if (usage === null || usageFailed) loadUsage()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, batched, token])

  async function run(fn: () => Promise<unknown>, gone = false): Promise<void> {
    setBusy(true)
    setError(null)
    try {
      await fn()
      if (!gone) load()
      onChanged() // refresh the list so value/field counts stay accurate
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Action failed')
    } finally {
      setBusy(false)
    }
  }

  /** One click deletes a domain whose values are there to be seen. When they are not, it asks first. */
  function remove(): void {
    const onConfirm = (): Promise<void> => run(() => deleteCustomDomain(domain.id, token), true)
    if (shownValues !== null && valuesError === null) {
      void onConfirm()
      return
    }
    const n = domain.valueCount
    confirm({
      title: `Delete “${domain.name}”?`,
      body: <p className="modal__muted">The list of its values here is missing, or may be out of date.</p>,
      consequence:
        n === 0
          ? 'The domain is removed. This can’t be undone.'
          : `The domain and ${n === 1 ? 'its one value' : `its ${n} values`} are removed. This can’t be undone.`,
      confirmLabel: 'Delete domain',
      onConfirm,
    })
  }

  function addValue(): void {
    if (newCode.trim() === '' || newLabel.trim() === '') return
    void run(async () => {
      await addDomainValue(domain.id, { code: newCode.trim(), label: newLabel.trim() }, token)
      setNewCode('')
      setNewLabel('')
    })
  }
  function moveValue(i: number, dir: -1 | 1): void {
    if (!shownValues) return
    const j = i + dir
    if (j < 0 || j >= shownValues.length) return
    const a = shownValues[i]
    const b = shownValues[j]
    void run(async () => {
      await updateDomainValue(domain.id, a.id, { sortOrder: b.sortOrder }, token)
      await updateDomainValue(domain.id, b.id, { sortOrder: a.sortOrder }, token)
    })
  }

  return (
    <div className="dm-card">
      <button type="button" className="dm-card__head" onClick={() => setOpenState((o) => !o)} aria-expanded={open}>
        <Caret className="dm-card__caret" open={open} />
        <span className="dm-card__name"><Highlight text={domain.name} query={query} /></span>
        <span className="dm-card__spacer" />
        <span className="dm-card__summary">
          {domain.ownerName ?? '—'} · {domain.valueCount} value{domain.valueCount === 1 ? '' : 's'}
          {' · '}{domain.boundFieldCount ?? 0} field{(domain.boundFieldCount ?? 0) === 1 ? '' : 's'}
        </span>
        {!canEdit && <span className="chip">read-only</span>}
      </button>

      {open && (
        <div className="dm-card__body">
          {domain.description && <p className="dm-card__desc">{domain.description}</p>}

          <p className="eyebrow dm-card__section">Values</p>
          {valuesError !== null && (
            <ReadFailed what="The values" why={valuesError} stale={shownValues !== null} onRetry={() => { setOwn((prev) => ({ ...prev, why: null })); loadValues() }} />
          )}
          {shownValues === null ? (
            valuesError === null && <p className="dm-card__muted">Loading…</p>
          ) : shownValues.length === 0 ? (
            <p className="dm-card__muted">No values yet.</p>
          ) : (
            <div className="dm-values">
              {shownValues.map((v, i) => (
                <div key={v.id} className="dm-value" style={{ opacity: v.active ? 1 : 0.55 }}>
                  <span className="dm-value__label">
                    <Highlight text={v.label} query={query} />
                    {!v.active && <span className="dm-value__retired"> (retired)</span>}
                  </span>
                  <span className="chip"><Highlight text={v.code} query={query} /></span>
                  <span className="dm-value__spacer" />
                  {canEdit && (
                    <div className="dm-value__actions">
                      <button type="button" className="iact" disabled={busy || i === 0} onClick={() => moveValue(i, -1)} aria-label="Move up"><ArrowUp size={13} aria-hidden="true" /></button>
                      <button type="button" className="iact" disabled={busy || i === shownValues.length - 1} onClick={() => moveValue(i, 1)} aria-label="Move down"><ArrowDown size={13} aria-hidden="true" /></button>
                      <button type="button" className="dm-value__retire" disabled={busy} onClick={() => void run(() => updateDomainValue(domain.id, v.id, { active: !v.active }, token))}>
                        {v.active ? 'Retire' : 'Restore'}
                      </button>
                      <button type="button" className="iact danger" disabled={busy} onClick={() => void run(() => deleteDomainValue(domain.id, v.id, token))} aria-label="Delete value">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" /></svg>
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {canEdit && (
            <div className="dm-addrow">
              <input className="field" type="text" placeholder="code" value={newCode} onChange={(e) => setNewCode(e.target.value)} />
              <input className="field" type="text" placeholder="label" value={newLabel} onChange={(e) => setNewLabel(e.target.value)} />
              <button type="button" className="dm-addrow__btn" disabled={busy || !newCode.trim() || !newLabel.trim()} onClick={addValue}>Add value</button>
            </div>
          )}

          <p className="eyebrow dm-card__section">Used by</p>
          {usage === null ? (
            <p className="dm-card__muted">Loading…</p>
          ) : usageFailed ? (
            <p className="dm-card__muted">Couldn’t load where this is used.</p>
          ) : usage.length === 0 ? (
            <p className="dm-card__muted">
              {boundCount > 0 ? 'Not used by anything you can view.' : 'Not bound to any field — safe to delete.'}
            </p>
          ) : (
            <div className="dm-usage">
              {usage.map((b) => (
                <span key={`${b.layerId}.${b.fieldKey}`} className="chip">{b.layerName} · {b.fieldLabel}</span>
              ))}
            </div>
          )}
          {usage !== null && !usageFailed && !isAdmin && boundCount > 0 && (
            <p className="dm-card__muted dm-card__disclaimer">
              <em>{USAGE_DISCLAIMER}</em>
            </p>
          )}

          {error !== null && <p className="sign-form__error">{error}</p>}

          {canEdit && (
            <div className="dm-card__footer">
              <button type="button" className="btn btn--xs btn--ghost" disabled={busy || boundCount > 0} onClick={remove}>
                Delete domain
              </button>
              {mayTransfer && (
                <button type="button" className="btn btn--xs btn--ghost" disabled={busy} onClick={() => setTransferring(true)}>
                  Transfer ownership…
                </button>
              )}
            </div>
          )}
          {transferring && (
            <TransferDomainDialog domain={domain} token={token} onClose={() => setTransferring(false)} onChanged={onChanged} />
          )}
          {confirmDialog}
        </div>
      )}
    </div>
  )
}
