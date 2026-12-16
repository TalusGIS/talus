// When a hosted layer's tile address may change.
//
// Changing a layer's style or labels makes MapLibre pause the layer's source until its next draw, and a
// tile address set during that pause is forgotten: the source keeps its old tiles, which lack the field
// the new colours or labels read, until somebody moves the map. So the new address is set after the
// next draw, when the pause is over. Kept apart from the map component so it can be tested with a
// stand-in map.

/** What this needs of a MapLibre map. */
export interface DrawnMap {
  once(type: 'render', listener: () => void): unknown
  triggerRepaint(): void
}

/** Run `apply` (which sets a source's tile address) after the map's next draw, and ask for that draw. */
export function afterNextDraw(map: DrawnMap, apply: () => void): void {
  map.once('render', apply)
  map.triggerRepaint()
}
