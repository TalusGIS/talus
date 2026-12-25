import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router'
import { useAuth } from 'react-oidc-context'

import Callout from '@/components/Callout'
import ConfirmDialog from '@/components/ConfirmDialog'
import Dialog, { DialogActions, DialogError } from '@/components/Dialog'
import ListCard from '@/components/ListCard'
import SettingRow from '@/features/catalog/SettingRow'
import {
  ApiError,
  approveWebSourceHost,
  cancelWebSourceRun,
  deleteWebSource,
  fetchAllWebSources,
  fetchWebSourceHosts,
  fetchWebSources,
  fetchWebSourceSettings,
  removeWebSourceHost,
  runWebSource,
  setWebSourceSchedule,
  setWebSourcesEnabled,
  WebSourceRefusal,
  type WebSource,
  type WebSourceHost,
  type WebSourceSchedule,
  type WebSourceSettings,
} from '@/lib/api'

import {
  browserTimeZone,
  buildWebSchedule,
  DEFAULT_SCHEDULE_FORM,
  isLive,
  pauseReason,
  refusalHelp,
  scheduleFormFrom,
  scheduleZone,
  webRunSummary,
  webScheduleLabel,
  type ScheduleForm,
  type ScheduleKind,
} from './webSourceText'

/**
 * Web addresses: layers the server keeps up to date by reading a public web address on a schedule.
 *
 * `scope="mine"` is a publisher's own sources, in Catalog → Data sources: each with its schedule,
 * its last refresh, Refresh now, Change and Detach. A new one is started in Import, from a web address.
 * `scope="admin"` is the administrator's overview, in Admin → Data sources: every source with its
 * owner and Detach, the switch for the whole feature, and the hosts inside the organization's
 * network that the server may read. Every rule is the server's; this screen only shows and asks.
 */

function say(e: unknown, fallback: string): string {
  if (e instanceof WebSourceRefusal) return refusalHelp(e.reason, e.message)
  return e instanceof ApiError ? e.message : fallback
}

const KIND_LABEL: Record<WebSource['kind'], string> = { 'arcgis-feature': 'ArcGIS feature layer', geojson: 'GeoJSON' }

export function WebSchedulePicker({ form, onChange, timezone, name }: {
  form: ScheduleForm
  onChange: (next: ScheduleForm) => void
  timezone: string
  /** The radio group's name: two pickers on one page must not share it. */
  name: string
}) {
  const set = (kind: ScheduleKind): void => onChange({ ...form, kind })
  return (
    <fieldset className="sched-pick">
      <legend>How often should Talus read it again? Times are in {timezone}.</legend>
      <label className="sched-pick__row">
        <input type="radio" name={name} checked={form.kind === 'nightly'} onChange={() => set('nightly')} />
        <span>Nightly at</span>
        <input className="sched-pick__num" value={form.hour} onChange={(e) => onChange({ ...form, hour: e.target.value })} inputMode="numeric"
          disabled={form.kind !== 'nightly'} aria-label="Hour of the day, 0 to 23" />
        <span>:00</span>
      </label>
      <label className="sched-pick__row">
        <input type="radio" name={name} checked={form.kind === 'interval'} onChange={() => set('interval')} />
        <span>Every</span>
        <input className="sched-pick__num" value={form.hours} onChange={(e) => onChange({ ...form, hours: e.target.value })} inputMode="numeric"
          disabled={form.kind !== 'interval'} aria-label="Hours between refreshes, 1 or more" />
        <span>hours</span>
      </label>
      <label className="sched-pick__row">
        <input type="radio" name={name} checked={form.kind === 'manual'} onChange={() => set('manual')} />
        <span>Only when I press Refresh now</span>
      </label>
    </fieldset>
  )
}

