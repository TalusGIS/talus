/// <reference types="node" />
// A failed read must not take the place of a screen that has already been read.
//
// The signed-in screens read their lists again each time the sign-in renews. Where a screen answered a
// failed read by returning only the error, one failed renewal removed a half-typed form with it, and
// the error often stayed after the next read succeeded. ReadFailed is shown above the content instead.
//
// Nothing in this repository renders these screens, so this is a check of the source: no component
// returns on its read error alone. It is a guard against the usual spelling, not a proof.
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const SRC = fileURLToPath(new URL('../', import.meta.url))
const ALONE = /^ {2}if \((?:error|loadError)(?: !== null)?\)\s*(?:\{\s*)?return\b/m

// [file under src/, why its error may take the whole place]
const ALLOWED: [string, string][] = [
  ['features/admin/HealthView.tsx', 'a page that is only read: nothing is typed there'],
  ['features/catalog/FieldsView.tsx', 'a list that is only read, and its next read clears the error'],
]

function screens(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return screens(path)
    return name.endsWith('.tsx') ? [path] : []
  })
}

test('no screen returns on its read error alone', () => {
  const found = screens(SRC)
    .filter((path) => ALONE.test(readFileSync(path, 'utf8')))
    .map((path) => relative(SRC, path).split('\\').join('/'))
  assert.deepEqual(found.sort(), ALLOWED.map(([file]) => file).sort(), 'show ReadFailed above what was read before')
})
