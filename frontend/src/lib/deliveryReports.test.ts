import { describe, expect, it } from 'vitest'

import type { SprintFigures } from '@/api/deliveryReports'
import { scopeChange, velocityBars } from '@/lib/deliveryReports'

const amount = (count: number, hours: string) => ({ count, hours })
const sprint = (name: string, done: ReturnType<typeof amount>, added = 0, removed = 0): SprintFigures => ({
  sprint_id: name,
  name,
  state: 'closed',
  start_date: '2026-01-01',
  end_date: '2026-01-14',
  planned: amount(2, '8'),
  added: amount(added, '0'),
  removed: amount(removed, '0'),
  done,
  not_done: amount(0, '0'),
})

describe('delivery report helpers', () => {
  it('draws one bar per closed sprint with hours and task count', () => {
    const bars = velocityBars([sprint('S1', amount(1, '5.00')), sprint('S2', amount(3, '12'))])
    expect(bars.map((b) => b.value)).toEqual([5, 12])
    expect(bars[0].display).toBe('5 h · 1 task')
    expect(bars[1].display).toBe('12 h · 3 tasks')
  })

  it('describes scope changes only when something moved', () => {
    expect(scopeChange(sprint('S', amount(0, '0')))).toBeNull()
    expect(scopeChange(sprint('S', amount(0, '0'), 2, 1))).toBe('2 added, 1 removed after the sprint started')
  })
})
