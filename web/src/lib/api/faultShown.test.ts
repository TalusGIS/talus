// Every place in the portal that shows a person the status of a failed answer from this api keeps the
// server fault's error code with it: through withErrorCode where an answer is read, httpNote where a
// screen shows its own sentence and the status, or the error's own message, which already carries it.
// A person pastes the code into the Helper; an administrator finds the request in the log by it. Read
// from the source, so a new screen that shows "(HTTP 500)" and drops the code fails here.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const SRC = fileURLToPath(new URL('../../', import.meta.url))

// [file under src/, a piece of the line, why the status is shown alone there]
const ALLOWED: [string, string, string][] = [
  ['features/map/addFromUrl.ts', 'throw new Error(`HTTP ${res.status}`)', "another server's answer, at an address a person pasted"],
  ['features/map/addFromUrl.ts', 'throw new Error(`The server answered HTTP ${res.status}`)', "another server's answer, at an address a person pasted"],
  ['features/catalog/ArcgisWebMapImportDialog.tsx', 'throw new Error(`HTTP ${res.status}`)', "another server's answer, at an address named by a web map being imported"],
  ['lib/api/errorCode.ts', 'return code ? `HTTP ${err.status}, error code ${code}` : `HTTP ${err.status}`', 'httpNote itself, which writes the status with the code'],
  ['features/map/rangeEditorModel.ts', '${reason} (HTTP ${err.status})', "the server's own words, which carry the code, are shown before the status"],
]

// A status shown in a message: "HTTP ${err.status}", "HTTP ${err?.status}", "answered ${res.status}".
const SHOWN = /(?:HTTP|answered) \$\{([\w.]+?)\??\.status\}/g
// A status looked for anywhere in a text: an error's code is random characters and can hold any three digits. A
// guard against the usual shapes, not a proof: it sees a three-digit 1xx-5xx written in a regular expression
// literal (with .test/.exec, or .match/.search/.replace) or in a quoted string (includes/startsWith/endsWith); an
// expression kept in a variable or built at run time is not seen. Not flagged: a number right after "HTTP " (the
// api's own codes never hold "HTTP "). A check that is safe some other way, such as one anchored to the whole
// text, goes on the list below with its reason.
function looksForStatusInText(line: string): boolean {
  const regexes = [...line.matchAll(/\/((?:\\.|[^/\n\\])+)\/[a-z]*(?=\.(?:test|exec)\()|\.(?:match|search|replace)\(\/((?:\\.|[^/\n\\])+)\//g)]
    .map((m) => m[1] ?? m[2])
  const strings = [...line.matchAll(/\.(?:includes|startsWith|endsWith)\((['"`])([^'"`]*)\1\)/g)].map((m) => m[2])
  const bare = (text: string) => /(?<!HTTP )(?<!\d)[1-5]\d\d(?!\d)/.test(text)
  return regexes.some(bare) || strings.some(bare)
}
// [file under src/, a piece of the line, why it may look for a status in a text]
const STATUS_ALLOWED: [string, string, string][] = [
  ['features/catalog/ImportDataDialog.tsx', '/token required|invalid token|499|498/i.test(msg)', "another server's ArcGIS error words, which never carry this api's code"],
]

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

test('a failed answer shown with its status keeps its error code', () => {
  const dropped: string[] = []
  for (const path of sources(SRC)) {
    const file = relative(SRC, path).split('\\').join('/')
    readFileSync(path, 'utf8').split('\n').forEach((line, i) => {
      for (const m of line.matchAll(SHOWN)) {
        if (line.includes('withErrorCode(') || line.includes(`\${${m[1]}.message}`) || line.includes(`\${${m[1]}?.message}`)) continue
        if (ALLOWED.some(([f, piece]) => f === file && line.includes(piece))) continue
        dropped.push(`${file}:${i + 1}: ${line.trim()}`)
      }
    })
  }
  assert.deepEqual(dropped, [], 'these show a status and drop the error code; use httpNote(err)')
})

test('each allowed place still exists, so the list does not outlive its reason', () => {
  for (const [file, piece] of ALLOWED) {
    const lines = readFileSync(join(SRC, file), 'utf8').split('\n')
    assert.ok(lines.some((l) => l.includes(piece) && l.match(SHOWN)), `${file} no longer shows a status that way: take it off the list`)
  }
})

test('no code looks for a status anywhere in an error\'s text', () => {
  const found: string[] = []
  for (const path of sources(SRC)) {
    const file = relative(SRC, path).split('\\').join('/')
    readFileSync(path, 'utf8').split('\n').forEach((line, i) => {
      if (!looksForStatusInText(line)) return
      if (STATUS_ALLOWED.some(([f, piece]) => f === file && line.includes(piece))) return
      found.push(`${file}:${i + 1}: ${line.trim()}`)
    })
  }
  assert.deepEqual(found, [], 'read the status from the error (err.status), not from its words')
  for (const [file, piece] of STATUS_ALLOWED) {
    const lines = readFileSync(join(SRC, file), 'utf8').split('\n')
    assert.ok(lines.some((l) => l.includes(piece) && looksForStatusInText(l)), `${file} no longer does that: take it off the list`)
  }
})

test('the status-in-text guard flags what it says and passes what it says', () => {
  for (const line of ['/401/.test(m)', '/(401)/.test(m)', 'm.match(/\\b500\\b/)', "String(e).includes('401')",
    '/^Request failed|500/.test(m)', '/^.*500/.test(m)', '/^[(]a|500/.test(m)', "m.endsWith('503')"])
    assert.ok(looksForStatusInText(line), line)
  for (const line of ['/HTTP 410/.test(m)', '/coordinate system/i.test(m)', "m.includes('abc')", 'x / 500 / y'])
    assert.ok(!looksForStatusInText(line), line)
})
