import type { ExpressionSpecification } from 'maplibre-gl'

import type { Renderer } from '@/lib/api'

// Below any number a record can hold: where a text that is not a number is sent, and the edge it falls
// short of. Both are needed, because the first range may have no lower end.
const NOT_A_NUMBER = -1e308
const NO_LOWER_END = -1e307

/**
 * A `step` that picks one output per number range, or `otherwise` for a record that has no number and
 * for one below a first range with a start. `outputs` are in the order of `renderer.breaks`.
 *
 * Tiles carry the number either as a number or as text, so it is converted here. The blank test comes
 * first because the conversion turns a blank into 0, which would colour every blank record as a real
 * zero. A number exactly on an edge takes the range above it (`step`'s own rule).
 */
export function rangeStep(renderer: Renderer, outputs: string[], otherwise: string): ExpressionSpecification {
  const value = ['get', renderer.field]
  const step: unknown[] = ['step', ['to-number', value, NOT_A_NUMBER], otherwise]
  ;(renderer.breaks ?? []).forEach((b, i) => step.push(b.min ?? NO_LOWER_END, outputs[i]))
  return ['case', ['==', ['to-string', value], ''], otherwise, step] as unknown as ExpressionSpecification
}

/**
 * Resolve a layer's renderer into a MapLibre color value for circle-color / fill-color /
 * line-color (Talus 13). Resolution order is the caller's: pass the renderer if present,
 * else the single-symbol/LayerDef fallback color.
 *
 *  - null renderer            -> the flat fallback color (single-symbol from displayColor,
 *                               or the static LayerDef constant).
 *  - { type: 'simple' }       -> its one symbol color.
 *  - { type: 'uniqueValue' }  -> a `match` on the categorizing field. The field is read
 *                               through `to-string` so a boolean/date tile value matches the
 *                               string stop values uniformly, and a missing/null value
 *                               (coerced to '') falls through to the default («No value»)
 *                               color — never an error.
 *  - { type: 'classBreaks' }  -> a `step` over the ranges of a numeric field (rangeStep).
 */
export function resolveColor(
  renderer: Renderer | null | undefined,
  fallback: string,
): string | ExpressionSpecification {
  if (!renderer) return fallback
  if (renderer.type === 'simple') return renderer.symbol?.color ?? fallback

  const defaultColor = renderer.default?.color ?? fallback
  if (renderer.type === 'classBreaks') {
    const breaks = renderer.breaks ?? []
    if (!renderer.field || breaks.length === 0) return fallback
    return rangeStep(renderer, breaks.map((b) => b.color), defaultColor)
  }

  const stops = renderer.stops ?? []
  if (!renderer.field || stops.length === 0) return fallback

  // ['match', ['to-string', ['get', field]], v1, c1, v2, c2, ..., defaultColor]
  const match: unknown[] = ['match', ['to-string', ['get', renderer.field]]]
  for (const s of stops) match.push(s.value, s.color)
  match.push(defaultColor)
  return match as unknown as ExpressionSpecification
}

/** The field a layer's colours are read from, or null when its style reads none. A hosted layer's
 *  ordinary tiles carry only shape and id, so whoever draws the layer must ask the tiles for this
 *  field, or every feature takes the style's default colour. */
export function rendererTileField(r: Renderer | null | undefined): string | null {
  const classes = r?.type === 'uniqueValue' ? r.stops : r?.type === 'classBreaks' ? r.breaks : null
  return r?.field && classes?.length ? r.field : null
}

/** Did the tile door refuse a layer's tiles because its styled field is gone? A field can be retired
 *  after a style was saved on it, and the door then answers 422 for every tile: the layer would vanish
 *  from the map without a word. The caller asks again without the field, and the layer is drawn in its
 *  default colour. The answer names the field, so a filter or a label on a retired field (the same
 *  status) is not taken for this. */
export async function styleFieldWasRefused(error: unknown, field: string | null): Promise<boolean> {
  const e = error as { status?: number; body?: Blob } | undefined
  if (!field || e?.status !== 422 || !e.body) return false
  try {
    return (await e.body.text()).includes(`unknown field '${field}'`)
  } catch {
    return false
  }
}

/**
 * c7 (decision-line-polygon-layers.md §8) — LAYER-WIDE geometry style, read off the renderer with the map's
 * existing hardcoded values as fallbacks. Unlike color these don't vary by category, so they're plain scalars
 * (no `match` expression). The map (registerLayerOnMap / handleRendererSaved) and the legend share these so
 * they never drift. `lineWidth` falls back to the zoom-ramp the line layer shipped with (preserves today's look
 * when no width is set); a flat user width overrides it.
 */
export const DEFAULT_LINE_WIDTH: ExpressionSpecification = [
  'interpolate', ['linear'], ['zoom'], 10, 1, 14, 2, 17, 4,
]

export function lineWidthOf(
  r: Renderer | null | undefined,
  fallback: number | ExpressionSpecification = DEFAULT_LINE_WIDTH,
): number | ExpressionSpecification {
  return r?.lineWidth ?? fallback
}

/** MapLibre `line-dasharray`, or undefined for a solid line (so the caller omits / clears the property). */
export function lineDashOf(r: Renderer | null | undefined): number[] | undefined {
  return r?.lineDash && r.lineDash.length ? r.lineDash : undefined
}

export function fillOpacityOf(r: Renderer | null | undefined, fallback: number): number {
  return r?.fillOpacity ?? fallback
}

export function outlineColorOf(
  r: Renderer | null | undefined,
  fallback: string | ExpressionSpecification,
): string | ExpressionSpecification {
  return r?.outlineColor ?? fallback
}

export function outlineWidthOf(r: Renderer | null | undefined, fallback: number): number {
  return r?.outlineWidth ?? fallback
}

/** The point radius ramp every data circle layer shipped with — kept as the fallback so a layer with
 *  no explicit size looks exactly as it did before point-size existed. */
export const DEFAULT_POINT_RADIUS: ExpressionSpecification = [
  'interpolate', ['linear'], ['zoom'], 10, 1.5, 13, 3, 17, 7,
]

/** MapLibre `circle-radius` for a point layer. `pointSize` is a DIAMETER in px (the ArcGIS/QGIS
 *  meaning of "size"), so it is halved here — this is the ONLY place that conversion happens. A flat
 *  user size overrides the zoom ramp, exactly as `lineWidth` overrides `DEFAULT_LINE_WIDTH`. */
export function pointRadiusOf(
  r: Renderer | null | undefined,
  fallback: number | ExpressionSpecification = DEFAULT_POINT_RADIUS,
): number | ExpressionSpecification {
  const size = r?.pointSize
  return size != null ? size / 2 : fallback
}
