import { useEffect, useRef, useState } from 'react'
import { ClipboardList, Layers, Table } from 'lucide-react'
import { HexColorInput, HexColorPicker } from 'react-colorful'

import {
  ApiError,
  createCustomField,
  createLayer,
  createTaskLayer,
  deleteLayer,
  fetchOrgSettings,
  fetchShareableGroups,
  listCustomDomains,
  previewImportFields,
  searchSpatialRefs,
  setLayerShares,
} from '@/lib/api'
import type { CustomDomain, CustomFieldCreate, ShareGroup, SpatialRef } from '@/lib/api'
import { useIsAdmin } from '@/lib/auth/roles'
import { GNSS_FIELD_KEYS, gnssBundleDrafts } from '@/lib/gnssBundle'

import { AddFieldForm } from '@/features/catalog/CustomFieldsSection'
import type { AddFieldFormHandle } from '@/features/catalog/CustomFieldsSection'
import type { SeedIngestContext, WizardFileSeed } from '@/features/map/addFromFile'
import { browserTimeZone } from '@/features/admin/webSourceText'
import TimeZoneChoice from '@/features/catalog/TimeZoneChoice'
import { isZoneName } from '@/features/catalog/importTimeZone'
import SharingSection from '@/features/catalog/SharingSection'
import Callout from '@/components/Callout'
import ChoiceCards, { type Choice } from '@/components/ChoiceCards'
import Fold from '@/components/Fold'
import Wizard from '@/components/Wizard'

// Same 6 colours as the old dialog; first (teal) matches DEFAULT_SLOT_COLOR.
const PALETTE = ['#2a9d8f', '#7b5cd6', '#c0392b', '#16a085', '#d35400', '#8e44ad']

/**
 * What is being made. A blank layer and a table are built here, field by field; a task layer is made
 * whole by the server, from its template, so its wizard asks only for a name and who may see it.
 */
export type LayerKind = 'blank' | 'table' | 'tasks'

/** A blank layer's geometry. A table is a kind of its own, not a geometry; a raster is uploaded on the Rasters tab. */
export type WizardGeometry = 'point' | 'line' | 'polygon'

const GEOMETRY_OPTIONS: { value: WizardGeometry; label: string }[] = [
  { value: 'point', label: 'Point' },
  { value: 'line', label: 'Line' },
  { value: 'polygon', label: 'Polygon' },
]

const KINDS: Choice<LayerKind>[] = [
  { value: 'blank', title: 'Blank layer', detail: 'Points, lines or polygons, with the fields you define.', icon: <Layers size={18} aria-hidden="true" /> },
  { value: 'table', title: 'Table', detail: 'Rows with no geometry.', icon: <Table size={18} aria-hidden="true" /> },
  { value: 'tasks', title: 'Task layer', detail: 'A point layer set up for tasks.', icon: <ClipboardList size={18} aria-hidden="true" /> },
]

// The steps after Kind. A table has no coordinate system. A task layer's coordinate system and fields
// are the template's, so it has neither step.
const STEPS: Record<LayerKind, string[]> = {
  blank: ['Details', 'Coordinate system', 'Fields', 'Sharing'],
  table: ['Details', 'Fields', 'Sharing'],
  tasks: ['Details', 'Sharing'],
}
const CREATE: Record<LayerKind, string> = { blank: 'Create layer', table: 'Create table', tasks: 'Create task layer' }
/** The name a task layer starts with. */
const TASKS_NAME = 'Tasks'

function fieldTypeLabel(f: CustomFieldCreate): string {
  if (f.dataType === 'coded') return 'picklist'
  if (f.dataType === 'boolean') return 'yes / no'
  if (f.dataType === 'datetime') return 'date and time'
  if (f.dataType === 'number' && f.numericSubtype) return f.numericSubtype.replace('_', ' ')
  return f.dataType
}

/**
 * New layer: a wizard that makes a blank layer, a table or a task layer.
 *
 * Its first step asks which. A caller that already knows (the Tables tab, a button for task layers)
 * opens it past that step, and Back still reaches it. Opened from a file picked on the map (`seed`), it
 * has no such step: the file is a layer of features, and its geometry is the file's.
 *
 * Nothing of the layer is written until the last button. For a blank layer or a table every choice is
 * held here and then sent in order: the layer, each field, the sharing; if a field or the sharing fails
 * the layer is taken away again, and if that fails too the wizard says a layer of that name may have
 * been left. One thing is written earlier: a new pick list made while adding a field is made for the
 * organization at that moment, and stays if the wizard is then closed. A task layer is made by one call, and
 * its sharing by a second. If that second call fails the task layer is kept, because taking it away
 * from here would leave its pick lists behind, and the wizard says where to set the sharing instead.
 *
 * The last button is offered from Details on, not only on the last step: a layer with every later
 * step left as it stands is a common thing to want.
 */
