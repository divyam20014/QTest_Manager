// Fails when the JavaScript a visitor must download before the app can start grows past a
// budget, or when a heavy docs-only library sneaks into that initial set.
//
// "Initial" = every script and modulepreload that dist/index.html references (lazy route
// chunks are loaded later and are not counted). Run after `npm run build`:
//   node scripts/check-bundle.mjs
import { readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

const DIST = new URL('../dist/', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')
const BUDGET_BYTES = 520 * 1024 // initial JS, uncompressed (about 434 KB when this was set)
// Libraries that must stay behind a dynamic import (the Mermaid diagrams on the docs pages).
const FORBIDDEN = [/elk/i, /cytoscape/i, /mermaid/i, /katex/i]

const html = readFileSync(join(DIST, 'index.html'), 'utf8')
const files = [...html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.js)"/g)].map((m) => m[1])
if (files.length === 0) {
  console.error('check-bundle: no scripts found in dist/index.html; run the build first')
  process.exit(2)
}

let total = 0
const problems = []
for (const file of files) {
  total += statSync(join(DIST, file)).size
  if (FORBIDDEN.some((re) => re.test(file))) problems.push(`${file} is a docs-only library in the initial load`)
}
const kb = (n) => `${(n / 1024).toFixed(1)} KB`
console.log(`initial JS: ${files.length} files, ${kb(total)} (budget ${kb(BUDGET_BYTES)})`)
if (total > BUDGET_BYTES) problems.push(`initial JS ${kb(total)} exceeds the ${kb(BUDGET_BYTES)} budget`)

if (problems.length) {
  for (const p of problems) console.error(`check-bundle: ${p}`)
  process.exit(1)
}
