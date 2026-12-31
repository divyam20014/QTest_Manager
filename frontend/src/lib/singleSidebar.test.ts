import { describe, expect, it } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { NAV_REGISTRY, applyNavConfig, groupEntries, isLeafActive, leafChildren, resolveRegistry } from '@/lib/navRegistry'
import { resolveProjectTabs, singleTabs } from '@/lib/projectNav'
import { singleEntries } from '@/lib/singleSidebar'

const P = '11111111-1111-4111-8111-111111111111'
const admin = {
  user_id: 'u1',
  tenant_id: 't1',
  role: 'admin',
  permissions: ['tenant.settings.manage', 'tenant.users.manage', 'project.view_all', 'project.edit', 'report.compliance_export', 'ai.agent.run', 'repository.view'],
} as unknown as MeResponse

const NONE = { order: [] as string[], hidden: [] as string[] }

function menu(projectId: string | null, sidebar = NONE, project = NONE, user = admin) {
  return singleEntries({
    entries: resolveRegistry(user, applyNavConfig(NAV_REGISTRY, sidebar)),
    registry: resolveRegistry(user),
    savedOrder: sidebar.order.length > 0,
    projectId,
    tabs: projectId ? singleTabs(resolveProjectTabs(projectId, project, user)) : [],
  })
}
const labels = (...args: Parameters<typeof menu>) => groupEntries(menu(...args)).map((g) => g.items.map((i) => i.label))
const lit = (path: string, id: string | null = P) => menu(id).filter((e) => isLeafActive(e, path)).map((e) => e.label)

describe('single sidebar (ADR-237)', () => {
  it('lists the chosen project between the general and the organisation entries', () => {
    expect(labels(P)).toEqual([
      ['Dashboard', 'My Work'],
      ['Overview', 'Work items', 'Test Cases', 'Test Runs', 'Defects', 'Reports', 'Releases', 'Team'],
      ['Projects', 'Test Library', 'AI', 'Admin'],
    ])
  })

  it('lists only the pages that work across projects when all are shown', () => {
    expect(labels(null)[1]).toEqual(['Test Cases', 'Test Runs', 'Defects', 'Reports'])
    expect(menu(null).find((e) => e.id === 'test-cases')?.to).toBe('/test-repository')
  })

  it.each([
    [`/projects/${P}`, 'Overview'],
    [`/projects/${P}/settings`, 'Overview'],
    [`/projects/${P}/tasks/x`, 'Work items'],
    [`/projects/${P}/requirements/x`, 'Work items'],
    [`/projects/${P}/test-cases/x`, 'Test Cases'],
    [`/projects/${P}/test-runs`, 'Test Runs'],
    ['/test-run-cases/x', 'Test Runs'],
    ['/defects', 'Defects'],
    [`/projects/${P}/defects/x`, 'Defects'],
    ['/reporting', 'Reports'],
    [`/projects/${P}/traceability-matrix`, 'Reports'],
    [`/projects/${P}/test-plans`, 'Releases'],
    [`/projects/${P}/releases/x`, 'Releases'],
    [`/projects/${P}/team`, 'Team'],
    ['/projects', 'Projects'],
    ['/', 'Dashboard'],
  ])('lights exactly one entry on %s', (path, label) => {
    expect(lit(path)).toEqual([label])
  })

  it("follows the project's own tab order and hidden tabs", () => {
    const own = { order: ['defects'], hidden: ['team', 'planning'] }
    expect(labels(P, NONE, own)[1]).toEqual(['Defects', 'Overview', 'Work items', 'Test Cases', 'Test Runs', 'Reports'])
  })

  it("keeps the workspace's saved order and hidden entries, but never loses a project's core page", () => {
    const sidebar = { order: ['admin', 'ai'], hidden: ['defects', 'repository'] }
    expect(labels(P, sidebar)[2]).toEqual(['Admin', 'AI', 'Projects'])
    expect(labels(P, sidebar)[1]).toContain('Defects')
    expect(labels(null, sidebar)[1]).toEqual(['Test Cases', 'Test Runs', 'Reports'])
  })

  it('leaves out what a role may not open', () => {
    const tester = { ...admin, role: 'tester', permissions: ['ai.agent.run'] } as unknown as MeResponse
    expect(labels(P, NONE, NONE, tester)[2]).toEqual(['Projects', 'AI'])
  })

  it('offers Traceability under Reports for a chosen project only', () => {
    const names = (id: string | null, single: boolean) => leafChildren(admin, 'reports', id, single).map((c) => c.label)
    expect(names(P, true)).toContain('Traceability')
    expect(names(null, true)).not.toContain('Traceability')
    expect(names(P, false)).not.toContain('Traceability')
  })
})
