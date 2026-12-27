import { describe, expect, it } from 'vitest'

import type { MeResponse } from '@/api/auth'

import {
  NAV_REGISTRY,
  PALETTE_EXTRA_ENTRIES,
  groupEntries,
  isLeafActive,
  leafBadge,
  lifecycleEntries,
  paletteEntries,
  projectPaletteEntries,
  resolveRegistry,
  sheetSections,
} from './navRegistry'

function user(role: string, permissions: string[], extra: Partial<MeResponse> = {}): MeResponse {
  return { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role, permissions, ...extra }
}

const admin = user('admin', ['tenant.settings.manage', 'report.view', 'report.compliance_export'])
const manager = user('manager', ['project.view.all', 'report.view', 'report.compliance_export'])
const tester = user('tester', ['report.view'])

const labels = (entries: ReturnType<typeof resolveRegistry>) => entries.map((e) => e.label)

const leaf = (id: string) => NAV_REGISTRY.find((i) => i.id === id)!
const activeIds = (pathname: string) => resolveRegistry(admin).filter((e) => isLeafActive(e, pathname)).map((e) => e.id)

describe('nav registry', () => {
  it('shows an admin one flat list of real pages', () => {
    expect(labels(resolveRegistry(admin))).toEqual([
      'Dashboard',
      'My Work',
      'Projects',
      'Test Cases',
      'Test Runs',
      'Defects',
      'Reports',
      'Admin',
    ])
  })

  it('groups every entry under one of the six areas, in a fixed order', () => {
    const groups = groupEntries(resolveRegistry(admin))
    expect(groups.map((g) => g.label)).toEqual([
      'Overview',
      'Project Management',
      'Test Management',
      'Defect Management',
      'Reports & Analytics',
      'Administration',
    ])
    expect(groups.find((g) => g.id === 'tests')?.items.map((i) => i.label)).toEqual(['Test Cases', 'Test Runs'])
    // Every registry entry belongs to an area, so nothing can silently drop out of the menu.
    expect(groupEntries(NAV_REGISTRY).flatMap((g) => g.items)).toHaveLength(NAV_REGISTRY.length)
  })

  it('keeps an area empty of entries out of the menu', () => {
    const noDefects = resolveRegistry(tester).filter((e) => e.id !== 'defects')
    expect(groupEntries(noDefects).map((g) => g.id)).not.toContain('defects')
  })

  it('does not list modules that have no page (Calendar, Documents, Test Automation)', () => {
    const all = JSON.stringify(NAV_REGISTRY.map((e) => e.label))
    for (const missing of ['Calendar', 'Documents', 'Automation', 'Releases', 'Team']) {
      expect(all).not.toContain(missing)
    }
  })

  it('filters by the same access rules as the route gate', () => {
    // Manager: no Users & Roles, but Environments is theirs, so Admin stays and points there.
    expect(resolveRegistry(manager).find((e) => e.id === 'admin')?.to).toBe('/admin/environments')
    expect(labels(resolveRegistry(tester))).toEqual([
      'Dashboard',
      'My Work',
      'Projects',
      'Test Cases',
      'Test Runs',
      'Defects',
      'Reports',
    ])
  })

  it('hides Reports from a tester when the tenant hides them', () => {
    const hidden = user('tester', ['report.view'], { reports_hidden: true })
    expect(labels(resolveRegistry(hidden))).not.toContain('Reports')
  })

  it('keeps the entry lit on the pages opened from it', () => {
    expect(activeIds('/test-runs/abc')).toEqual(['test-runs'])
    expect(activeIds('/test-run-cases/abc')).toEqual(['test-runs'])
    expect(activeIds('/reporting/print')).toEqual(['reports'])
    expect(activeIds('/reporting/builder')).toEqual(['reports'])
    expect(isLeafActive(leaf('home'), '/')).toBe(true)
    expect(isLeafActive(leaf('home'), '/projects')).toBe(false)
  })

  it('badges come from real counts and hide at zero', () => {
    expect(leafBadge(leaf('defects'), { defects: 4, myWork: 2 })).toEqual({ count: 4, noun: 'open' })
    expect(leafBadge(leaf('my-work'), { defects: 4, myWork: 2 })).toEqual({ count: 2, noun: 'pending' })
    expect(leafBadge(leaf('home'), { defects: 4, myWork: 2 })).toBeNull()
  })

  it('feeds the palette and the phone sheet from the same resolved entries', () => {
    const entries = resolveRegistry(admin)
    expect(paletteEntries(entries).map((x) => x.label)).toEqual(labels(entries))
    // The pages that left the menu are still one search away.
    expect(PALETTE_EXTRA_ENTRIES.map((x) => x.path)).toEqual(expect.arrayContaining(['/test-runs?tab=executions', '/reporting/print']))
    const sheet = sheetSections(entries, { defects: 3, myWork: 0 })
    expect(sheet.map((x) => x.label)).toEqual([
      'Overview',
      'Project Management',
      'Test Management',
      'Defect Management',
      'Reports & Analytics',
      'Administration',
    ])
    const defects = sheet.flatMap((x) => x.items).find((i) => i.label === 'Defects')
    expect(defects?.count).toBe(3)
    expect(defects?.countNoun).toBe('open')
  })
})

