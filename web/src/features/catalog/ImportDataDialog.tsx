import { type ChangeEvent, useEffect, useRef, useState } from 'react'

import {
  ApiError,
  cancelImportJob,
  cancelWebSourceRun,
  checkWebSource,
  createImportJob,
  createWebSource,
  fetchImportJob,
  fetchWebSourceRun,
  WebSourceRefusal,
  type ImportJob,
  type SpatialRef,
  type WebSource,
  type WebSourceCheck,
  type WebSourceRun,
} from '@/lib/api'
import { WebSchedulePicker } from '@/features/admin/WebSourcesSection'
import {
  browserTimeZone,
  buildWebSchedule,
  DEFAULT_SCHEDULE_FORM,
  isLive,
  refusalHelp,
  webRunSummary,
  webScheduleLabel,
  type ScheduleForm,
} from '@/features/admin/webSourceText'
import { estimateExternalCopyBytes, fetchExternalAllFeatures, probeExternalUrl, type ExternalProbe } from '@/features/map/addFromUrl'
import { leftOutSentence, type LeftOutColumn } from './importLeftOut'
import { isZoneName, needsTimeZone } from './importTimeZone'
import TimeZoneChoice from './TimeZoneChoice'

// The browser-side copy's size tiers. The ceiling is the import door's own GeoJSON parse guard
// (import_jobs_service._SNIFF_GEOJSON_MAX = 512 MiB): past it the upload would be refused anyway, so
// refuse here with the alternative named. Above the caution line the copy still works but is heavy
// for a tab (the whole collection is held in memory, then serialised once more for upload).
const COPY_CAUTION_BYTES = 100 * 1024 * 1024
const COPY_MAX_BYTES = 512 * 1024 * 1024
const fmtMB = (b: number): string => (b >= 1024 * 1024 * 1024 ? `${(b / (1024 * 1024 * 1024)).toFixed(1)} GB` : `${Math.max(1, Math.round(b / (1024 * 1024)))} MB`)
/** A picked file's size. fmtMB floors at 1 MB (right for a copy estimate); a 70-byte CSV is not 1 MB. */
const fmtFileSize = (b: number): string => (b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} KB` : fmtMB(b))
import CrsSearchField from './CrsSearchField'
import CloseButton from '@/components/CloseButton'

interface AppendTarget {
  id: string
  name: string
}

interface ImportDataDialogProps {
  open: boolean
  onClose: () => void
  onImported: (layerId: string) => void // parent reloads layers / navigates
  appendTargets: AppendTarget[] // vector layers the caller can offer as append targets (server re-checks)
  accessToken: string
  /** decision-kml-address-geocode.md F5: the door's address-only KML refusal offers a one-click
   *  handoff to Batch geocode addresses with the same file. Absent = no button. */
  onGeocodeInstead?: (file: File) => void
}

type ImportFormat = 'shp-zip' | 'gpkg' | 'geojson' | 'csv' | 'kml'

const FORMAT_LABEL: Record<ImportFormat, string> = {
  'shp-zip': 'zipped Shapefile',
  gpkg: 'GeoPackage',
  geojson: 'GeoJSON',
  csv: 'CSV',
  kml: 'KML / KMZ',
}

const STEPS = ['Source', 'Target', 'Options'] as const

/** The longest name a layer kept up to date may have; the server holds the same limit. */
const NAME_MAX = 80

// Mirrors the api's DEFAULT upload ceiling (config.py import_max_upload_mb = 2048). An operator who
// raises it gets a larger real limit than this line says; the server's own 413 names the true number.
const IMPORT_MAX_LABEL = '2 GB'

/** Extension → the door's format. null = unsupported. */
function detectFormat(name: string): ImportFormat | null {
  const n = name.toLowerCase()
  if (n.endsWith('.zip')) return 'shp-zip'
  if (n.endsWith('.gpkg')) return 'gpkg'
  if (n.endsWith('.geojson') || n.endsWith('.json')) return 'geojson'
  if (n.endsWith('.csv')) return 'csv'
  // KML and KMZ share one door format; the server tells them apart by zip magic (G3).
  if (n.endsWith('.kml') || n.endsWith('.kmz')) return 'kml'
  return null
}

/**
 * Catalog → Import data — the 9d bulk-import door (decision-9d-bulk-import.md §7).
 *
 * County-scale files stream to the server as the raw request body (never parsed in the
 * browser — the fence-3 lesson) and land via an async job: pick file → target (new layer
 * or append) → optional CRS override → upload → poll progress → done. The CRS field is
 * required only when the file declares none (the server's honest 422 says so — common for
 * Shapefiles whose .prj has no EPSG AUTHORITY, e.g. county HARN State Plane).
 * Laid out as three short steps — Source, Target, Options.
 * Publisher/admin only (enforced server-side; inv24).
 *
 * A web address has two ways in. "Copy once" is the browser's own copy, as it always was: the
 * browser reads the address and uploads what it read, and nothing stays linked. "Keep up to date"
 * hands the address to the server, which reads it itself on a schedule into a new, read-only layer.
 * The server checks the address its own way (it may reach what this browser cannot, and the other
 * way round), so that choice asks the server before going on.
 */
export default function ImportDataDialog({ open, onClose, onImported, appendTargets, accessToken, onGeocodeInstead }: ImportDataDialogProps) {
  const [file, setFile] = useState<File | null>(null)
  const [format, setFormat] = useState<ImportFormat | null>(null)
  const [mode, setMode] = useState<'new' | 'append'>('new')
  const [name, setName] = useState('')
  const [layerId, setLayerId] = useState('')
  const [crs, setCrs] = useState<SpatialRef | null>(null)
  const [sridNeeded, setSridNeeded] = useState(false)
  // Set when the server says the file's times have no zone: the columns it named, and the zone chosen
  // for them. Sent with the next upload of this file and nowhere else.
  const [zoneCols, setZoneCols] = useState<string[] | null>(null)
  const [timeZone, setTimeZone] = useState('UTC')
  const [busy, setBusy] = useState(false)
  const [job, setJob] = useState<ImportJob | null>(null)
  // Columns the server made no field for. Kept from the upload's answer: the status poll replaces `job` and does not carry them.
  const [leftOut, setLeftOut] = useState<LeftOutColumn[]>([])
  const [error, setError] = useState<string | null>(null)
  const [geocodeOffer, setGeocodeOffer] = useState(false)
  const pollRef = useRef<number | null>(null)
  // Source: a file (the original door) or a URL (an ArcGIS feature layer or a GeoJSON document,
  // fetched by the BROWSER page by page and handed to the same door as a GeoJSON upload; the Talus
  // server never calls the other server — decision-external-catalog-items.md's no-proxy fence).
  const [source, setSource] = useState<'file' | 'url'>('file')
  const [urlText, setUrlText] = useState('')
  const [probe, setProbe] = useState<ExternalProbe | null>(null)
  const [probing, setProbing] = useState(false)
  const [estBytes, setEstBytes] = useState<number | null>(null) // the copy's estimated size (url source)
  const [fetched, setFetched] = useState<number | null>(null) // features pulled so far (url source)
  const fetchAbortRef = useRef<AbortController | null>(null)
  const [step, setStep] = useState<0 | 1 | 2>(0)
  const [crsOpen, setCrsOpen] = useState(false) // the coordinate-system picker, opened by hand
  // A web address, kept up to date by the server instead of copied once by the browser.
  const [how, setHow] = useState<'once' | 'keep'>('once')
  const [serverCheck, setServerCheck] = useState<WebSourceCheck | null>(null)
  const [serverChecking, setServerChecking] = useState(false)
  const [serverRefusal, setServerRefusal] = useState<string | null>(null)
  const [schedule, setSchedule] = useState<ScheduleForm>(DEFAULT_SCHEDULE_FORM)
  const [canBeEmpty, setCanBeEmpty] = useState(false)
  const [keyField, setKeyField] = useState('')
  const [kept, setKept] = useState<WebSource | null>(null) // the source once it is made
  const [keptRun, setKeptRun] = useState<WebSourceRun | null>(null) // its first refresh
  const zone = browserTimeZone()
  // Each question put to the server is numbered. An answer is kept only if no newer question was
  // asked and the address has not been touched since, so an answer about one address is never
  // shown for another.
  const serverAsk = useRef(0)
  function forgetServerCheck(): void {
    serverAsk.current += 1
    setServerCheck(null)
    setServerRefusal(null)
    setServerChecking(false)
  }
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  // Clean form per open.
  useEffect(() => {
    if (open) {
      setFile(null); setFormat(null); setMode('new'); setName(''); setLayerId('')
      setCrs(null); setSridNeeded(false); setBusy(false); setJob(null); setLeftOut([]); setError(null)
      setZoneCols(null); setTimeZone(browserTimeZone())
      setSource('file'); setUrlText(''); setProbe(null); setProbing(false); setFetched(null); setEstBytes(null)
      setStep(0); setCrsOpen(false); setGeocodeOffer(false)
      setHow('once'); serverAsk.current += 1; setServerCheck(null); setServerChecking(false); setServerRefusal(null)
      setSchedule(DEFAULT_SCHEDULE_FORM); setCanBeEmpty(false); setKeyField(''); setKept(null); setKeptRun(null)
    }
    return () => fetchAbortRef.current?.abort()
  }, [open])

  // Poll the job while it runs; stop on terminal states and on unmount/close.
  useEffect(() => {
    if (!open || job === null || (job.status !== 'pending' && job.status !== 'running')) return
    pollRef.current = window.setInterval(async () => {
      try { setJob(await fetchImportJob(job.id, accessToken)) } catch { /* transient — keep polling */ }
    }, 2000)
    return () => { if (pollRef.current !== null) window.clearInterval(pollRef.current) }
  }, [open, job, accessToken])

  // The first refresh of a source that was just made: follow it until it ends.
  useEffect(() => {
    if (!open || keptRun === null || !isLive(keptRun)) return
    const t = window.setInterval(async () => {
      try {
        setKeptRun(await fetchWebSourceRun(keptRun.id, accessToken))
      } catch (err) {
        // "Not found" is final: the source was detached or its layer changed hands meanwhile.
        // Anything else is taken as passing, and the next tick asks again.
        if (err instanceof ApiError && err.status === 404) setKeptRun({ ...keptRun, status: 'canceled' })
      }
    }, 2000)
    return () => window.clearInterval(t)
  }, [open, keptRun, accessToken])

  if (!open) return null

  const terminal = job !== null && job.status !== 'pending' && job.status !== 'running'

  function onPickFile(e: ChangeEvent<HTMLInputElement>): void {
    const picked = e.target.files?.[0] ?? null
    setFile(picked)
    setError(null)
    setSridNeeded(false)
    setZoneCols(null)
    const f = picked ? detectFormat(picked.name) : null
    setFormat(f)
    if (picked && f === null) {
      setError('Unsupported file type — use a zipped Shapefile (.zip), GeoPackage (.gpkg), GeoJSON, CSV, or KML/KMZ')
    }
    if (picked && name.trim() === '') {
      setName(picked.name.replace(/\.(zip|gpkg|geojson|json|csv|kml|kmz)$/i, ''))
    }
  }

  /** The new layer's name: what was typed, else the source's own name (a file's without its
   *  extension, a service's title). ONE answer for the Options step's sentence and for the request,
   *  so the dialog cannot promise one name and create another. */
  function newLayerName(): string {
    const typed = name.trim()
    if (typed !== '') return typed
    if (source === 'url') return how === 'keep' ? (serverCheck?.title ?? probe?.title ?? '').slice(0, NAME_MAX) : (probe?.title ?? '')
    return (file?.name ?? '').replace(/\.(zip|gpkg|geojson|json|csv|kml|kmz)$/i, '')
  }

  /** Ask the server what it finds at the address. Only for "Keep up to date": the server is the
   *  one that will read it, and it applies its own rules about which addresses it may read. */
  async function checkFromServer(): Promise<void> {
    const ask = ++serverAsk.current
    setServerChecking(true)
    setServerRefusal(null)
    setServerCheck(null)
    try {
      const found = await checkWebSource(urlText.trim(), accessToken)
      if (serverAsk.current !== ask) return
      setServerCheck(found)
      setKeyField('')
      if (name.trim() === '') setName(found.title.slice(0, NAME_MAX))
    } catch (err) {
      if (serverAsk.current !== ask) return
      setServerRefusal(
        err instanceof WebSourceRefusal ? refusalHelp(err.reason, err.message)
          : err instanceof ApiError ? err.message : 'The server could not check that address.',
      )
    } finally {
      if (serverAsk.current === ask) setServerChecking(false)
    }
  }

  function choose(next: 'once' | 'keep'): void {
    setHow(next)
    setError(null)
    if (next === 'keep') {
      setMode('new') // a kept layer is always a new layer
      if (serverCheck === null && !serverChecking) void checkFromServer()
    }
  }

  async function check(): Promise<void> {
    setProbing(true)
    setError(null)
    setProbe(null)
    setEstBytes(null)
    forgetServerCheck()
    setHow('once')
    try {
      const p = await probeExternalUrl(urlText)
      if (p.externalKind !== 'arcgis-feature' && p.externalKind !== 'geojson') {
        throw new Error('That is an image or tile service — only a feature layer or a GeoJSON document can be imported. Add it as a Reference instead.')
      }
      setProbe(p)
      setEstBytes(await estimateExternalCopyBytes(p))
      if (name.trim() === '') setName(p.title)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not read that URL'
      // An ArcGIS "Token Required" is the sign-in case the instructions name — say it in those words.
      setError(/token required|invalid token|499|498/i.test(msg)
        ? 'This service needs a sign-in. Talus holds no ArcGIS token, so only public services can be copied — ask its owner to share the layer publicly, or export it as a Shapefile or GeoPackage and import the file.'
        : msg)
    } finally {
      setProbing(false)
    }
  }

  /** Make the layer and its source; the server starts the first refresh itself. */
  async function keep(): Promise<void> {
    const built = buildWebSchedule(schedule, zone)
    if (serverCheck === null || built === null) return
    setBusy(true)
    setError(null)
    try {
      // "Only when I press Refresh now" has no time of day, but its source's times do: the zone shown above is sent.
      const hasTimes = serverCheck.fields.some((f) => f.dataType === 'datetime')
      const made = await createWebSource(
        { name: newLayerName(), url: urlText.trim(), canBeEmpty, schedule: hasTimes && zone !== 'Etc/Unknown' ? { ...built, timezone: zone } : built, ...(keyField !== '' ? { keyField } : {}) },
        accessToken,
      )
      setKept(made)
      setKeptRun(made.lastRun)
    } catch (err) {
      setError(
        err instanceof WebSourceRefusal ? refusalHelp(err.reason, err.message)
          : err instanceof ApiError ? err.message : 'The layer could not be made.',
      )
    } finally {
      setBusy(false)
    }
  }

  async function submit(): Promise<void> {
    if (source === 'url' && how === 'keep') { await keep(); return }
    if (source === 'file' && (file === null || format === null)) return
    if (source === 'url' && probe === null) return
    setBusy(true)
    setError(null)
    try {
      const sridNum = crs?.srid
      let upload: File
      let fmt: ImportFormat
      if (source === 'url' && probe !== null) {
        // Pull every feature through the browser, then upload the collection as a GeoJSON file.
        const ctrl = new AbortController()
        fetchAbortRef.current = ctrl
        setFetched(0)
        const fc = await fetchExternalAllFeatures(probe, setFetched, ctrl.signal)
        if (fc.features.length === 0) throw new Error('The service returned no features')
        const base = (name.trim() || probe.title).replace(/[\\/:*?"<>|]+/g, '_')
        upload = new File([JSON.stringify(fc)], `${base}.geojson`, { type: 'application/geo+json' })
        fmt = 'geojson'
      } else {
        upload = file as File
        fmt = format as ImportFormat
      }
      const created = await createImportJob(
        upload,
        mode === 'new'
          ? { format: fmt, name: newLayerName(), sourceSrid: sridNum, timeZone: zoneCols !== null ? timeZone : undefined }
          : { format: fmt, layerId, sourceSrid: sridNum, timeZone: zoneCols !== null ? timeZone : undefined },
        accessToken,
      )
      setLeftOut(created.columns_left_out ?? [])
      setJob(created)
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      const msg = err instanceof ApiError ? err.message : err instanceof Error ? err.message : 'Import failed to start'
      // The door's honest no-CRS refusal → surface the CRS field instead of a dead end.
      const needsCrs = msg.includes('no usable CRS') || msg.includes('source_srid')
      if (needsCrs) setSridNeeded(true)
      // The door's refusal when the file's times name no zone → ask which, then send the file again.
      // The server names the columns in brackets at the end of its sentence.
      const zoneAsk = needsTimeZone(msg)
      if (zoneAsk) setZoneCols((msg.match(/\(([^()]*)\)\s*$/)?.[1] ?? '').split(', ').filter((c) => c !== ''))
      // The door's address-only KML refusal (a Google My Maps export) → offer the geocoding handoff.
      setGeocodeOffer(format === 'kml' && msg.includes('Batch geocode addresses'))
      // With no coordinate system chosen yet, the Options step says what to do in plain words; the
      // server's own sentence would only repeat it in door vocabulary.
      setError((needsCrs && crs === null) || zoneAsk ? null : msg)
    } finally {
      setBusy(false)
      setFetched(null)
      fetchAbortRef.current = null
    }
  }

  async function cancel(): Promise<void> {
    if (job === null) return
    try { setJob(await cancelImportJob(job.id, accessToken)) } catch { /* the poll will catch up */ }
  }

  async function stopKept(): Promise<void> {
    if (keptRun === null) return
    try { setKeptRun(await cancelWebSourceRun(keptRun.id, accessToken)) } catch { /* the poll will catch up */ }
  }

  /** The layer exists whether its first copy worked or not: the parent reloads either way. */
  function finishKept(): void {
    if (kept !== null) onImported(kept.targetLayerId)
    onClose()
  }

  /** Close from the backdrop or the X. While the server is making the layer there is nothing to
   *  stop, so the dialog stays until it answers; afterwards the parent is told the layer exists. */
  function close(): void {
    if (busy && source === 'url' && how === 'keep') return
    if (kept !== null) finishKept()
    else onClose()
  }

  function finish(): void {
    if (job !== null && job.status === 'completed') onImported(job.target_layer_id)
    onClose()
  }

  const progressPct =
    job?.total_rows != null && job.total_rows > 0
      ? Math.min(100, Math.round((job.processed_rows / job.total_rows) * 100))
      : null

  // The three steps. One decision per step;
  // the coordinate system sits on the last one, out of the way unless the file needs it.
  const keeping = source === 'url' && how === 'keep'
  const builtSchedule = buildWebSchedule(schedule, zone)
  const sourceReady =
    source === 'file'
      ? file !== null && format !== null
      : keeping
        ? serverCheck !== null && !serverCheck.overLimit && builtSchedule !== null
        : probe !== null && !(estBytes !== null && estBytes >= COPY_MAX_BYTES)
  const targetReady = keeping ? newLayerName() !== '' : mode === 'new' || layerId !== ''
  const appendName = appendTargets.find((t) => t.id === layerId)?.name ?? ''
  const sourceLabel = source === 'file' ? (file?.name ?? '') : keeping ? (serverCheck?.title ?? '') : (probe?.title ?? '')
  const keptEnded = keptRun !== null && !isLive(keptRun)
  const showCrs = crsOpen || sridNeeded || crs !== null

  function goTo(next: 0 | 1 | 2): void {
    setError(null)
    setGeocodeOffer(false)
    setStep(next)
  }

  return (
    <div className="modal__backdrop" role="presentation" onClick={terminal || job === null ? close : undefined}>
      <div className="modal import-dlg" role="dialog" aria-modal="true" aria-label="Import data" onClick={(e) => e.stopPropagation()}>
        <div className="modal__header">
          <h2 className="modal__title">Import data</h2>
          <CloseButton onClick={close} />
        </div>

        {kept !== null ? (
          <>
            {/* A kept layer: it exists now, and the server is making its first copy. Closing this
                dialog stops nothing. */}
            <section className="modal__section">
              <h3 className="modal__section-title">
                {keptRun === null
                  ? 'Layer made; its first copy has not started'
                  : isLive(keptRun)
                    ? 'Copying for the first time…'
                    : keptRun.status === 'completed' ? 'Layer made' : keptRun.status === 'failed' ? 'The first copy failed' : 'The first copy was stopped'}
              </h3>
              <p className="modal__muted" role="status">
                {kept.targetLayerName ?? newLayerName()} · {webRunSummary(keptRun)}
              </p>
              {keptRun === null && (
                <p className="modal__muted">Press Refresh now under Catalog → Data sources to make the first copy.</p>
              )}
              {keptRun?.status === 'completed' && (
                <p className="modal__muted">
                  It is read again {webScheduleLabel(kept.schedule)}. Change that, refresh it now or detach it under Catalog → Data sources.
                </p>
              )}
              {keptEnded && keptRun?.status !== 'completed' && (
                <p className="sign-form__error">
                  The layer was made and is empty.{' '}
                  {kept.schedule.kind === 'manual' ? 'Nothing tries again by itself: press Refresh now' : 'The server tries again on its schedule; you can also press Refresh now'},
                  or detach it, under Catalog → Data sources.
                </p>
              )}
              {kept.fieldsLeftOut !== undefined && kept.fieldsLeftOut.length > 0 && (
                <p className="modal__muted">
                  Not copied: {kept.fieldsLeftOut.slice(0, 10).join(', ')}
                  {kept.fieldsLeftOut.length > 10 && <> and {kept.fieldsLeftOut.length - 10} more</>} (a field of that name or kind
                  cannot be made).
                </p>
              )}
            </section>
            <div className="sign-form__actions">
              {keptRun !== null && isLive(keptRun) && (
                <button type="button" className="btn btn--sm" onClick={() => void stopKept()}>Stop</button>
              )}
              <button type="button" className="btn btn--sm" onClick={finishKept}>
                {keptRun?.status === 'completed' ? 'Open catalog' : 'Close'}
              </button>
            </div>
          </>
        ) : job === null ? (
          <>
            <ol className="import-dlg__steps" aria-label="Steps">
              {STEPS.map((label, i) => (
                <li key={label} aria-current={step === i ? 'step' : undefined}>
                  {i + 1} {label}
                </li>
              ))}
            </ol>

            {/* ① Source — a file (streamed to the server; nothing is parsed in the browser) or a URL
                (the browser pulls the features, then uploads them as GeoJSON). */}
            {step === 0 && (
              <section className="modal__section">
                <div className="catalog__segmented" role="group" aria-label="Import source">
                  <button
                    type="button"
                    className={`catalog__seg${source === 'file' ? ' catalog__seg--active' : ''}`}
                    aria-pressed={source === 'file'}
                    onClick={() => { setSource('file'); setError(null); setSridNeeded(false) }}
                  >
                    File
                  </button>
                  <button
                    type="button"
                    className={`catalog__seg${source === 'url' ? ' catalog__seg--active' : ''}`}
                    aria-pressed={source === 'url'}
                    onClick={() => { setSource('url'); setError(null); setSridNeeded(false) }}
                  >
                    Web address
                  </button>
                </div>
                {source === 'file' ? (
                  <>
                    {/* The native picker draws in the browser's own face and wording; a button in
                        the app's style drives it instead. */}
                    <input
                      ref={fileInputRef}
                      type="file"
                      hidden
                      accept=".zip,.gpkg,.geojson,.json,.csv,.kml,.kmz"
                      onChange={onPickFile}
                    />
                    <div className="import-dlg__file">
                      <button type="button" className="btn btn--sm btn--secondary" onClick={() => fileInputRef.current?.click()}>
                        Choose file
                      </button>
                      <span className={`import-dlg__file-name${file ? ' import-dlg__file-name--picked' : ''}`} title={file?.name}>
                        {file ? file.name : 'No file chosen'}
                      </span>
                    </div>
                    {file && format && (
                      <p className="import-dlg__hint">
                        {fmtFileSize(file.size)} · {FORMAT_LABEL[format]}
                      </p>
                    )}
                    <p className="import-dlg__hint">
                      Shapefile (.zip), GeoPackage, GeoJSON, KML/KMZ or CSV, up to {IMPORT_MAX_LABEL}.
                    </p>
                    <details className="import-dlg__more">
                      <summary>More</summary>
                      <p>
                        A CSV needs coordinate columns (lon/lat or x/y). GeoJSON is limited to 512 MB. After the
                        upload finishes the import runs on the server; closing this window does not stop it.
                      </p>
                    </details>
                  </>
                ) : (
                  <>
                    <label className="sign-form__field import-dlg__field">
                      <span>Address of an ArcGIS feature layer or a GeoJSON document</span>
                      <span className="dash-picker__search">
                        <input
                          type="url"
                          placeholder="https://…/FeatureServer/0"
                          value={urlText}
                          onChange={(e) => { setUrlText(e.target.value); setProbe(null); setError(null); forgetServerCheck(); setHow('once') }}
                        />
                        <button type="button" className="btn btn--sm" disabled={probing || urlText.trim() === ''} onClick={() => void check()}>
                          {probing ? 'Checking…' : 'Check'}
                        </button>
                      </span>
                    </label>
                    {probe && (
                      <p className="import-dlg__hint">
                        {probe.title}
                        {probe.geometryType && <> · {probe.geometryType}</>}
                        {probe.featureCount !== null && <> · {probe.featureCount.toLocaleString()} features</>}
                        {estBytes !== null && <> · about {fmtMB(estBytes)} to copy</>}
                        {probe.where && <> · where {probe.where}</>}
                      </p>
                    )}
                    {probe?.dateFields && probe.dateFields.length > 0 && (
                      <p className="import-dlg__hint">
                        Date fields are copied as dates. The time of day is not kept.
                      </p>
                    )}
                    {/* The size cue, tiered: nothing under the caution line; a one-line caution; a refusal
                        with the alternative named at the door's ceiling. */}
                    {how === 'once' && estBytes !== null && estBytes >= COPY_MAX_BYTES && (
                      <p className="sign-form__error">
                        Too large to copy through the browser (about {fmtMB(estBytes)}; the limit is 512 MB). Export a
                        Shapefile or GeoPackage from the source and import the file instead.
                      </p>
                    )}
                    {how === 'once' && estBytes !== null && estBytes >= COPY_CAUTION_BYTES && estBytes < COPY_MAX_BYTES && (
                      <p className="import-dlg__hint">
                        <strong>Large copy (about {fmtMB(estBytes)}).</strong> Keep this tab open and expect a wait. A
                        Shapefile or GeoPackage export from the source imports faster.
                      </p>
                    )}
                    {/* The browser could not read it. The server reads addresses its own way, so the
                        other way in is still worth offering; it asks the server only when chosen. */}
                    {probe === null && error !== null && !probing && how === 'once' && urlText.trim() !== '' && (
                      <p className="import-dlg__hint">
                        The server may still be able to read this address.{' '}
                        <button type="button" className="import-dlg__link" onClick={() => choose('keep')}>
                          Keep it up to date from the server instead
                        </button>
                      </p>
                    )}
                    {(probe !== null || how === 'keep') && (
                      <div className="import-dlg__how">
                        <div className="import-dlg__choices" role="radiogroup" aria-label="How to bring it in">
                        <label className={`import-dlg__choice${how === 'once' ? ' import-dlg__choice--on' : ''}`}>
                          <input type="radio" name="import-how" checked={how === 'once'} disabled={probe === null} onChange={() => choose('once')} />
                          <span>
                            <strong>Copy once</strong>
                            <small>Your browser copies the features now. Nothing stays linked.</small>
                          </span>
                        </label>
                        <label className={`import-dlg__choice${how === 'keep' ? ' import-dlg__choice--on' : ''}`}>
                          <input type="radio" name="import-how" checked={how === 'keep'} onChange={() => choose('keep')} />
                          <span>
                            <strong>Keep up to date</strong>
                            <small>The server reads this address on a schedule. The layer is read-only in Talus while it is kept up to date.</small>
                          </span>
                        </label>
                        </div>
                        {how === 'keep' && (
                          <div className="import-dlg__keep">
                            {serverChecking && <p className="import-dlg__hint" role="status">Asking the server to read the address…</p>}
                            {serverRefusal !== null && (
                              <p className="sign-form__error" role="alert">
                                {serverRefusal}{' '}
                                <button type="button" className="import-dlg__link" onClick={() => void checkFromServer()}>Try again</button>
                              </p>
                            )}
                            {serverCheck !== null && (
                              <>
                                <p className="import-dlg__hint" role="status">
                                  The server can read it: {serverCheck.title} · {serverCheck.geometryType}
                                  {serverCheck.featureCount !== null && <> · {serverCheck.featureCount.toLocaleString()} features</>}
                                  {' '}· {serverCheck.fields.length} fields
                                  {serverCheck.skippedFields.length > 0 && <> ({serverCheck.skippedFields.length} of a kind that is not copied)</>}
                                </p>
                                {serverCheck.overLimit && (
                                  <p className="sign-form__error">
                                    Too many features to keep up to date (the limit is {serverCheck.maxFeatures.toLocaleString()}). Copy it
                                    once from a file export instead.
                                  </p>
                                )}
                                <WebSchedulePicker form={schedule} onChange={setSchedule} timezone={zone} name="import-keep-schedule" />
                                {builtSchedule === null && <p className="sign-form__error">Enter an hour from 0 to 23, or a whole number of hours.</p>}
                                {serverCheck.fields.some((f) => f.dataType === 'datetime') && (
                                  <p className="import-dlg__hint">
                                    A time in this source that carries no time zone is read as {zone} time.
                                  </p>
                                )}
                                {serverCheck.kind === 'geojson' && serverCheck.fields.length > 0 && (
                                  <label className="sign-form__field">
                                    <span>Which property identifies a feature? (optional)</span>
                                    <select value={keyField} onChange={(e) => setKeyField(e.target.value)}>
                                      <option value="">None: compare features by their content</option>
                                      {serverCheck.fields.map((f) => <option key={f.name} value={f.name}>{f.name}</option>)}
                                    </select>
                                  </label>
                                )}
                                <label className="import-dlg__check">
                                  <input type="checkbox" checked={canBeEmpty} onChange={(e) => setCanBeEmpty(e.target.checked)} />{' '}
                                  This source can be empty. Without this, an empty answer is treated as a failure and the layer keeps what it has.
                                </label>
                              </>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                    <p className="import-dlg__hint">A public ArcGIS feature layer or GeoJSON address.</p>
                    <details className="import-dlg__more">
                      <summary>More about limits</summary>
                      <ul>
                        <li>
                          <strong>Public services only.</strong> Talus holds no ArcGIS token, so a service that needs a
                          sign-in cannot be read — ask its owner to share the layer publicly, or export it as a Shapefile
                          or GeoPackage and import the file.
                        </li>
                        <li>
                          <strong>Address.</strong> A layer address ends in <code>/FeatureServer/0</code> or{' '}
                          <code>/MapServer/0</code>.
                        </li>
                        <li>
                          <strong>Size.</strong> The copy is built in this tab's memory before upload. After <em>Check</em>{' '}
                          the estimate shows here; up to about 100 MB is routine, larger copies need the tab kept open,
                          and past 512 MB the import refuses — export a file instead.
                        </li>
                        <li>
                          <strong>Browser access.</strong> The service must allow cross-origin requests (CORS); ArcGIS
                          Server and ArcGIS Online do by default.
                        </li>
                        <li>
                          <strong>A live link instead of a copy:</strong> add the service as a <strong>Reference</strong>{' '}
                          — it draws on maps straight from the source but cannot feed dashboards or reports.
                        </li>
                        <li>
                          <strong>Keep up to date.</strong> The server reads the address itself, once an hour at most, into a
                          new layer nobody edits in Talus. It needs no open tab, and the address does not have to allow
                          cross-origin requests. An address inside your organization’s network has to be approved by an
                          administrator first.
                        </li>
                      </ul>
                    </details>
                  </>
                )}
              </section>
            )}

            {/* ② Target — a new layer (fields from the file) or more rows for an existing one. */}
            {step === 1 && (
              <section className="modal__section">
                <div className="catalog__segmented" role="group" aria-label="Import into">
                  <button
                    type="button"
                    className={`catalog__seg${mode === 'new' ? ' catalog__seg--active' : ''}`}
                    aria-pressed={mode === 'new'}
                    onClick={() => setMode('new')}
                  >
                    New layer
                  </button>
                  <button
                    type="button"
                    className={`catalog__seg${mode === 'append' ? ' catalog__seg--active' : ''}`}
                    aria-pressed={mode === 'append'}
                    disabled={keeping || appendTargets.length === 0}
                    title={keeping ? 'A layer that is kept up to date is always a new layer' : appendTargets.length === 0 ? 'You have no layers to add to yet' : undefined}
                    onClick={() => setMode('append')}
                  >
                    Existing layer
                  </button>
                </div>
                {mode === 'new' ? (
                  <label className="sign-form__field import-dlg__field">
                    <span>Layer name</span>
                    <input type="text" value={name} onChange={(e) => setName(e.target.value)} maxLength={keeping ? NAME_MAX : undefined} />
                  </label>
                ) : (
                  <label className="sign-form__field import-dlg__field">
                    <span>Add the features to</span>
                    <select value={layerId} onChange={(e) => setLayerId(e.target.value)}>
                      <option value="">Choose a layer…</option>
                      {appendTargets.map((t) => (
                        <option key={t.id} value={t.id}>{t.name}</option>
                      ))}
                    </select>
                  </label>
                )}
              </section>
            )}

            {/* ③ Options — what is about to happen, and the coordinate system: read from the file,
                asked for only when the server says the file declares none. */}
            {step === 2 && (
              <section className="modal__section">
                <p className="import-dlg__summary">
                  <strong>{sourceLabel}</strong>{' '}
                  {keeping ? (
                    <>
                      becomes the new layer <strong>{newLayerName()}</strong>, read again from {serverCheck?.host}{' '}
                      {builtSchedule ? webScheduleLabel(builtSchedule) : ''}. It is read-only in Talus while it is kept up to date.
                    </>
                  ) : mode === 'new' ? <>becomes the new layer <strong>{newLayerName()}</strong>.</> : <>is added to <strong>{appendName}</strong>.</>}
                </p>
                {keeping ? null : showCrs ? (
                  <div className="import-dlg__field">
                    {/* Once one is chosen the line below it says so; the prompt has done its job. */}
                    {crs === null && (
                      <p className={sridNeeded ? 'sign-form__error import-dlg__crs-need' : 'import-dlg__hint'}>
                        {sridNeeded
                          ? 'This file doesn’t say which coordinate system it uses. Choose it below — search by name or EPSG number, for example “State Plane” or “3857”.'
                          : 'Choose a coordinate system only if the file doesn’t say which one it uses.'}
                      </p>
                    )}
                    <CrsSearchField accessToken={accessToken} value={crs} onPick={setCrs} onClear={() => setCrs(null)} />
                  </div>
                ) : (
                  <div className="import-dlg__crs-row">
                    <span>
                      Coordinate system: <span className="modal__muted">read from the file</span>
                    </span>
                    <button type="button" className="import-dlg__link" onClick={() => setCrsOpen(true)}>
                      Change
                    </button>
                  </div>
                )}
                {!keeping && zoneCols !== null && (
                  <div className="import-dlg__field">
                    <TimeZoneChoice columns={zoneCols} value={timeZone} onChange={setTimeZone} browserZone={browserTimeZone()} disabled={busy} />
                  </div>
                )}
              </section>
            )}

            {error !== null && <p className="sign-form__error">{error}</p>}
            {geocodeOffer && onGeocodeInstead && file && (
              <p>
                <button type="button" className="btn btn--sm btn--accent" onClick={() => onGeocodeInstead(file)}>
                  Geocode these addresses instead
                </button>
              </p>
            )}

            <div className="sign-form__actions">
              {step === 0 ? (
                // `detail > 1` = the second click of a double-click. Back (at Target) and Cancel are drawn
                // in the same place, as are Next and Import below: without this, a double-click on Back
                // closed the dialog and a double-click on Next RAN THE IMPORT without Options being seen
                // (once-over C4). A keyboard activation has detail 0 and is unaffected.
                <button type="button" className="btn btn--sm btn--ghost" onClick={(e) => { if (e.detail > 1) return; onClose() }}>Cancel</button>
              ) : (
                <button type="button" className="btn btn--sm btn--secondary" onClick={() => goTo((step - 1) as 0 | 1)} disabled={busy}>
                  Back
                </button>
              )}
              {busy && fetched !== null && (
                <button type="button" className="btn btn--sm btn--secondary" onClick={() => fetchAbortRef.current?.abort()}>
                  Stop
                </button>
              )}
              {step < 2 ? (
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={() => goTo((step + 1) as 1 | 2)}
                  disabled={step === 0 ? !sourceReady : !targetReady}
                >
                  Next
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn--sm"
                  onClick={(e) => { if (e.detail > 1) return; void submit() }}
                  disabled={busy || !sourceReady || !targetReady || (sridNeeded && crs === null) || (zoneCols !== null && !isZoneName(timeZone))}
                >
                  {keeping
                    ? busy ? 'Making the layer…' : 'Create and keep up to date'
                    : busy
                      ? fetched !== null
                        ? `Fetching… ${fetched.toLocaleString()}${probe?.featureCount != null ? ` of ${probe.featureCount.toLocaleString()}` : ''}`
                        : 'Uploading…'
                      : 'Import'}
                </button>
              )}
            </div>
          </>
        ) : (
          <>
            {/* Progress — the job runs server-side; closing this dialog does NOT stop it. */}
            <section className="modal__section">
              <h3 className="modal__section-title">
                {job.status === 'completed' ? 'Import complete' : job.status === 'failed' ? 'Import failed' : job.status === 'canceled' ? 'Import canceled' : 'Importing…'}
              </h3>
              <p className="modal__muted">
                {job.original_name} · {job.processed_rows.toLocaleString()} processed
                {job.total_rows != null && <> of {job.total_rows.toLocaleString()}</>} ·{' '}
                {job.inserted_rows.toLocaleString()} inserted
                {job.failed_rows > 0 && <> · {job.failed_rows.toLocaleString()} refused</>}
                {progressPct !== null && <> · {progressPct}%</>}
              </p>
              {job.error !== null && <p className="sign-form__error">{job.error}</p>}
              {leftOut.length > 0 && <p className="modal__muted">{leftOutSentence(leftOut)}</p>}
              {job.failed_rows > 0 && job.error_sample.length > 0 && (
                <ul className="modal__muted">
                  {job.error_sample.slice(0, 5).map((s) => (
                    <li key={s.row}>row {s.row}: {s.reason}</li>
                  ))}
                  {job.failed_rows > job.error_sample.length && (
                    <li>… and {(job.failed_rows - job.error_sample.length).toLocaleString()} more (counts are exact; the sample is bounded)</li>
                  )}
                </ul>
              )}
            </section>

            <div className="sign-form__actions">
              {!terminal && (
                <button type="button" className="btn btn--sm" onClick={() => void cancel()}>Cancel import</button>
              )}
              <button type="button" className="btn btn--sm" onClick={finish}>
                {job.status === 'completed' ? 'Open catalog' : 'Close'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