export default function CreateLayerWizard({ open, ...rest }: { open: boolean } & NewLayerProps) {
  // Drawn only while open, so each opening starts from nothing. Kept on the page between openings, it
  // drew its last step for a moment before clearing it, and the keyboard, put on that step's first
  // control, was left on nothing when the step went.
  return open ? <NewLayerWizard {...rest} /> : null
}

interface NewLayerProps {
  onClose: () => void
  /** ingest is set only for a file-seeded wizard: what the post-Finish import needs (decision-add-from-file.md). */
  onCreated: (layerId: string, ingest: SeedIngestContext | undefined, kind: LayerKind) => void
  accessToken: string
  /** The kind chosen when it opens. */
  initialKind?: LayerKind
  /** Open on Details, with the kind already chosen: for a caller whose button named the kind. */
  pastKind?: boolean
  /** Add-from-file: open pre-filled from a picked file (title/geometry/fields/CRS + csv column pick). */
  seed?: WizardFileSeed | null
}

/** The wizard itself, from the moment it opens to the moment it closes. */
export function NewLayerWizard({
  onClose,
  onCreated,
  accessToken,
  initialKind = 'blank',
  pastKind = false,
  seed = null,
}: NewLayerProps) {
  const isAdmin = useIsAdmin()
  // Every starting value is the one for this opening: a file seed lays its pre-fill (title from the
  // filename, geometry/fields/CRS from the file, csv coordinate candidates) over the plain ones.
  // A seeded wizard has no Kind step, so its first step is Details already.
  const [step, setStep] = useState(seed === null && pastKind ? 1 : 0)

  const [kind, setKind] = useState<LayerKind>(seed ? 'blank' : initialKind)

  // Details
  const [title, setTitle] = useState(seed ? seed.fileName.replace(/\.[^.]+$/, '') : initialKind === 'tasks' ? TASKS_NAME : '')
  const [touched, setTouched] = useState(false)
  const [color, setColor] = useState(PALETTE[0])
  const [customColor, setCustomColor] = useState(false) // the large picker, opened by hand
  const [geometry, setGeometry] = useState<WizardGeometry>(seed?.geometry ?? 'point')
  const [schemaMode, setSchemaMode] = useState<'manual' | 'import'>('manual')

  // ② Spatial Reference
  const [workingSrid, setWorkingSrid] = useState(seed?.detectedSrid ?? 4326)
  const [sridName, setSridName] = useState(seed?.detectedSrid && seed.detectedSrid !== 4326 ? `EPSG:${seed.detectedSrid}` : 'WGS 84')
  const [crsQuery, setCrsQuery] = useState('')
  const [crsResults, setCrsResults] = useState<SpatialRef[]>([])
  // Explicit-CRS gate (see crsUndeclared below). MUST live up here with the other hooks — the
  // component returns early further down, and a hook below such a line crashes the wizard with
  // React #310 (shipped + caught live, B5 2026-08-11).
  const [crsConfirmed, setCrsConfirmed] = useState(false)
  // Add-from-file CSV seeds only: which columns hold the coordinates (pre-picked by the preview's
  // auto-detect, user-overridable — decision-add-from-file.md §2.3).
  const [xCol, setXCol] = useState(seed?.xColumn ?? '')
  // The zone a file's zoneless times are in, asked only when the preview found some; it goes with
  // this import's rows and nowhere else.
  const [timeZone, setTimeZone] = useState(() => browserTimeZone())
  const [yCol, setYCol] = useState(seed?.yColumn ?? '')
  // Advanced: store geometry natively in the picked CRS (byte-exact for survey/high-accuracy). Only offered
  // for a projected CRS (working_srid <> 4326); decision-crs-native-slice1.md.
  const [nativeStorage, setNativeStorage] = useState(false)

  // ③ Fields (draft)
  const [draftFields, setDraftFields] = useState<CustomFieldCreate[]>(seed ? seed.fields : [])
  // GNSS metadata bundle (decision-gnss-metadata-fields.md): checked appends the bundle drafts,
  // unchecked removes still-present bundle keys. The drafts stay ordinary fields — individually
  // removable, so the box records the last toggle action, not a live all-present invariant.
  const [gnssChecked, setGnssChecked] = useState(false)
  const [domains, setDomains] = useState<CustomDomain[]>([])
  const [importBusy, setImportBusy] = useState(false)
  const importInput = useRef<HTMLInputElement>(null)
  // Drive the bottom-bar "Add field" button (the form's submit is exposed via ref; validity via callback).
  const fieldFormRef = useRef<AddFieldFormHandle>(null)
  const [fieldFormCanAdd, setFieldFormCanAdd] = useState(false)
  // Something was typed into the add-a-field form. The form keeps its own text, so this is how the
  // wizard knows that closing would lose a field that was begun and not yet added.
  const [fieldTyped, setFieldTyped] = useState(false)

  // ④ Sharing (draft)
  const [level, setLevel] = useState<'owner' | 'org' | 'public'>('owner')
  const [selectedGroups, setSelectedGroups] = useState<Set<string>>(new Set())
  const [groups, setGroups] = useState<ShareGroup[]>([])
  const [publicEnabled, setPublicEnabled] = useState(false)
  const [nonadminMayPublic, setNonadminMayPublic] = useState(false)

  const [busy, setBusy] = useState(false)
  // What went wrong, or what an import of fields did. Anew at each saying, so the same words said twice
  // are brought into view twice.
  const [said, setSaid] = useState<{ text: string; ofNewField: boolean } | null>(null)
  const saidAt = useRef<HTMLParagraphElement>(null)
  // The add-a-field form was submitted from another step and refused. The form keeps its own message, and said
  // it while its step was hidden, so the keyboard goes there once the step is drawn. Anew at each refusal.
  const [fieldRefused, setFieldRefused] = useState<object | null>(null)
  // A task layer that was made and whose sharing could not be set: it exists, so the wizard must not
  // make it again; what is left is to open it or close.
  const [madeTasks, setMadeTasks] = useState<string | null>(null)

  function setError(text: string | null, ofNewField = false): void {
    setSaid(text === null ? null : { text, ofNewField })
  }

  // A step can be taller than the dialog, and the button just pressed may be gone with its step. Putting
  // the keyboard on the message scrolls it into view, has it read out, and keeps the keyboard in the dialog.
  useEffect(() => {
    if (said !== null) saidAt.current?.focus()
  }, [said])
  useEffect(() => {
    if (fieldRefused !== null) fieldFormRef.current?.toMessage()
  }, [fieldRefused])

  function refreshDomains(): void {
    listCustomDomains(accessToken).then(setDomains).catch(() => {})
  }

  // Load the reference data once, as the wizard opens.
  // accessToken must NOT be a dependency: the OIDC silent renew swaps the token every ~4 min, and
  // re-running this on each new token once wiped an open wizard back to step 1 mid-work (B5b
  // 2026-08-11). The fetches below capture the token at open; later calls read the fresh prop from
  // render scope.
  useEffect(() => {
    refreshDomains()
    if (seed?.detectedSrid && seed.detectedSrid !== 4326) {
      // Resolve the detected EPSG code to its display name (best-effort; the code label stands in).
      const srid = seed.detectedSrid
      searchSpatialRefs(String(srid), accessToken)
        .then((rs) => {
          const hit = rs.find((r) => r.srid === srid)
          if (hit) setSridName(hit.name)
        })
        .catch(() => {})
    }
    searchSpatialRefs('', accessToken).then(setCrsResults).catch(() => {})
    fetchShareableGroups(accessToken).then(setGroups).catch(() => {})
    fetchOrgSettings(accessToken)
      .then((o) => {
        setPublicEnabled(o.publicAnonAccessEnabled)
        setNonadminMayPublic(o.nonadminCanSharePublic)
      })
      .catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const titleMissing = title.trim() === ''
  const mayTogglePublic = isAdmin || nonadminMayPublic
  const isTable = kind === 'table' // a standalone non-spatial table (no CRS step, not drawn)
  const isTasks = kind === 'tasks'
  const steps = seed === null ? ['Kind', ...STEPS[kind]] : STEPS.blank
  const here = steps[step]

  /** Choosing a kind. A task layer starts with a name of its own, which goes again with the kind unless it was changed. */
  function chooseKind(next: LayerKind): void {
    if (next === 'tasks' && title.trim() === '') setTitle(TASKS_NAME)
    if (next !== 'tasks' && isTasks && title === TASKS_NAME) setTitle('')
    setKind(next)
    setError(null)
  }

  function runCrsSearch(q: string): void {
    setCrsQuery(q)
    searchSpatialRefs(q, accessToken).then(setCrsResults).catch(() => {})
  }

  function addDraftFields(fields: CustomFieldCreate[]): void {
    setDraftFields((prev) => {
      const have = new Set(prev.map((f) => f.fieldKey))
      const fresh = fields.filter((f) => !have.has(f.fieldKey))
      // keep the draft order stable; re-number sortOrder on commit isn't needed (server assigns by insert order)
      return [...prev, ...fresh]
    })
  }

  function toggleGnssBundle(checked: boolean): void {
    setGnssChecked(checked)
    if (checked) {
      // Sort after everything already drafted (the bundle is meaningless for desk digitizing —
      // it must never crowd the top of the attribute form). addDraftFields skips existing keys.
      addDraftFields(gnssBundleDrafts((draftFields.length + 1) * 10))
    } else {
      setDraftFields((prev) => prev.filter((f) => !GNSS_FIELD_KEYS.has(f.fieldKey)))
    }
  }

  async function onImportFile(file: File): Promise<void> {
    setImportBusy(true)
    setError(null)
    try {
      const lower = file.name.toLowerCase()
      let result
      if (lower.endsWith('.csv')) {
        result = await previewImportFields({ format: 'csv', csv_text: await file.text() }, accessToken)
      } else {
        const b64 = await fileToBase64(file)
        const format = lower.endsWith('.gpkg') ? 'geopackage' : 'esri-xml'
        result = await previewImportFields({ format, payload_base64: b64 }, accessToken)
        if (result.needsTable) {
          // A multi-table GDB — pick the first feature class for v1 (the Manage import has the full picker).
          const first = result.tables?.[0]?.name
          if (first) result = await previewImportFields({ format, payload_base64: b64, table: first }, accessToken)
        }
        // needsTable with NO tables leaves `result` as the picker response, which carries no
        // fields/rows/summary — every line below would throw on it. Pre-existing; guarded here rather
        // than left to surface as "Import failed" with a TypeError behind it.
        if (result.needsTable) {
          setError('That workspace lists feature classes but none could be read — use Manage → Fields to pick one.')
          return
        }
      }
      const n = result.fields.length
      const coded = result.summary.coded ?? 0
      addDraftFields(result.fields)
      // NAME the fields that did not import, and why. The server already returns a per-field verdict
      // (`rows[]` = {fieldKey, status, reason}) and the Manage → Fields importer renders it as a table;
      // this wizard used to collapse it to "N row(s) had errors", which told an operator that something
      // was wrong but not WHAT or WHICH — unactionable, and it cost a Pro-rig thread chasing a
      // non-existent server gap before anyone noticed the detail was being thrown away here.
      // Duplicates are reported separately: an already-defined field is a SKIP, not an error, and
      // merging the two counts was half of why the old message read as a failure.
      const failed = result.rows.filter((r) => r.status === 'error')
      const dupes = result.rows.filter((r) => r.status === 'duplicate')
      // A renamed field IMPORTED — it is not a failure — but the operator has to learn the new key here,
      // because this wizard has no per-row table to read it from (decision-esri-field-name-clash.md §3.5).
      const renamed = result.rows.filter((r) => r.status === 'renamed')
      const detail = (rows: typeof failed, max = 3): string => {
        const shown = rows.slice(0, max).map((r) => `${r.fieldKey || '(unnamed)'}${r.reason ? ` — ${r.reason}` : ''}`)
        const rest = rows.length - shown.length
        return shown.join('; ') + (rest > 0 ? `; +${rest} more` : '')
      }
      setError(
        `Imported ${n} field${n === 1 ? '' : 's'}` +
          (renamed.length ? `; ${renamed.length} renamed (${detail(renamed)})` : '') +
          (coded ? `; ${coded} picklist field(s) skipped (add a domain after create)` : '') +
          (dupes.length ? `; ${dupes.length} already defined (${detail(dupes)})` : '') +
          (failed.length
            ? `; ${failed.length} field${failed.length === 1 ? '' : 's'} could not be imported — ${detail(failed)}`
            : ''),
      )
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Import failed')
    } finally {
      setImportBusy(false)
      if (importInput.current) importInput.current.value = ''
    }
  }

  function toggleGroup(id: string): void {
    setSelectedGroups((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // Finish — the whole deferred commit: claim the slot, create the draft fields, apply sharing. On any field/
  // sharing failure, roll the slot back so a half-built layer never lingers.
  async function finish(): Promise<void> {
    if (titleMissing) {
      setStep(0)
      setTouched(true)
      return
    }
    if (isTasks) {
      await finishTasks()
      return
    }
    setBusy(true)
    setError(null)
    // A committable ADD A FIELD form is part of the user's intent — commit it now, exactly as if
    // "Add field" were clicked, rather than silently dropping the typed work (B5b 2026-08-11: layers
    // Finished with a filled form landed with zero fields). On failure, return to the Fields step
    // so the form's inline error is visible. draftFields is this render's closure, so the fresh
    // payload is carried explicitly instead of re-read from state.
    let fields = draftFields
    if (fieldFormCanAdd) {
      const added = await fieldFormRef.current?.submit()
      if (!added) {
        setStep(steps.indexOf('Fields'))
        setFieldRefused({})
        setBusy(false)
        return
      }
      if (!fields.some((f) => f.fieldKey === added.fieldKey)) fields = [...fields, added]
    } else if (fieldFormRef.current?.isDirty()) {
      // Typed-but-incomplete field: refuse to Finish past it rather than silently dropping it.
      setStep(steps.indexOf('Fields'))
      setError('The field being added is incomplete — finish it (name, alias, and picklist values if coded), or clear its name and alias to skip it.', true)
      setBusy(false)
      return
    }
    let leftBehind = false // the layer was made, and could not be taken away again after a later failure
    try {
      const created = await createLayer(
        {
          display_name: title.trim(),
          display_color: color,
          working_srid: workingSrid,
          native_storage: nativeStorage && workingSrid !== 4326,
          geom_type: isTable ? 'none' : geometry, // 'none' = a non-spatial table
        },
        accessToken,
      )
      try {
        for (const f of fields) {
          await createCustomField(created.layer_id, f, accessToken)
        }
        if (level !== 'owner' || selectedGroups.size > 0) {
          await setLayerShares(
            created.layer_id,
            { organizationOnly: level === 'org', groups: [...selectedGroups], publicAccess: level === 'public' },
            accessToken,
          )
        }
      } catch (inner) {
        // If the take-away fails too (the same lost connection, likely), the layer is still there.
        await deleteLayer(created.layer_id, accessToken).catch(() => {
          leftBehind = true
        })
        throw inner
      }
      // File-seeded: hand back what the ingest needs. The CRS-step pick doubles as the SOURCE declaration
      // exactly when the file didn't declare one (csv always; a codeless .prj) — decision-add-from-file §3.
      const ingest: SeedIngestContext | undefined = seed
        ? {
            sourceSrid: seed.format === 'csv-data' || seed.detectedSrid === null ? workingSrid : undefined,
            xColumn: seed.format === 'csv-data' && xCol !== '' ? xCol : undefined,
            yColumn: seed.format === 'csv-data' && yCol !== '' ? yCol : undefined,
            timeZone: seed.zonelessTimes?.length ? timeZone : undefined,
          }
        : undefined
      onCreated(created.layer_id, ingest, kind)
      onClose()
    } catch (e) {
      const why = e instanceof ApiError ? e.message : 'Create failed'
      setError(
        leftBehind
          ? `${why} The half-made layer could not be taken away again: look for “${title.trim()}” in the Catalog and delete it there before you try again.`
          : why,
      )
    } finally {
      setBusy(false)
    }
  }

  /** A task layer: one call makes it, with its fields, pick lists and form; a second sets who sees it. */
  async function finishTasks(): Promise<void> {
    setBusy(true)
    setError(null)
    let made: string
    try {
      made = (await createTaskLayer(title.trim(), accessToken)).layer_id
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'The task layer could not be made.')
      setBusy(false)
      return
    }
    try {
      if (level !== 'owner' || selectedGroups.size > 0) {
        await setLayerShares(
          made,
          { organizationOnly: level === 'org', groups: [...selectedGroups], publicAccess: level === 'public' },
          accessToken,
        )
      }
    } catch (e) {
      setMadeTasks(made)
      setError(
        // The server's own sentence, ended once whether or not it came with a full stop.
        `The task layer was made, but its sharing could not be set${e instanceof ApiError ? `: ${e.message.replace(/[.\s]+$/, '')}` : ''}. Only you can see it until you share it from its Manage dialog.`,
      )
      setBusy(false)
      return
    }
    setBusy(false)
    onCreated(made, undefined, 'tasks')
    onClose()
  }


  // A file that declared no usable CRS (shapefile with a codeless .prj, CSV) must get an EXPLICIT
  // pick — the pre-selected WGS-84 default silently voided two county imports (B5, 2026-08-10:
  // state-plane feet read as lon/lat → every row skipped). Gate, don't just warn.
  const crsUndeclared = seed !== null && seed.detectedSrid === null && !crsConfirmed
  // Next locks only ON the Spatial Reference step (the picker lives there — gating earlier steps
  // would deadlock the wizard); Finish is reachable from every step, so it gates unconditionally.
  // Kind asks for nothing but the choice; from Details on, a name is needed to go further.
  const canAdvance = here === 'Kind' || (!titleMissing && !(here === 'Coordinate system' && crsUndeclared))
  // A csv seed must have a distinct coordinate pair before Finish (the ingest can't run without one).
  const csvColsBad = seed?.format === 'csv-data' && (xCol === '' || yCol === '' || xCol === yCol)
  // Columns whose times name no zone: the file cannot say which instant it means, so the wizard asks.
  const zonelessCols = seed?.zonelessTimes ?? []
  const zoneBad = zonelessCols.length > 0 && !isZoneName(timeZone)
  // Seeded geometry is the FILE's geometry — changing it would make the ingest skip every row.
  const geometryLocked = seed !== null && (seed.format === 'csv-data' || seed.geometry !== null)
  // What closing would lose. A wizard opened from a file always holds something: the file that was picked.
  const dirty =
    seed !== null ||
    kind !== initialKind ||
    title.trim() !== (isTasks ? TASKS_NAME : '') ||
    geometry !== 'point' ||
    color !== PALETTE[0] ||
    schemaMode !== 'manual' ||
    crsConfirmed ||
    workingSrid !== 4326 ||
    draftFields.length > 0 ||
    fieldTyped ||
    level !== 'owner' ||
    selectedGroups.size > 0
  const createWords = CREATE[kind]

  /** Next. Leaving Fields with a committable form auto-adds it (what "Add field" does) — Next used to
   *  discard the typed field silently (B5b 2026-08-11). A failed commit stays here so the form's
   *  inline error is visible. */
  async function next(): Promise<void> {
    if (here === 'Fields' && fieldFormCanAdd) {
      const added = await fieldFormRef.current?.submit()
      if (!added) return
    }
    setError(null)
    setStep((n) => n + 1)
  }

  const message = said !== null && (
    <p ref={saidAt} className="sign-form__error" role="alert" tabIndex={-1}>
      {said.text}
    </p>
  )

  // A task layer exists and only its sharing is missing: the steps are over.
  if (madeTasks !== null) {
    return (
      <Wizard
        title="New layer"
        steps={steps}
        step={steps.length}
        onBack={() => {}}
        onNext={() => {}}
        finishLabel={createWords}
        onFinish={() => {}}
        onClose={onClose}
        cancelLabel="Close"
        actions={
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => {
              onCreated(madeTasks, undefined, 'tasks')
              onClose()
            }}
          >
            Open the layer
          </button>
        }
      >
        {message}
      </Wizard>
    )
  }

  return (
    <Wizard
      title={kind === 'table' && pastKind ? 'New table' : 'New layer'}
      steps={steps}
      step={step}
      onBack={() => {
        setError(null)
        setStep((n) => n - 1)
      }}
      onNext={() => void next()}
      canNext={canAdvance}
      finishLabel={createWords}
      busyLabel="Creating…"
      onFinish={() => void finish()}
      canFinish={!titleMissing && !csvColsBad && !crsUndeclared && !zoneBad}
      early={here !== 'Kind'}
      onClose={onClose}
      dirty={dirty}
      busy={busy}
    >
      {/* ───────── Kind ───────── */}
      {here === 'Kind' && (
        <ChoiceCards label="Kind of layer" name="new-layer-kind" choices={KINDS} value={kind} onChange={chooseKind} disabled={busy} />
      )}

      {/* ───────── Details ───────── */}
      {here === 'Details' && (
        <section className="modal__section">
          <label className="sign-form__field">
            <span>Title *</span>
            <input type="text" value={title} maxLength={isTasks ? 120 : undefined} onChange={(e) => setTitle(e.target.value)} onBlur={() => setTouched(true)} autoFocus />
          </label>
          {touched && titleMissing && <p className="modal__field-error">Name is required</p>}

          {isTasks && (
            <>
              <p className="wizard__made">
                A point layer set up for tasks: Task, Status, Assigned to, Due date, Priority, Notes, a Reason when a task is
                declined, the asset a task is for, and the times it was assigned and completed.
              </p>
              {/* In view, not folded: making the layer is what shows these names to everyone signed in. */}
              <Callout tone="info">
                Assigned to lists your organization's people by name and username, a picklist everyone signed in can see; add
                people who join later on the Domains page.
              </Callout>
              <Fold>
                <p>
                  Talus Field shows each person the tasks assigned to them. Share the layer with the crew, with editing on, as
                  you would any layer.
                </p>
              </Fold>
            </>
          )}

          {kind === 'blank' && (
            <label className="sign-form__field">
              <span>Geometry</span>
              <select value={geometry} disabled={geometryLocked} onChange={(e) => setGeometry(e.target.value as WizardGeometry)}>
                {GEOMETRY_OPTIONS.map((g) => (
                  <option key={g.value} value={g.value}>
                    {g.label}
                  </option>
                ))}
              </select>
              {geometryLocked && <span className="modal__muted">From the file — {seed?.format === 'csv-data' ? 'CSV imports are point layers' : 'the import matches this geometry'}.</span>}
            </label>
          )}
          {seed !== null && (
            <p className="modal__muted">
              Seeded from <strong>{seed.fileName}</strong>
              {seed.featureCount !== null ? <> — {seed.featureCount.toLocaleString()} features will be imported after {createWords}.</> : '.'}
            </p>
          )}

          {kind === 'blank' && (
            <div className="sign-form__field">
              <span>Default map color</span>
              <div className="modal__swatches">
                {PALETTE.map((c) => (
                  <button
                    key={c}
                    type="button"
                    className={`modal__swatch${color.toLowerCase() === c.toLowerCase() ? ' is-selected' : ''}`}
                    style={{ background: c }}
                    aria-label={`Color ${c}`}
                    aria-pressed={color.toLowerCase() === c.toLowerCase()}
                    onClick={() => setColor(c)}
                  />
                ))}
              </div>
              {/* The six swatches and the hex box are always in view; the large picker takes half the
                  step, so it opens only when asked for. */}
              <div className="wizard__colorpicker-hex">
                <span className="wizard__color-dot" style={{ background: color }} />
                <HexColorInput color={color} onChange={setColor} prefixed aria-label="Hex color" />
                <button type="button" className="btn btn--sm" aria-expanded={customColor} onClick={() => setCustomColor((v) => !v)}>
                  Custom colour
                </button>
              </div>
              {customColor && (
                <div className="wizard__colorpicker">
                  <HexColorPicker color={color} onChange={setColor} />
                </div>
              )}
            </div>
          )}

          {!isTasks && (
            <div className="sign-form__field">
              <span>Schema</span>
              <div className="wizard__toggle" role="tablist">
                <button
                  type="button"
                  role="tab"
                  aria-selected={schemaMode === 'manual'}
                  className={`wizard__toggle-btn${schemaMode === 'manual' ? ' is-active' : ''}`}
                  onClick={() => setSchemaMode('manual')}
                >
                  Define fields manually
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={schemaMode === 'import'}
                  className={`wizard__toggle-btn${schemaMode === 'import' ? ' is-active' : ''}`}
                  onClick={() => setSchemaMode('import')}
                >
                  Import a schema
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {/* ───────── Coordinate system (skipped for a table and a task layer) ───────── */}
      {here === 'Coordinate system' && (
        <section className="modal__section">
          <p className="modal__muted">The coordinate system for this layer’s data.</p>
          {seed !== null && seed.format === 'csv-data' && (
            <div className="sign-form__field">
              <span>Coordinate columns</span>
              <p className="modal__muted" style={{ margin: 0 }}>
                Which CSV columns hold the coordinates — pick the CRS they’re in below.
              </p>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <label style={{ flex: 1 }}>
                  <span className="modal__muted">X / longitude</span>
                  <select value={xCol} onChange={(e) => setXCol(e.target.value)}>
                    <option value="">— pick —</option>
                    {(seed.columns ?? []).map((c) => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </label>
                <label style={{ flex: 1 }}>
                  <span className="modal__muted">Y / latitude</span>
                  <select value={yCol} onChange={(e) => setYCol(e.target.value)}>
                    <option value="">— pick —</option>
                    {(seed.columns ?? []).map((c) => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </label>
              </div>
              {csvColsBad && <p className="modal__field-error">Pick two different columns for X and Y.</p>}
            </div>
          )}
          {/* Shown for CSV too (it used to be suppressed there): a CSV never declares a CRS, so the user
              saw a pre-selected "WGS 84" and a dead Next with NO stated reason (found live 2026-08-13). */}
          {crsUndeclared && (
            <p className="modal__field-error">
              {seed?.format === 'csv-data'
                ? 'A CSV carries no coordinate system — choose the one its X/Y values are in.'
                : 'The file didn’t declare a usable coordinate system (no EPSG code) — pick the one its coordinates are in.'}{' '}
              Click it in the list below to confirm, even if it already looks highlighted.
            </p>
          )}
          <p>
            Selected:{' '}
            {crsUndeclared ? (
              <span className="modal__muted">— not chosen yet —</span>
            ) : (
              <>
                <strong>{sridName}</strong> <span className="modal__muted">(EPSG:{workingSrid})</span>
              </>
            )}
          </p>
          <input
            type="text"
            placeholder="Search by name or EPSG code (e.g. State Plane, 3857)"
            value={crsQuery}
            onChange={(e) => runCrsSearch(e.target.value)}
          />
          <ul className="wizard__crs-list">
            {crsResults.map((r) => (
              <li key={r.srid}>
                <label className={r.srid === workingSrid && !crsUndeclared ? 'is-selected' : ''}>
                  <input
                    type="radio"
                    name="crs"
                    // Nothing reads as chosen until the user actually chooses: a pre-selected default that
                    // LOOKS picked but doesn't satisfy the gate is the dead end itself.
                    checked={r.srid === workingSrid && !crsUndeclared}
                    onChange={() => {
                      setWorkingSrid(r.srid)
                      setSridName(r.name)
                      setCrsConfirmed(true)
                      if (r.srid === 4326) setNativeStorage(false) // native is meaningless in 4326
                    }}
                    // onChange does NOT fire when the ALREADY-CHECKED radio is clicked — so an undeclared
                    // file, which pre-selects WGS 84, could never be confirmed and Next stayed dead until
                    // the user detoured through a wrong CRS and back (found 2026-08-13). onClick fires on
                    // every click, so re-picking the pre-selected default counts as the explicit choice.
                    onClick={() => setCrsConfirmed(true)}
                  />{' '}
                  {r.name} <span className="modal__muted">(EPSG:{r.srid})</span>
                </label>
              </li>
            ))}
            {crsResults.length === 0 && <li className="modal__muted">No matches.</li>}
          </ul>
          {workingSrid !== 4326 && (
            <label className="sign-form__field" style={{ flexDirection: 'row', alignItems: 'center', gap: '0.5rem', marginTop: '0.75rem' }}>
              <input type="checkbox" checked={nativeStorage} onChange={(e) => setNativeStorage(e.target.checked)} />
              <span>
                <strong>Advanced — keep the layer in this coordinate system</strong>{' '}
                <span
                  className="modal__muted"
                  title="Keeps survey or high-accuracy coordinates exactly as surveyed, with no datum conversion. Left off, the layer is stored in WGS 84; the map looks the same either way."
                >
                  For survey-grade data. Most users leave this off.
                </span>
              </span>
            </label>
          )}
        </section>
      )}

      {/* ───────── Fields (draft) ─────────
          Hidden, not unmounted, off-step: unmounting destroyed the ADD A FIELD form's typed
          state on Next/Back (B5b 2026-08-11 — picklist values vanished), and the mounted ref
          is what lets Next/Finish auto-commit a filled form from any step. A task layer has no
          such step (its fields are the template's), but the part stays on the page for it too,
          hidden: the kind can be changed back, and a field typed before must still be there. */}
      {(
        <div style={{ display: here === 'Fields' && !isTasks ? undefined : 'none' }} onChange={() => setFieldTyped(true)}>
          {zonelessCols.length > 0 && (
            <section className="modal__section">
              <TimeZoneChoice columns={zonelessCols} value={timeZone} onChange={setTimeZone} browserZone={browserTimeZone()} disabled={busy} />
            </section>
          )}
          <section className="modal__section">
            <div className="cf-fields__head">
              <h3 className="modal__section-title">Fields</h3>
              {schemaMode === 'import' && (
                <div className="cf-fields__head-actions">
                  <input
                    ref={importInput}
                    type="file"
                    accept=".csv,.gpkg,.xml"
                    style={{ display: 'none' }}
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      if (f) void onImportFile(f)
                    }}
                  />
                  <button type="button" className="btn btn--xs" disabled={importBusy} onClick={() => importInput.current?.click()}>
                    {importBusy ? 'Importing…' : 'Import schema file'}
                  </button>
                </div>
              )}
            </div>
            {!isTable && (
              <div style={{ marginBottom: '0.75rem' }}>
                <label className="sign-form__field" style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'flex-start', gap: '0.5rem' }}>
                  {/* width:auto — the form CSS stretches inputs to 100%, which shoves the label text away. */}
                  <input type="checkbox" checked={gnssChecked} onChange={(e) => toggleGnssBundle(e.target.checked)} style={{ width: 'auto', margin: 0 }} />
                  <strong>Add GNSS metadata fields</strong>
                </label>
                <Fold label="More info">
                  <p className="modal__muted">
                    Accuracy, fix type, satellites, DOPs, receiver — the per-feature provenance/QA
                    set a field app (QField today, Talus Field later) fills at capture. They’re
                    ordinary fields: remove any you don’t want; never required; they sort after
                    your own fields.
                  </p>
                </Fold>
              </div>
            )}
            {draftFields.length === 0 ? (
              <p className="modal__muted">
                {schemaMode === 'import'
                  ? 'No fields yet — add them below or import a schema file. (csv, gpkg, or ESRI XML)'
                  : 'No fields yet — add them below.'}
              </p>
            ) : (
              <ul className="cf-fieldlist">
                {draftFields.map((f, i) => (
                  <li key={f.fieldKey} className="cf-field">
                    <div className="cf-field__row">
                      <div className="cf-field__info">
                        <strong>{f.label}</strong>
                        <div className="modal__muted">
                          <code>{f.fieldKey}</code> · {fieldTypeLabel(f)}
                          {f.required ? ' · required' : ''}
                        </div>
                      </div>
                      <div className="cf-field__actions">
                        <button
                          type="button"
                          className="btn btn--xs"
                          onClick={() => setDraftFields((prev) => prev.filter((_, idx) => idx !== i))}
                        >
                          Remove
                        </button>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {/* About the form that follows, so before it: from here the next Tab is the field's name. */}
            {said?.ofNewField && message}
          </section>

          <AddFieldForm
            ref={fieldFormRef}
            hideSubmit
            onCanAddChange={setFieldFormCanAdd}
            domains={domains}
            accessToken={accessToken}
            busy={false}
            submitLabel="Add field"
            nextSortOrder={(draftFields.length + 1) * 10}
            onDomainsChanged={refreshDomains}
            onSubmit={(payload) => {
              addDraftFields([payload])
              setSaid((now) => (now?.ofNewField ? null : now)) // it is no longer incomplete
            }}
          />
          {/* The form's own button is the filled one its other home needs. Here the filled button is
              Next, so the wizard draws this one, plain, under the form it submits. */}
          <div className="sign-form__actions">
            <button
              type="button"
              className="btn btn--sm"
              onClick={() => void fieldFormRef.current?.submit()}
              disabled={busy || !fieldFormCanAdd}
            >
              Add field
            </button>
          </div>
        </div>
      )}

      {/* ───────── Sharing (draft) ───────── */}
      {here === 'Sharing' && (
        <section className="modal__section">
          <SharingSection
            itemNoun={isTable ? 'table' : 'layer'}
            groups={groups}
            level={level}
            onLevelChange={setLevel}
            selected={selectedGroups}
            onToggleGroup={toggleGroup}
            publicEnabled={publicEnabled}
            mayTogglePublic={mayTogglePublic}
          />
        </section>
      )}

      {!said?.ofNewField && message}
    </Wizard>
  )
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const res = reader.result as string
      resolve(res.includes(',') ? res.slice(res.indexOf(',') + 1) : res)
    }
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}