describe('command palette destinations (2.2)', () => {
  const paths = (list: { path: string }[]) => list.map((e) => e.path)

  it('reaches Dashboards and Metrics from anywhere', () => {
    expect(paths(PALETTE_EXTRA_ENTRIES)).toEqual(expect.arrayContaining(['/dashboards', '/metrics']))
  })

  it('reaches a project\'s own pages once a project is open', () => {
    const entries = projectPaletteEntries('p1')
    expect(Object.fromEntries(entries.map((e) => [e.label, e.path]))).toMatchObject({
      Plan: '/projects/p1/test-plans',
      Team: '/projects/p1/team',
      Backlog: '/projects/p1/tasks?view=backlog',
      Sprints: '/projects/p1/tasks?view=sprints',
      'Traceability matrix': '/projects/p1/traceability-matrix',
    })
    expect(entries.every((e) => e.sublabel === 'This project')).toBe(true)
  })
})

describe('lifecycle sidebar layout (2.6)', () => {
  const P = '11111111-2222-3333-4444-555555555555'
  const grouped = (projectId: string | null, who = admin) =>
    groupEntries(lifecycleEntries(resolveRegistry(who), projectId)).map((g) => [g.label, g.items.map((i) => i.label)])

  it('groups the same pages as Plan, Design, Run, Fix and Report', () => {
    expect(grouped(null)).toEqual([
      ['Overview', ['Dashboard', 'My Work']],
      ['Plan', ['Projects']],
      ['Design', ['Test Cases']],
      ['Run', ['Test Runs']],
      ['Fix', ['Defects']],
      ['Report', ['Reports']],
      ['Administration', ['Admin']],
    ])
  })

  it('adds the open project’s Plan and Tasks pages under Plan', () => {
    const plan = groupEntries(lifecycleEntries(resolveRegistry(admin), P)).find((g) => g.label === 'Plan')!
    expect(plan.items.map((i) => [i.label, i.to])).toEqual([
      ['Projects', '/projects'],
      ['Plan', `/projects/${P}/test-plans`],
      ['Work items', `/projects/${P}/tasks`],
    ])
  })

  it('keeps every page of the areas layout, once', () => {
    const base = resolveRegistry(admin)
    const lifecycle = lifecycleEntries(base, null)
    expect(lifecycle.map((e) => e.id).sort()).toEqual(base.map((e) => e.id).sort())
  })

  it('drops a group whose pages this user cannot open', () => {
    const noDefects = resolveRegistry(admin).filter((e) => e.id !== 'defects')
    expect(groupEntries(lifecycleEntries(noDefects, null)).map((g) => g.label)).not.toContain('Fix')
  })

  it('does not link a malformed project id', () => {
    const plan = groupEntries(lifecycleEntries(resolveRegistry(admin), '../x')).find((g) => g.label === 'Plan')!
    expect(plan.items.map((i) => i.label)).toEqual(['Projects'])
  })

  it('keeps Projects lit on the list only once the project pages are listed', () => {
    const projects = (id: string | null) => lifecycleEntries(resolveRegistry(admin), id).find((e) => e.id === 'projects')!
    expect(isLeafActive(projects(null), `/projects/${P}/tasks`)).toBe(true)
    expect(isLeafActive(projects(P), `/projects/${P}/tasks`)).toBe(false)
    expect(isLeafActive(projects(P), '/projects')).toBe(true)
  })

  it('lights the project Plan page on its own address only', () => {
    const entries = lifecycleEntries(resolveRegistry(admin), P)
    const plan = entries.find((e) => e.label === 'Plan')!
    expect(isLeafActive(plan, `/projects/${P}/test-plans`)).toBe(true)
    expect(isLeafActive(plan, `/projects/${P}/tasks`)).toBe(false)
  })
})
