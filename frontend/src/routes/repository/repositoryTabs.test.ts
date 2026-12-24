import { describe, expect, it } from 'vitest'

import { groupRepositoryTabs, groupOfTab } from './repositoryTabs'

const ALL = ['overview', 'mine', 'suites', 'approvals', 'allocations', 'workload', 'library', 'trash', 'io', 'settings']

describe('Test Library tabs, grouped (3.8)', () => {
  it('puts the ten tabs under three groups: Library, Plan and Govern', () => {
    const groups = groupRepositoryTabs(ALL)
    expect(groups.map((g) => [g.key, g.label, g.tabs])).toEqual([
      ['library', 'Library', ['overview', 'mine', 'suites', 'library', 'trash']],
      ['plan', 'Plan', ['allocations', 'workload']],
      ['govern', 'Govern', ['approvals', 'io', 'settings']],
    ])
  })

  it('leaves out tabs the person cannot open, and groups that end up empty', () => {
    const groups = groupRepositoryTabs(['overview', 'mine', 'suites', 'approvals'])
    expect(groups.map((g) => g.key)).toEqual(['library', 'govern'])
    expect(groups[1].tabs).toEqual(['approvals'])
  })

  it('finds the group of any tab key, so an old ?tab= link still opens the right place', () => {
    expect(groupOfTab('approvals')).toBe('govern')
    expect(groupOfTab('allocations')).toBe('plan')
    expect(groupOfTab('trash')).toBe('library')
    expect(groupOfTab('nope')).toBeUndefined()
  })
})
