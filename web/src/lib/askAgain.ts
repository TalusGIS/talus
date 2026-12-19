/** Seconds between one failure and the next try; the last is kept up for as long as it takes. */
export const WAITS_S = [5, 10, 20, 60] as const

/**
 * Asks, and after a failure goes on asking until there is an answer. For something a page needs once, and which
 * would otherwise stay missing until the page is reloaded: a server that is just starting answers the page's own
 * files before it answers this. `failed` is called after each try that brought nothing, so that the page can go on
 * without it meanwhile. Returns what stops it.
 */
export function askAgain<T>(ask: () => Promise<T>, answered: (answer: T) => void, failed: () => void): () => void {
  let stopped = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let tries = 0
  function go(): void {
    ask().then(
      (answer) => {
        if (!stopped) answered(answer)
      },
      () => {
        if (stopped) return
        timer = setTimeout(go, WAITS_S[Math.min(tries++, WAITS_S.length - 1)] * 1000)
        failed()
      },
    )
  }
  go()
  return () => {
    stopped = true
    clearTimeout(timer)
  }
}
