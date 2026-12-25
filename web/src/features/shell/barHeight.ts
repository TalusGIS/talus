/**
 * Tells the page how tall the top bar is, as the custom property `--navbar-height` on the document's root,
 * for as long as the bar is drawn. Call what comes back when the bar goes.
 *
 * The bar is one row in a wide window and two or more in a narrow one, and how many depends on what the
 * person has in it: their tabs, a long name. What is placed under the bar (a panel fixed to the side of the
 * window, a page that fills the room the bar leaves) reads this height in place of one written down for a
 * single row, so it stands clear of the bar whatever the bar's height is. Each rule that reads it keeps the
 * written height as its fallback, for a page with no bar.
 */
export function followBarHeight(
  bar: Pick<HTMLElement, 'getBoundingClientRect'>,
  root: Pick<HTMLElement, 'style'> | undefined = typeof document === 'undefined' ? undefined : document.documentElement,
): () => void {
  // Outside a browser there is nothing to measure and nowhere to say it.
  if (!root?.style || typeof bar.getBoundingClientRect !== 'function') return () => {}
  const tell = (): void => root.style.setProperty('--navbar-height', `${bar.getBoundingClientRect().height}px`)
  tell()
  if (typeof ResizeObserver === 'undefined') return () => root.style.removeProperty('--navbar-height')
  const watch = new ResizeObserver(tell)
  watch.observe(bar as Element)
  return () => {
    watch.disconnect()
    root.style.removeProperty('--navbar-height')
  }
}
