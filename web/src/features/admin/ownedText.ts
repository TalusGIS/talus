// How what a person owns is said on the Users page. Items first and groups apart from them, since handing over a
// group does one thing more: it brings the new owner into the group.

import { listed, picklistRenamed, reportCannotRun } from '@/features/catalog/handedOver'
import type { OwnedContent, OwnedKinds, ReassignResult } from '@/lib/api'

const some = (n: number, one: string, many = `${one}s`): string[] => (n > 0 ? [`${n} ${n === 1 ? one : many}`] : [])

const items = (c: OwnedKinds): string[] => [
  ...some(c.maps, 'map'),
  ...some(c.layers, 'layer'),
  ...some(c.rasters, 'raster'),
  ...some(c.field_projects, 'field project'),
  ...some(c.picklists, 'picklist'),
  ...some(c.dashboards, 'dashboard'),
  ...some(c.stories, 'story', 'stories'),
  ...some(c.reports, 'report'),
]

/** "2 maps and 1 raster"; empty when there is none. */
export const ownedItems = (c: OwnedKinds): string => listed(items(c))

/** "2 maps, 1 raster and 3 groups"; empty when there is nothing. */
export const ownedAll = (c: OwnedKinds): string => listed([...items(c), ...some(c.groups, 'group')])

export const movedKinds = (r: ReassignResult): OwnedKinds => ({
  maps: r.moved_maps.length,
  layers: r.moved_layers.length,
  rasters: r.moved_rasters.length,
  field_projects: r.moved_field_projects.length,
  picklists: r.moved_picklists.length,
  dashboards: r.moved_dashboards.length,
  stories: r.moved_stories.length,
  reports: r.moved_reports.length,
  groups: r.moved_groups.length,
})

/** What a transfer leaves for somebody to do or to know, one sentence or two for each. */
export function leftToDo(r: ReassignResult): string[] {
  return [
    ...r.blocked_reports.flatMap(reportCannotRun),
    ...r.projects_to_remake.map(
      (p) =>
        (p.signs_in_as === null
          ? `The field project “${p.title}” can no longer connect its crews. `
          : `The field project “${p.title}” connects its crews as ${p.signs_in_as}, ` +
            `${p.still_works ? 'so it stops working when that account is disabled' : 'which no longer works'}. `) +
        'Generate a new one from its map and send crews the new file.',
    ),
    ...r.renamed_picklists.map((p) => picklistRenamed('picklist', p.old, p.new)),
  ]
}

/** What disabling the account stops at once; empty when nothing does. */
export function stopsWithAccount(c: OwnedContent): string {
  const [crews, reports] = [c.crew_projects, c.scheduled_reports]
  const said = [
    ...(crews > 0 ? [`the crews of ${some(crews, 'field project')[0]} lose their connection`] : []),
    ...(reports > 0 ? [`${some(reports, 'scheduled report')[0]} ${reports === 1 ? 'pauses' : 'pause'}`] : []),
  ]
  return said.length > 0 ? `When the account is disabled, ${said.join(', and ')}.` : ''
}
