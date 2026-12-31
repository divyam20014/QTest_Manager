import { describe, expect, it } from 'vitest'

import { scopePath, signOffProblems } from '@/lib/releaseMgmt'
import { loadStatus } from '@/lib/workload'

const figures = (openCritical: number) =>
  ({ defects: { open_critical: openCritical } }) as Parameters<typeof signOffProblems>[0]['figures']

describe('signOffProblems', () => {
  it('names what needs a reason, in the words of the server', () => {
    expect(signOffProblems({ checklist_open: 0, figures: figures(0) })).toEqual([])
    expect(signOffProblems({ checklist_open: 1, figures: figures(0) })).toEqual(['1 checklist item is not done'])
    expect(signOffProblems({ checklist_open: 3, figures: figures(2) })).toEqual([
      '3 checklist items are not done',
      '2 critical defects are open',
    ])
  })
})

describe('scopePath', () => {
  it('opens each kind of record where it lives', () => {
    expect(scopePath('tasks', 'p', 'i')).toBe('/projects/p/tasks/i')
    expect(scopePath('requirements', 'p', 'i')).toBe('/projects/p/requirements/i')
    expect(scopePath('defects', 'p', 'i')).toBe('/projects/p/defects/i')
    expect(scopePath('cases', 'p', 'i')).toBe('/projects/p/test-cases/i')
    expect(scopePath('runs', 'p', 'i')).toBe('/projects/p/test-runs/i')
    expect(scopePath('plans', 'p', 'i')).toBe('/projects/p/test-plans?section=plans')
  })
})

describe('loadStatus', () => {
  it('flags a week planned over capacity, or logged over its plan', () => {
    expect(loadStatus(45, 0, 40)).toBe('Over capacity')
    expect(loadStatus(20, 25, 40)).toBe('Over plan')
    expect(loadStatus(20, 20, 40)).toBeNull()
    expect(loadStatus(0, 5, 40)).toBeNull() // time logged with nothing planned is not "over plan"
  })
})
