import assert from 'node:assert/strict'
import { test } from 'node:test'

import { codeIn, errorCode, httpNote, withErrorCode } from './errorCode.ts'

const ID = '1a2b3c4d-0000-4000-8000-00000000f417'
const answer = (status: number, id: string | null) =>
  ({ status, headers: new Headers(id === null ? {} : { 'X-Request-ID': id }) })

test('a server fault gives the first eight characters of its request id', () => {
  assert.equal(errorCode(500, ID), '1a2b3c4d')
  assert.equal(errorCode(503, ID), '1a2b3c4d')
})

test('a refusal (4xx) gives no code: its reason says what to change', () => {
  assert.equal(errorCode(404, ID), null)
  assert.equal(errorCode(422, ID), null)
})

test('an answer with no request id gives no code', () => {
  assert.equal(errorCode(500, null), null)
  assert.equal(errorCode(500, ''), null)
})

test('the code follows the text, as the Helper reads it', () => {
  assert.equal(withErrorCode(answer(500, ID), 'Something went wrong on the server'),
    'Something went wrong on the server (error code 1a2b3c4d)')
  assert.equal(withErrorCode(answer(400, ID), 'Name is required'), 'Name is required')
  assert.equal(withErrorCode(answer(502, null), 'HTTP 502'), 'HTTP 502')
})

test('the code is read back from the end of a message that carries one', () => {
  const carried = withErrorCode(answer(500, ID), 'Something went wrong on the server')
  assert.equal(codeIn(carried), '1a2b3c4d')
  assert.equal(codeIn('Name is required'), null)
  assert.equal(codeIn(''), null)
  // only where withErrorCode puts it: at the very end
  assert.equal(codeIn('(error code 1a2b3c4d) was in the words'), null)
  // a request id set by a proxy in front of the api is answered as it came, whatever its characters
  assert.equal(codeIn(withErrorCode(answer(502, 'ab_c.d+ef-0099'), 'HTTP 502')), 'ab_c.d+e')
  assert.equal(codeIn(withErrorCode(answer(502, 'a (b) c-0099'), 'HTTP 502')), 'a (b) c-')
  assert.equal(codeIn(withErrorCode(answer(502, 'short'), 'HTTP 502')), 'short')
  // words that already hold the phrase: the code is the last one, not everything after the first
  assert.equal(codeIn(withErrorCode(answer(500, ID), 'Bad (error code xyz) here')), '1a2b3c4d')
})

test('a screen that shows the status keeps the code a fault carries', () => {
  const fault = { status: 500, message: withErrorCode(answer(500, ID), 'Something went wrong on the server') }
  assert.equal(httpNote(fault), 'HTTP 500, error code 1a2b3c4d')
  assert.equal(httpNote({ status: 404, message: 'Not found' }), 'HTTP 404')
  assert.equal(httpNote({ status: 502, message: 'HTTP 502' }), 'HTTP 502')
  // a refusal carries no code, whatever its words end with
  assert.equal(httpNote({ status: 422, message: 'Bad value (error code ab)' }), 'HTTP 422')
})
