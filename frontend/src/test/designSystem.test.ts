/// <reference types="node" />
import fs from 'node:fs'
import path from 'node:path'

import { describe, expect, it } from 'vitest'

const SRC = path.resolve(import.meta.dirname, '..')
const css = fs.readFileSync(path.join(SRC, 'index.css'), 'utf8')

// Design-system guardrails (Phase B). Two cheap, dependency-free checks that
// stop the system from silently drifting:
//   1. Every theme-dependent token is defined in all three theme blocks.
//   2. Hard-coded colours in signed-in screens can only go DOWN (a ratchet).

// Raw source text of the signed-in screens (Vite-native glob).
const sources = import.meta.glob<string>(['../routes/**/*.tsx', '../components/**/*.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
})

function declaredProps(block: string): Set<string> {
  return new Set([...block.matchAll(/^\s*(--[a-z0-9-]+)\s*:/gim)].map((m) => m[1]))
}

function extractBlock(source: string, startMarker: string): string {
  const start = source.indexOf(startMarker)
  if (start < 0) throw new Error(`index.css: could not find "${startMarker}"`)
  const open = source.indexOf('{', start)
  let depth = 0
  for (let i = open; i < source.length; i++) {
    if (source[i] === '{') depth++
    else if (source[i] === '}' && --depth === 0) return source.slice(open + 1, i)
  }
  throw new Error(`index.css: unterminated block for "${startMarker}"`)
}

