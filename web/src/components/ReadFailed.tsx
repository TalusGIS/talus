/**
 * Says that something a screen reads from the server could not be read, and offers to try again.
 *
 * The signed-in screens read their lists again each time the sign-in renews, every few minutes. Such a
 * read can fail while a person is half way through a form on the same screen, so a failure never takes
 * the place of what is already there: show this above it, with `stale`. Only when nothing has been read
 * yet does it stand in place of the content.
 */
export default function ReadFailed({
  what,
  why,
  stale = false,
  onRetry,
}: {
  /** The start of the sentence: "This list", "The groups". */
  what: string
  /** From readFault. */
  why: string
  /** True when what was read before is still on the screen. */
  stale?: boolean
  onRetry: () => void
}) {
  return (
    <div className="catalog__notice" role="status">
      <span>
        {what} could not be {stale ? 'refreshed' : 'loaded'}: {why}.{stale && ' What is shown may be out of date.'}
      </span>
      <button type="button" className="btn btn--sm" onClick={onRetry}>Try again</button>
    </div>
  )
}
