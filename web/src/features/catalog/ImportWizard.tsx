import { FileSpreadsheet, FileUp, Link, Map as MapIcon, MapPin } from 'lucide-react'
import { useState } from 'react'

import ChoiceCards, { type Choice } from '@/components/ChoiceCards'
import Wizard from '@/components/Wizard'

import { useWebMapFlow } from './ArcgisWebMapFlow'
import { useGeocodeFlow } from './BatchGeocodeFlow'
import { useImportDataFlow } from './ImportDataFlow'
import { ADDRESSES_SOURCE, type ImportFlow } from './importFlow'
import { useXlsformFlow } from './XlsformFlow'

/** What can be brought in. */
export type ImportSource = 'file' | 'url' | 'webmap' | 'xlsform' | 'addresses'

const SOURCES: Choice<ImportSource>[] = [
  { value: 'file', title: 'A file', detail: 'Shapefile (.zip), GeoPackage, GeoJSON, KML/KMZ or CSV, up to 2 GB.', icon: <FileUp size={18} aria-hidden="true" /> },
  { value: 'url', title: 'A web address', detail: 'A public ArcGIS feature layer or GeoJSON address.', icon: <Link size={18} aria-hidden="true" /> },
  { value: 'webmap', title: 'An ArcGIS web map', detail: 'A public web map’s address, or its JSON file. Makes a map.', icon: <MapIcon size={18} aria-hidden="true" /> },
  { value: 'xlsform', title: 'An XLSForm', detail: 'An XLSForm (.xlsx). Makes a layer and its form.', icon: <FileSpreadsheet size={18} aria-hidden="true" /> },
  { value: 'addresses', title: ADDRESSES_SOURCE, detail: 'A file or a table of addresses, turned into points through a locator.', icon: <MapPin size={18} aria-hidden="true" /> },
]

interface ImportWizardProps {
  onClose: () => void
  /** A layer was made or added to: the Catalog reads its list again. */
  onImported: (layerId: string) => void
  /** The layers the person could add features to (the server checks again). */
  appendTargets: { id: string; name: string }[]
  accessToken: string
  /** The source chosen when it opens. */
  initialSource?: ImportSource
  /** Open past the question of source: for a caller that already named it. Back still reaches it. */
  pastSource?: boolean
  /** Something was made and the person asked to open it. */
  onOpenLayer: (layerId: string) => void
  onOpenMap: (mapId: string) => void
}

/**
 * Import: one wizard for everything that is brought into Talus from outside. Its first step asks
 * what is being brought in; the steps after it are that source's own.
 *
 * Drawn only while open, so each opening starts from nothing.
 */
export default function ImportWizard({ open, ...rest }: { open: boolean } & ImportWizardProps) {
  return open ? <ImportWizardOpen {...rest} /> : null
}

/** The wizard itself, from the moment it opens to the moment it closes. */
export function ImportWizardOpen({ initialSource = 'file', pastSource = false, onOpenLayer, onOpenMap, ...shared }: ImportWizardProps) {
  const [source, setSource] = useState<ImportSource>(initialSource)
  const [atSource, setAtSource] = useState(!pastSource)
  const { accessToken, onClose } = shared

  // Every source is kept for as long as the wizard is open, whichever one is showing, so what was
  // entered for one is still there after a look at another. A file and a web address are one source
  // with two first steps: they share their target and their options.
  const addresses = useGeocodeFlow({ token: accessToken, active: source === 'addresses' && !atSource, onClose, onOpenLayer })
  const data = useImportDataFlow({
    source: source === 'url' ? 'url' : 'file',
    ...shared,
    // A file of addresses with no coordinates was refused, and the person asked to geocode it
    // instead: the same file goes to the list-of-addresses source, which starts on its locator.
    onGeocodeInstead: (file) => {
      addresses.takeFile(file)
      setSource('addresses')
      setAtSource(false)
    },
  })
  const webmap = useWebMapFlow({ accessToken, onClose, onOpenMap })
  const xlsform = useXlsformFlow({ accessToken, onClose, onOpenLayer })
  const flows: Record<ImportSource, ImportFlow> = { file: data, url: data, webmap, xlsform, addresses }
  const flow = flows[source]

  const over = flow.step >= flow.steps.length
  return (
    <Wizard
      title="Import"
      className="import-dlg"
      size={atSource ? 'md' : (flow.size ?? 'md')}
      steps={['Source', ...flow.steps]}
      step={atSource ? 0 : flow.step + 1}
      onBack={() => (flow.step === 0 ? setAtSource(true) : flow.back())}
      onNext={() => (atSource ? setAtSource(false) : flow.next())}
      canNext={atSource || flow.canNext}
      nextLabel={atSource ? undefined : flow.nextLabel}
      finishLabel={flow.finishLabel}
      busyLabel={flow.busyLabel}
      onFinish={flow.finish}
      canFinish={flow.canFinish}
      extra={atSource ? undefined : flow.extra}
      actions={flow.actions}
      cancelLabel={flow.cancelLabel}
      onClose={flow.close}
      // Closing would lose what any source holds, not only the one that is showing. A source other than
      // the one it opened on is a choice made here too, unless that source is already at its work
      // (a file on its way goes on whatever is answered, so there is nothing to ask about). Once the source
      // that is showing has done its work, nothing is asked: what was wanted here is made, and a file of
      // addresses handed on to be geocoded is still held by the source it came from.
      dirty={!over && (data.dirty || webmap.dirty || xlsform.dirty || addresses.dirty || (!flow.busy && source !== initialSource))}
      busy={flow.busy}
      locked={flow.locked}
    >
      {atSource ? (
        <ChoiceCards label="What to import" name="import-source" choices={SOURCES} value={source} onChange={setSource} />
      ) : (
        flow.body
      )}
    </Wizard>
  )
}
