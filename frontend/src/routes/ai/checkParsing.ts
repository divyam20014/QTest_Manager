import type { LineComponent, PremiumLine } from '@/api/aiInsurance'

import { parseJson } from './ruleHelpers'

// Text formats the insurance checks accept (ADR-232).

export const LINE_COMPONENTS: LineComponent[] = ['od', 'tp', 'pa_cpa', 'addon', 'discount', 'ncb', 'gst', 'other']

/** "od, Basic OD premium, 16415.00" per line. Returns the lines or the first error. */
export function parseLines(text: string): { lines: PremiumLine[]; error?: string } {
  const lines: PremiumLine[] = []
  const rows = text.split('\n').map((r) => r.trim()).filter(Boolean)
  for (const [i, row] of rows.entries()) {
    const parts = row.split(',').map((p) => p.trim())
    const component = parts[0]?.toLowerCase() as LineComponent
    const amount = parts.length >= 3 ? parts.slice(2).join('').replace(/[₹\s]/g, '') : ''
    if (!LINE_COMPONENTS.includes(component)) {
      return { lines, error: `Line ${i + 1}: the component must be one of ${LINE_COMPONENTS.join(', ')}` }
    }
    if (!parts[1] || !/^-?\d+(\.\d+)?$/.test(amount)) {
      return { lines, error: `Line ${i + 1}: write "component, label, amount", for example "od, Basic OD, 16415.00"` }
    }
    lines.push({ component, label: parts[1], amount })
  }
  return { lines }
}

/** "field.key: value" per line, or a JSON object. */
export function parseReference(text: string): { value: Record<string, unknown>; error?: string } {
  const trimmed = text.trim()
  if (!trimmed) return { value: {} }
  if (trimmed.startsWith('{')) {
    const parsed = parseJson(trimmed)
    if (parsed.error || typeof parsed.value !== 'object' || parsed.value === null) return { value: {}, error: 'This is not a valid JSON object' }
    return { value: parsed.value as Record<string, unknown> }
  }
  const value: Record<string, unknown> = {}
  for (const [i, line] of trimmed.split('\n').entries()) {
    if (!line.trim()) continue
    const at = line.indexOf(':')
    if (at < 1) return { value, error: `Line ${i + 1}: write "field.key: value"` }
    value[line.slice(0, at).trim()] = line.slice(at + 1).trim()
  }
  return { value }
}
