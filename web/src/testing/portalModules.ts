/// <reference types="node" />
// Lets a test run by `node --test` load the portal's own modules as they are: the "@/" paths the build
// resolves, files with JSX in them, and `import.meta.env`. Import this first, then the module under test
// with `await import(...)`. Nothing here is part of the portal.
//
// With `setDrive(true)` before the import, a component is drawn by a stand-in for React's state
// (standInReact.ts), so that a dialog can be worked button by button without a browser.
import { existsSync, readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

const SRC = new URL('../', import.meta.url)
const STAND_IN = new URL('./standInReact.ts', import.meta.url).href
let drive = false

export function setDrive(on: boolean): void {
  drive = on
}

registerHooks({
  resolve(specifier, context, next) {
    if (drive && specifier === 'react' && context.parentURL !== STAND_IN) return { url: STAND_IN, shortCircuit: true }
    const ours = context.parentURL?.startsWith(SRC.href)
    if (specifier.startsWith('@/') || (ours && specifier.startsWith('.'))) {
      const base = specifier.startsWith('@/') ? new URL(specifier.slice(2), SRC) : new URL(specifier, context.parentURL)
      for (const end of ['', '.ts', '.tsx', '/index.ts']) {
        if (/\.tsx?$/.test(base.href + end) && existsSync(new URL(base.href + end))) return { url: base.href + end, shortCircuit: true }
      }
    }
    return next(specifier, context)
  },
  load(url, context, next) {
    if (!url.startsWith(SRC.href) || /\.test\.ts$/.test(url)) return next(url, context)
    const { outputText } = ts.transpileModule(readFileSync(fileURLToPath(url), 'utf8'), {
      fileName: fileURLToPath(url),
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX },
    })
    return { format: 'module', shortCircuit: true, source: `import.meta.env ??= {};${outputText}` }
  },
})
