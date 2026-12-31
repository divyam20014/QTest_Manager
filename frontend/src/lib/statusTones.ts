import type { BadgeTone } from '@/components/ui/badge'

/**
 * Single source of truth for the tone of the value sets that appear on many
 * screens (UX-011). Domain-only status sets (defect status, project status,
 * lead status ...) keep one map beside their module; anything shared lives
 * here so the same word is never two different colours.
 */

// Priority and severity share one scale. Tenants can add custom values
// (ADR-055); anything unrecognised is neutral.
const LEVEL_TONE: Record<string, BadgeTone> = {
  Low: 'neutral',
  Medium: 'warning',
  High: 'warning',
  // Test case severity (ADR-115): Critical / Major / Minor.
  Major: 'warning',
  Minor: 'neutral',
  Critical: 'critical',
}

export function levelTone(level: string): BadgeTone {
  return LEVEL_TONE[level] ?? 'neutral'
}

/** The tones of a level's dot: the badge tones, with High told apart from Medium. */
export type LevelTone = BadgeTone | 'high'

/** Tone of a priority or severity dot. A pill (levelTone) has its text to tell High from Medium. */
export function levelDot(level: string): LevelTone {
  return level === 'High' || level === 'Major' ? 'high' : levelTone(level)
}

const LEVEL_COLOR: Partial<Record<LevelTone, string>> = {
  critical: 'var(--status-serious)',
  high: 'var(--level-high)',
  warning: 'var(--level-medium)',
}

/** The colour of a level in a chart: the same as its dot in every list. */
export function levelColor(level: string): string {
  return LEVEL_COLOR[levelDot(level)] ?? 'var(--status-neutral)'
}

/** Whether these are all levels of the shared scale, so a chart of them uses the level colours. */
export function areLevels(values: readonly string[]): boolean {
  return values.length > 0 && values.every((v) => v in LEVEL_TONE)
}

// Status of a test case inside a test run.
export const RUN_CASE_STATUS_TONE: Record<string, BadgeTone> = {
  pending: 'neutral',
  in_progress: 'warning',
  passed: 'positive',
  failed: 'critical',
  blocked: 'critical',
  ignored: 'neutral',
}

// A single step's verdict.
export const VERDICT_TONE: Record<string, BadgeTone> = {
  pass: 'positive',
  fail: 'critical',
  ignore: 'neutral',
}
