/**
 * A server fault's error code: the first 8 characters of the api's request id, which every log record
 * of that request carries. A person pastes it into the Helper; an administrator finds the request in
 * the log by it. Only on a 5xx: a 4xx is about what was sent, and its reason says what to change.
 */
export function errorCode(status: number, requestId: string | null): string | null {
  return status >= 500 && requestId ? requestId.slice(0, 8) : null
}

/** `text` with the fault's error code after it, when the answer is a server fault that carries one. */
export function withErrorCode(res: { status: number; headers: { get(name: string): string | null } }, text: string): string {
  const code = errorCode(res.status, res.headers.get('x-request-id'))
  return code ? `${text} (error code ${code})` : text
}

/** The error code at the end of a message, where withErrorCode put it; null when the message carries none. */
export function codeIn(message: string): string | null {
  return /\(error code (.{1,8})\)$/.exec(message)?.[1] ?? null
}

/**
 * For a screen that shows its own sentence and the status in place of the server's words: "HTTP 404", or
 * "HTTP 500, error code 1a2b3c4d" when the fault carries a code, so the code is not lost with the words. Only a
 * server fault carries one, as errorCode decides.
 */
export function httpNote(err: { status: number; message: string }): string {
  const code = err.status >= 500 ? codeIn(err.message) : null
  return code ? `HTTP ${err.status}, error code ${code}` : `HTTP ${err.status}`
}
