/** The four boxes of the table's extent filter, as typed. */
export interface ExtentBoxes {
  lonMin: string
  latMin: string
  lonMax: string
  latMax: string
}

/**
 * The extent to ask the server for, once the boxes hold a whole one; until then nothing, so the table is
 * not asked for an extent that is still being typed ("25" on the way to "25.3" is south of 25.1). `hint`
 * says what is wrong with four filled boxes that are not an extent: it must not look as if it had been
 * applied.
 */
export function extentOf(b: ExtentBoxes): { bbox?: string; hint?: string } {
  const typed = [b.lonMin, b.latMin, b.lonMax, b.latMax].map((v) => v.trim())
  if (typed.some((v) => v === '')) return {}
  const [lonMin, latMin, lonMax, latMax] = typed.map(Number)
  if (![lonMin, latMin, lonMax, latMax].every(Number.isFinite)) return { hint: 'Each box needs a number.' }
  if (lonMin >= lonMax || latMin >= latMax) {
    return { hint: 'Not applied yet: each minimum must be smaller than its maximum.' }
  }
  return { bbox: [lonMin, latMin, lonMax, latMax].join(',') }
}
