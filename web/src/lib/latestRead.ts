/**
 * Puts the reads of one list in order.
 *
 * A screen reads its list again each time the sign-in renews, and after a change. Two reads can be out
 * at the same time and answer the other way round, and a change made on the screen can be overtaken by
 * a read that began before it: a deleted row came back, a new one left the list. So only the read begun
 * last counts, whether it succeeds or fails.
 */
export class LatestRead {
  private newest = 0
  private answered = 0

  /** Call as a read begins, and call what it returns once when it has answered: does that answer count? */
  begin(): () => boolean {
    const mine = ++this.newest
    return () => {
      if (mine !== this.newest) return false
      this.answered = mine
      return true
    }
  }

  /** The answer that counts is still awaited. A change made here meanwhile means: read once more. */
  get waiting(): boolean {
    return this.answered !== this.newest
  }
}