describe('design tokens', () => {
  const root = declaredProps(extractBlock(css, ':root {'))
  const darkAttr = declaredProps(extractBlock(css, ':root[data-theme="dark"] {'))

  it('has no second (prefers-color-scheme) dark block: theme-init.js always sets data-theme', () => {
    expect(css.replace(/\/\*[\s\S]*?\*\//g, '')).not.toMatch(/prefers-color-scheme: dark/)
  })

  it('defines the same themed tokens in :root and the dark block', () => {
    expect([...darkAttr].filter((n) => !root.has(n))).toEqual([])
    const themed = [...root].filter((n) => /^--(background|foreground|surface|surface-raised|muted|border|border-strong|primary|ring|sidebar-bg|sidebar-foreground)/.test(n))
    for (const n of themed) expect(darkAttr.has(n), `${n} has no dark value`).toBe(true)
  })

  it('has retired the tactile layer', () => {
    expect(css.replace(/\/\*[\s\S]*?\*\//g, '')).not.toMatch(/tactile|qth-raised|qth-pressed|qth-texture|elevation-raised|qth-card-interactive/)
  })

  it('only overrides tokens in dark mode that exist in :root', () => {
    for (const name of darkAttr) expect(root.has(name), `${name} missing from :root`).toBe(true)
  })

  it('defines a dark value for every status and chart colour token', () => {
    for (const name of root) {
      if (/^--(status|chart)-/.test(name)) {
        expect(darkAttr.has(name), `${name} has no dark-mode value`).toBe(true)
      }
    }
  })
})

// One date format (ADR-239): lib/formatWhen.ts and the calendar helpers in lib/ are the only places that format a date.
describe('dates', () => {
  it('are formatted by lib/formatWhen, not by each screen', () => {
    const own = Object.entries(sources)
      .filter(([file]) => !/\.test\.tsx$/.test(file))
      .filter(([, text]) => /toLocaleDateString\(|new Date\([^\n]*\)\.toLocaleString\(/.test(text))
      .map(([file]) => file)
    expect(own).toEqual([])
  })
})

// Ratchet: counts of hard-coded colours (#rrggbb and Tailwind palette classes
// such as text-red-700) per file as of design-system Phase B. Use the
// --status-*, --chart-* and brand tokens instead. These numbers may only
// shrink; when you remove some, lower the number (or delete the entry).
const HARD_CODED_COLOUR_BASELINE: Record<string, number> = {
  'routes/admin/settings/BrandingCard.tsx': 1,
  // The default colour saved with a new task status. It is stored data, and
  // <input type="color"> accepts only a #rrggbb value. Must not grow.
  'routes/admin/TaskStatuses.tsx': 1,
  // Deliberately fixed white/black print sheet (black table borders, grey header,
  // neutral rules); theme tokens would change it in dark mode. Must not grow.
  'routes/reporting/CompliancePrintView.tsx': 7,
  // Mermaid's themeVariables take literal colours (it cannot resolve CSS
  // variables); this one dark-theme edge-label background keeps the diagram
  // labels at AA contrast. Must not grow.
  'routes/docs/MermaidDiagram.tsx': 1,
  // QR codes must be pure black on white for scanners, whatever the theme
  // (the quiet-zone background and the modules). Must not grow.
  'routes/platformAdmin/QrCode.tsx': 2,
}

const COLOUR_RE =
  /#[0-9a-fA-F]{6}\b|\b(?:bg|text|border|ring|from|to|via)-(?:red|green|blue|amber|emerald|yellow|orange|gray|slate|zinc|neutral|stone|purple|indigo|violet|rose|pink|sky|cyan|teal|lime|fuchsia)-\d{2,3}\b/g

function collect(): Record<string, number> {
  const out: Record<string, number> = {}
  for (const [file, text] of Object.entries(sources)) {
    // The marketing site has its own palette (marketing.css); tests and the
    // design catalogue are exempt.
    if (/\/marketing\/|\.test\.|_DesignPreview|MarketingRoute/.test(file)) continue
    const count = (text.match(COLOUR_RE) ?? []).length
    if (count) out[file.replace('../', '')] = count
  }
  return out
}

describe('hard-coded colours in signed-in screens', () => {
  const current = collect()

  it('never exceed the recorded baseline (use design tokens instead)', () => {
    for (const [file, count] of Object.entries(current)) {
      const allowed = HARD_CODED_COLOUR_BASELINE[file] ?? 0
      expect(count, `${file} has ${count} hard-coded colours (allowed ${allowed})`).toBeLessThanOrEqual(allowed)
    }
  })
})

// Phase F ratchet: radius and type scale. `rounded` / `rounded-sm` are 4px / 2px,
// which are not on the radius scale (control 6px, card 8px, panel 12px, sheet
// 16px, pill); 10px text is below the 11px floor. Both were normalised in
// Phase F and must stay at zero.
// ADR-202: text must not be faded with an alpha suffix (text-[var(--x)]/40): the muted token is already AA.
const FADED_TEXT_RE = /text-\[var\(--[a-z-]+\)\]\/\d+/g

const OFF_SCALE_RE = /(?<![\w-])rounded(?:-sm)?(?![\w-])|text-\[(?:9|10|11)px\]|z-\[(?:60|70|100)\]/g

describe('radius and type scale in signed-in screens', () => {
  it('uses no off-scale radius (rounded, rounded-sm) and no 10px text', () => {
    const offenders: string[] = []
    for (const [file, text] of Object.entries(sources)) {
      if (/\/marketing\/|\.test\.|_DesignPreview|MarketingRoute/.test(file)) continue
      // Comments may mention the words; only look at class strings.
      const code = text
        .split('\n')
        .filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l))
        .join('\n')
      const hits = code.match(OFF_SCALE_RE)
      if (hits) offenders.push(`${file.replace('../', '')}: ${hits.length}`)
    }
    expect(offenders, `off-scale radius/type found: ${offenders.join(', ')}`).toEqual([])
  })
})

describe('form controls', () => {
  it('uses no native <select> outside the Combobox (use ui/select or ui/combobox)', () => {
    const offenders = Object.entries(sources)
      .filter(([file]) => !/\.test\.|\/ui\/combobox\.tsx$/.test(file))
      .filter(([, text]) => /<select[\s>]/.test(text))
      .map(([file]) => file.replace('../', ''))
    expect(offenders, `native <select> found: ${offenders.join(', ')}`).toEqual([])
  })
})

describe('faded text', () => {
  it('uses no alpha-suffixed text colours (ADR-202)', () => {
    const offenders = Object.entries(sources)
      .filter(([file, text]) => !/\.test\./.test(file) && text.match(FADED_TEXT_RE))
      .map(([file]) => file)
    expect(offenders).toEqual([])
  })
})

describe('stacking ladder', () => {
  it('puts popovers and tooltips above dialogs and below toasts', () => {
    const z = (n: string) => Number(new RegExp(`--z-${n}:\\s*(\\d+)`).exec(css)?.[1])
    expect(z('popover')).toBeGreaterThan(z('overlay'))
    expect(z('tooltip')).toBeGreaterThan(z('popover'))
    expect(z('toast')).toBeGreaterThan(z('tooltip'))
  })
})

// ADR-204: every Recharts SVG has an accessible name (title + desc), and keyboard access to the
// tooltip (Recharts' accessibilityLayer, on by default) is never switched off.
describe('charts', () => {
  it('names every chart and keeps the accessibility layer on', () => {
    const offenders: string[] = []
    for (const [file, text] of Object.entries(sources)) {
      if (/\.test\./.test(file)) continue
      for (const m of text.matchAll(/<(?:Line|Bar|Pie|Area|Radar|RadialBar|Scatter)Chart\b([^>]*(?:=>[^>]*)*)>/g)) {
        if (!/\btitle=/.test(m[1]) || !/\bdesc=/.test(m[1])) offenders.push(`${file}: chart without title and desc`)
      }
      if (/accessibilityLayer=\{false\}/.test(text)) offenders.push(`${file}: accessibilityLayer disabled`)
    }
    expect(offenders).toEqual([])
  })
})
