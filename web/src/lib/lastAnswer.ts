/**
 * Whether what a screen shows may stay when reading it again fails.
 *
 * Screens read again each time the sign-in renews, every few minutes, and one lost read used to take a figure,
 * a table or a page away. It may stay only if it answered the SAME question (the same layer, fields and filters:
 * an old figure under new filters is a wrong figure), and only if nobody answered this time. When the server
 * answers and refuses, the person may no longer see it.
 *
 * A 401 and a 429 are not such a refusal. A 401 is about the sign-in sent along, not about what was asked for: it has
 * run out, as after an upgrade until the sign-in service is back, or the person has been switched off. Which of the two
 * it is comes out at its next renewal, minutes away: that goes through, or the session is over. A 429 says that too
 * much was asked at once. What is shown stays meanwhile. That leaves nobody's figures up for others: when the session is
 * over, when the person signs out, and when somebody else signs in, App takes every page off the screen (App.test.ts).
 */
export function lastAnswerStands(error: unknown, asked: string, answered: string | null): boolean {
  if (asked !== answered) return false
  const status = (error as { status?: unknown } | null)?.status
  return typeof status !== 'number' || status >= 500 || status === 401 || status === 429
}