function ScheduleEditor({ source, busy, onSave, onCancel }: { source: WebSource; busy: boolean; onSave: (s: WebSourceSchedule) => void; onCancel: () => void }) {
  const paused = pauseReason(source) !== null
  // A paused source is by hand only, and saving "by hand" again would resume nothing: it is offered
  // the schedule a new source starts with instead.
  const [form, setForm] = useState<ScheduleForm>(paused ? DEFAULT_SCHEDULE_FORM : scheduleFormFrom(source.schedule))
  const zone = scheduleZone(source, browserTimeZone())
  const built = buildWebSchedule(form, zone)
  return (
    <div>
      <WebSchedulePicker form={form} onChange={setForm} timezone={zone} name={`web-sched-${source.id}`} />
      {built === null && <p className="sa__error">Enter an hour from 0 to 23, or a whole number of hours.</p>}
      <button type="button" className="btn btn--sm btn--primary" disabled={busy || built === null} onClick={() => { if (built) onSave(built) }}>Save</button>{' '}
      <button type="button" className="btn btn--sm btn--ghost" onClick={onCancel} disabled={busy}>Cancel</button>
    </div>
  )
}

export default function WebSourcesSection({ scope, onChanged }: {
  scope: 'mine' | 'admin'
  /** Called after a source was detached, rescheduled or refreshed here, so a page that marks
   *  layers by their sources can read them again. */
  onChanged?: () => void
}) {
  const auth = useAuth()
  const token = auth.user?.access_token ?? ''
  const adminView = scope === 'admin'

  const [sources, setSources] = useState<WebSource[]>([])
  const [enabled, setEnabled] = useState(true)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState<string | null>(null) // what the last action was refused for
  const [loadError, setLoadError] = useState<string | null>(null) // the list could not be read; clears when it can
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const [confirmDetach, setConfirmDetach] = useState<WebSource | null>(null)

  const reload = useCallback(async () => {
    if (!token) return
    try {
      if (adminView) {
        setSources(await fetchAllWebSources(token))
      } else {
        const mine = await fetchWebSources(token)
        setSources(mine.sources)
        setEnabled(mine.enabled)
      }
      setLoaded(true)
      setLoadError(null)
    } catch (e) {
      setLoadError(say(e, 'Could not load web addresses.'))
    }
  }, [token, adminView])

  useEffect(() => { void reload() }, [reload])

  // While any refresh is waiting or under way, read the list again every two seconds.
  const anyLive = sources.some((s) => isLive(s.lastRun))
  useEffect(() => {
    if (!anyLive) return
    const t = window.setInterval(() => void reload(), 2000)
    return () => window.clearInterval(t)
  }, [anyLive, reload])

  async function act(what: () => Promise<unknown>, fallback: string): Promise<void> {
    setBusy(true)
    setError(null)
    try {
      await what()
      onChanged?.()
    } catch (e) {
      setError(say(e, fallback))
    } finally {
      // Read again either way: a refusal often means the list on screen is no longer how things are.
      await reload()
      setBusy(false)
    }
  }

  return (
    <>
      <ListCard
        title="Web addresses"
        line={
          adminView
            ? 'Every layer in the organization that the server keeps up to date from a web address, with its owner.'
            : 'Layers the server keeps up to date by reading a public ArcGIS feature layer or GeoJSON address on a schedule.'
        }
        more={
          adminView ? (
            <p>You can detach one for oversight; its layer stays, with its last good copy.</p>
          ) : (
            <p>
              While a layer is kept up to date it is read-only in Talus; Detach turns it into an ordinary layer you
              can edit. Start a new one from Import, on the Catalog’s Layers tab: choose A web address, then Keep up
              to date.
            </p>
          )
        }
      >
      {adminView && <WebSourcesSwitch token={token} />}
      {!adminView && loaded && !enabled && (
        <Callout tone="neutral" title="Switched off">
          An administrator has switched this off for the organization. Nothing is refreshed until it is switched on
          again; your layers keep their last good copy.
        </Callout>
      )}
      {loadError && <p className="sa__error" role="alert">{loadError}</p>}
      {error && <p className="sa__error" role="alert">{error}</p>}

      {loaded && sources.length === 0 ? (
        <p className="list-card__none">{adminView ? 'No web addresses in the organization yet.' : 'No web addresses yet.'}</p>
      ) : (
        <table className="data-table">
          <thead>
            <tr><th>Layer</th>{adminView && <th>Owner</th>}<th>Source</th><th>Refresh</th><th>Last refresh</th><th aria-label="Actions"></th></tr>
          </thead>
          <tbody>
            {sources.map((s) => {
              const live = isLive(s.lastRun)
              const paused = pauseReason(s)
              return (
                <tr key={s.id}>
                  <td><Link to={`/catalog/${s.targetLayerId}`}>{s.targetLayerName ?? s.targetLayerId}</Link></td>
                  {adminView && <td>{s.ownerName ?? s.ownerId}</td>}
                  <td title={s.url}>
                    {s.host}{s.port !== 443 ? `:${s.port}` : ''}
                    <br /><small>{KIND_LABEL[s.kind]} · {s.fieldCount} fields</small>
                  </td>
                  <td>
                    {editing === s.id ? (
                      <ScheduleEditor
                        source={s}
                        busy={busy}
                        onCancel={() => setEditing(null)}
                        onSave={(sch) => void act(async () => { await setWebSourceSchedule(s.id, sch, token); setEditing(null) }, 'Could not save the schedule.')}
                      />
                    ) : (
                      <>
                        {paused !== null ? (
                          <><span className="sa-badge sa-badge--warning">Paused</span><br /><small>{paused}</small></>
                        ) : (
                          <>
                            {webScheduleLabel(s.schedule)}
                            {s.nextRunAt && s.schedule.kind !== 'manual' && <><br /><small>next {new Date(s.nextRunAt).toLocaleString()}</small></>}
                          </>
                        )}
                        {!adminView && (
                          <>{' '}<button type="button" className="btn btn--sm" onClick={() => setEditing(s.id)} disabled={busy}>
                            {paused !== null ? 'Set a schedule' : 'Change'}
                          </button></>
                        )}
                      </>
                    )}
                  </td>
                  <td>
                    {s.staleSince && paused === null && (
                      <>
                        <span className="sa-badge sa-badge--off">failing since {new Date(s.staleSince).toLocaleString()}</span><br />
                        {s.lastError && s.lastRun?.status !== 'failed' && <><small>{s.lastError}</small><br /></>}
                      </>
                    )}
                    {webRunSummary(s.lastRun)}
                    {s.lastRun?.finishedAt && <><br /><small>{new Date(s.lastRun.finishedAt).toLocaleString()}</small></>}
                  </td>
                  <td>
                    <div className="row-acts">
                      {live && !adminView ? (
                        <button type="button" className="btn btn--sm" disabled={busy} onClick={() => void act(() => cancelWebSourceRun(s.lastRun!.id, token), 'Could not stop the refresh.')}>Stop</button>
                      ) : !adminView ? (
                        <button type="button" className="btn btn--sm" onClick={() => void act(() => runWebSource(s.id, token), 'Could not start a refresh.')} disabled={busy}>Refresh now</button>
                      ) : null}
                      <button type="button" className="btn btn--sm btn--danger" onClick={() => setConfirmDetach(s)} disabled={busy}>Detach</button>
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      </ListCard>

      {adminView && <ApprovedHosts token={token} />}

      {confirmDetach && (
        <ConfirmDialog
          title="Detach this web address?"
          confirmLabel="Detach"
          tone="danger"
          busy={busy}
          onConfirm={() => void act(async () => { await deleteWebSource(confirmDetach.id, token); setConfirmDetach(null) }, 'Could not detach the web address.')}
          onCancel={() => setConfirmDetach(null)}
        >
          “{confirmDetach.targetLayerName ?? confirmDetach.targetLayerId}” stops refreshing and becomes an ordinary layer that can be
          edited. It keeps the features it has now. The address it was read from is forgotten.
        </ConfirmDialog>
      )}
    </>
  )
}

interface HostForm {
  host: string
  port: string
  allowHttp: boolean
  caPem: string
  note: string
}

const EMPTY_HOST: HostForm = { host: '', port: '443', allowHttp: false, caPem: '', note: '' }


/**
 * The administrator's switch for the whole of it, as the first row of the list's card. A switch,
 * because it takes effect at once; switching off asks first, because it stops every refresh.
 */
export function WebSourcesSwitch({ token }: { token: string }) {
  const [settings, setSettings] = useState<WebSourceSettings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirmOff, setConfirmOff] = useState(false)

  const reload = useCallback(async () => {
    if (!token) return
    try {
      setSettings(await fetchWebSourceSettings(token))
    } catch (e) {
      setError(say(e, 'Could not load the settings for web addresses.'))
    }
  }, [token])

  useEffect(() => { void reload() }, [reload])

  async function set(on: boolean): Promise<void> {
    setBusy(true)
    setError(null)
    try {
      await setWebSourcesEnabled(on, token)
      setConfirmOff(false)
    } catch (e) {
      setError(say(e, on ? 'Could not switch it on.' : 'Could not switch it off.'))
    } finally {
      // Read again either way: a refusal may mean the switch on screen is no longer how things are.
      await reload()
      setBusy(false)
    }
  }

  if (settings !== null && !settings.available) {
    return (
      <Callout tone="neutral" title="Not offered">
        This deployment is set not to keep layers up to date from web addresses (<code>WEB_SOURCES_AVAILABLE</code> in
        the server’s settings). Nothing here can be switched on until that is changed.
      </Callout>
    )
  }
  return (
    <>
      <SettingRow
        name="Keep layers up to date from web addresses"
        line={
          settings === null || settings.enabled
            ? 'While on, publishers can add public web addresses, and the server refreshes them on their schedules.'
            : 'Off: nothing is refreshed and no new web address can be added. Layers keep their last good copy.'
        }
        checked={settings === null ? null : settings.enabled}
        disabled={busy}
        onChange={(on) => (on ? void set(true) : setConfirmOff(true))}
        error={error}
      />
      {confirmOff && (
        <ConfirmDialog
          title="Switch web addresses off?"
          confirmLabel="Switch off"
          tone="danger"
          busy={busy}
          onConfirm={() => void set(false)}
          onCancel={() => setConfirmOff(false)}
        >
          Nothing will be refreshed, for anyone, until it is switched on again. A refresh under way stops and changes nothing.
          Layers keep their last good copy and stay read-only.
        </ConfirmDialog>
      )}
    </>
  )
}

/** The hosts inside the organization's network that the server may read, and the form that approves one. */
export function ApprovedHosts({ token }: { token: string }) {
  const [settings, setSettings] = useState<WebSourceSettings | null>(null)
  const [hosts, setHosts] = useState<WebSourceHost[]>([])
  const [form, setForm] = useState<HostForm | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirmRemove, setConfirmRemove] = useState<WebSourceHost | null>(null)

  const reload = useCallback(async () => {
    if (!token) return
    try {
      const [s, h] = await Promise.all([fetchWebSourceSettings(token), fetchWebSourceHosts(token)])
      setSettings(s)
      setHosts(h)
    } catch (e) {
      setError(say(e, 'Could not load the settings for web addresses.'))
    }
  }, [token])

  useEffect(() => { void reload() }, [reload])

  async function act(what: () => Promise<unknown>, fallback: string): Promise<boolean> {
    setBusy(true)
    setError(null)
    try {
      await what()
      await reload()
      return true
    } catch (e) {
      setError(say(e, fallback))
      return false
    } finally {
      setBusy(false)
    }
  }

  const port = form ? Number(form.port) : 0
  const formReady = form !== null && form.host.trim() !== '' && Number.isInteger(port) && port >= 1 && port <= 65535

  async function approve(): Promise<void> {
    if (form === null || !formReady) return
    const ok = await act(
      () => approveWebSourceHost({
        host: form.host.trim(), port, allowHttp: form.allowHttp,
        caPem: form.caPem.trim() === '' ? null : form.caPem, note: form.note.trim() === '' ? null : form.note.trim(),
      }, token),
      'Could not approve that host.',
    )
    if (ok) setForm(null)
  }

  // What approving a host lets every publisher do. In view on the page and again where the act is.
  const whatItAllows = (
    <Callout tone="warning">
      Approve only a server whose data any publisher may copy: the server can reach machines inside your network that
      the publisher cannot.
    </Callout>
  )
  const offered = settings !== null && settings.available && settings.insideHostsAllowed

  return (
    <>
      <ListCard
        title="Approved inside hosts"
        line="An address inside your organization’s network is refused unless its host and port are approved here."
        more={
          <p>
            A publisher can aim the server at any public address. Talus’s own services and the loopback address can
            never be approved.
          </p>
        }
        action={
          offered && (
            <button type="button" className="btn btn--sm" onClick={() => { setForm(EMPTY_HOST); setError(null) }} disabled={busy}>
              Approve a host
            </button>
          )
        }
      >
        {whatItAllows}
        {settings !== null && !settings.insideHostsAllowed && (
          <Callout tone="neutral" title="Not offered">
            This deployment is set never to read addresses inside the network (<code>WEB_SOURCES_ALLOW_INSIDE_HOSTS</code>).
            Approvals are kept and are not used.
          </Callout>
        )}
        {error && !form && <p className="sa__error" role="alert">{error}</p>}
        {hosts.length === 0 ? (
          <p className="list-card__none">No inside host is approved. Only public addresses can be kept up to date.</p>
        ) : (
          <table className="data-table">
            <thead><tr><th>Host</th><th>Allows</th><th>Used by</th><th>Approved</th><th aria-label="Actions"></th></tr></thead>
            <tbody>
              {hosts.map((h) => (
                <tr key={h.id}>
                  <td>{h.host}:{h.port}{h.note ? <><br /><small>{h.note}</small></> : null}</td>
                  <td>
                    {h.allowHttp ? 'https and http' : 'https only'}
                    {h.hasCertificate && <><br /><small>with its own certificate authority</small></>}
                  </td>
                  <td>{h.sources === 1 ? '1 source' : `${h.sources} sources`}</td>
                  <td>{h.approvedByName ?? h.approvedBy}{h.approvedAt ? <><br /><small>{new Date(h.approvedAt).toLocaleDateString()}</small></> : null}</td>
                  <td>
                    <div className="row-acts">
                      <button type="button" className="btn btn--sm btn--danger" onClick={() => setConfirmRemove(h)} disabled={busy}>Remove</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </ListCard>

      {form && (
        <Dialog title="Approve a host" size="md" onClose={() => { setForm(null); setError(null) }} busy={busy} dirty="auto">
          <div className="modal__section">
            {whatItAllows}
            <label className="sign-form__field">
              <span>Host (a name or an IP address, as it appears in the address)</span>
              <input value={form.host} onChange={(e) => setForm({ ...form, host: e.target.value })} placeholder="gis.internal.example.gov" autoComplete="off" />
            </label>
            <label className="sign-form__field">
              <span>Port</span>
              <input value={form.port} onChange={(e) => setForm({ ...form, port: e.target.value })} inputMode="numeric" style={{ width: '6em' }} />
            </label>
            <label className="sa-check">
              <input type="checkbox" checked={form.allowHttp} onChange={(e) => setForm({ ...form, allowHttp: e.target.checked })} />
              <span>Allow an unencrypted address (http://) for this host and port</span>
            </label>
            <label className="sign-form__field">
              <span>Certificate authority (optional): paste the PEM of the authority that signed this server’s certificate, if it is your own</span>
              <textarea value={form.caPem} onChange={(e) => setForm({ ...form, caPem: e.target.value })} rows={4} spellCheck={false}
                placeholder="-----BEGIN CERTIFICATE-----" />
            </label>
            <p className="admin__note">The certificate is always checked. Adding an authority adds one to trust for this host; it never turns checking off.</p>
            <label className="sign-form__field">
              <span>Note (optional)</span>
              <input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} maxLength={200} placeholder="County parcel server" />
            </label>
            <DialogError>{error}</DialogError>
          </div>
          <DialogActions>
            <button type="button" className="btn btn--primary" onClick={() => void approve()} disabled={busy || !formReady}>Approve</button>
          </DialogActions>
        </Dialog>
      )}

      {confirmRemove && (
        <ConfirmDialog
          title="Remove this approval?"
          confirmLabel="Remove"
          tone="danger"
          busy={busy}
          onConfirm={() => void act(async () => { await removeWebSourceHost(confirmRemove.id, token); setConfirmRemove(null) }, 'Could not remove the approval.')}
          onCancel={() => setConfirmRemove(null)}
        >
          {confirmRemove.sources > 0
            ? `${confirmRemove.sources === 1 ? '1 source reads' : `${confirmRemove.sources} sources read`} ${confirmRemove.host}:${confirmRemove.port}. Each will fail at its next refresh and keep its last good copy.`
            : `No source reads ${confirmRemove.host}:${confirmRemove.port} now.`}
        </ConfirmDialog>
      )}
    </>
  )
}
