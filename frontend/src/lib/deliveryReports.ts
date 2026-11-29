// Phase 7 (ADR-159): small helpers for the delivery reports.
import type { SprintFigures } from '@/api/deliveryReports'

/** One bar per closed sprint, for the velocity chart: hours done. */
export function velocityBars(sprints: SprintFigures[]): { label: string; value: number; display: string }[] {
  return sprints.map((s) => {
    const hours = Number(s.done.hours)
    return { label: s.name, value: hours, display: `${hours} h · ${s.done.count} task${s.done.count === 1 ? '' : 's'}` }
  })
}

/** A short sentence for the sprint scope changes, or null when nothing moved. */
export function scopeChange(s: Pick<SprintFigures, 'planned' | 'added' | 'removed'>): string | null {
  if (s.added.count === 0 && s.removed.count === 0) return null
  const parts: string[] = []
  if (s.added.count) parts.push(`${s.added.count} added`)
  if (s.removed.count) parts.push(`${s.removed.count} removed`)
  return `${parts.join(', ')} after the sprint started`
}
