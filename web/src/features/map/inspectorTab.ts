import type { InspectorTab } from './LayerInspector'

/**
 * The tab of the map's inspector to show for the layer now chosen.
 *
 * The person's own choice of tab stands from one layer to the next, except where the layer chosen has no
 * such tab for them, when the nearest one that it does have is shown: a layer they do not manage has
 * neither Style nor Form, and gets Filter; a layer they manage that has no form of its own (a view) gets
 * Style. Shown, not chosen: going back to a layer that has the tab shows it again.
 */
export function shownTab(chosen: InspectorTab, layer: { canManage: boolean; canForm: boolean } | null): InspectorTab {
  if (layer === null) return chosen
  if ((chosen === 'style' || chosen === 'form') && !layer.canManage) return 'filter'
  if (chosen === 'form' && !layer.canForm) return 'style'
  return chosen
}
