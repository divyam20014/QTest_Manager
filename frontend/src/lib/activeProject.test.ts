import { beforeEach, describe, expect, it } from 'vitest'

import { NAV_REGISTRY, isLeafActive, type NavLeaf } from './navRegistry'
import {
  clearActiveProject,
  projectInLocation,
  readActiveProject,
  retargetPath,
  scopeEntries,
  switchProjectPath,
  writeActiveProject,
} from './activeProject'

const P = '3f2a9c1e-1111-4222-8333-444455556666'
const Q = '9a8b7c6d-1111-4222-8333-444455556666'

describe('the remembered project (2.3)', () => {
  beforeEach(() => localStorage.clear())

  it('is remembered per person', () => {
    writeActiveProject('u1', P)
    expect(readActiveProject('u1')).toBe(P)
    expect(readActiveProject('u2')).toBeNull()
    clearActiveProject('u1')
    expect(readActiveProject('u1')).toBeNull()
  })

  it('ignores a stored value that is not a project id', () => {
    localStorage.setItem('qvera.activeProject.u1', 'javascript:alert(1)')
    expect(readActiveProject('u1')).toBeNull()
  })
})

describe('sidebar links follow the chosen project', () => {
  const to = (entries: { id: string; to: string }[], id: string) => entries.find((e) => e.id === id)?.to

  it('points the cross-project lists at the project', () => {
    const scoped = scopeEntries(NAV_REGISTRY, P)
    expect(to(scoped, 'test-cases')).toBe(`/projects/${P}/test-cases`)
    expect(to(scoped, 'defects')).toBe(`/defects?projectId=${P}`)
    expect(to(scoped, 'reports')).toBe(`/reporting?project=${P}`)
    expect(to(scoped, 'test-runs')).toBe(`/projects/${P}/test-runs`)
  })

  it('keeps the entry lit on its own page (a link with a query must not break the highlight)', () => {
    const scoped = scopeEntries(NAV_REGISTRY, P) as NavLeaf[]
    const lit = (id: string, pathname: string) => isLeafActive(scoped.find((e) => e.id === id)!, pathname)
    expect(lit('defects', '/defects')).toBe(true)
    expect(lit('defects', `/projects/${P}/defects/abc`)).toBe(true)
    expect(lit('test-cases', '/test-repository')).toBe(true)
    expect(lit('reports', '/reporting/builder')).toBe(true)
    expect(lit('test-runs', '/test-runs')).toBe(true)
  })

  it('lights exactly one entry on every project page', () => {
    const scoped = scopeEntries(NAV_REGISTRY, P) as NavLeaf[]
    const lit = (page: string) => scoped.filter((e) => isLeafActive(e, `/projects/${P}${page}`)).map((e) => e.id)
    expect(lit('/test-cases')).toEqual(['test-cases'])
    expect(lit('/test-cases/abc/edit')).toEqual(['test-cases'])
    expect(lit('/test-runs/abc')).toEqual(['test-runs'])
    expect(lit('/defects/abc')).toEqual(['defects'])
    expect(lit('/traceability-matrix')).toEqual(['reports'])
    for (const page of ['', '/tasks', '/test-plans', '/team', '/settings']) expect(lit(page)).toEqual(['projects'])
  })

  it('keeps Projects lit on a page whose own entry the workspace hides', () => {
    const scoped = scopeEntries(NAV_REGISTRY.filter((e) => e.id !== 'defects'), P) as NavLeaf[]
    expect(scoped.filter((e) => isLeafActive(e, `/projects/${P}/defects/abc`)).map((e) => e.id)).toEqual(['projects'])
  })

  it('leaves everything else alone, and everything when no project is chosen', () => {
    const scoped = scopeEntries(NAV_REGISTRY, P)
    for (const id of ['home', 'my-work', 'projects', 'repository', 'admin']) {
      expect(to(scoped, id)).toBe(to(NAV_REGISTRY, id))
    }
    expect(scopeEntries(NAV_REGISTRY, null)).toEqual(NAV_REGISTRY)
  })
})

describe('switching project on the page you are on', () => {
  it('re-scopes a cross-project list, keeping its other filters', () => {
    expect(retargetPath('/defects', '?status=Open', P)).toBe(`/defects?status=Open&projectId=${P}`)
    expect(retargetPath('/defects', `?projectId=${P}&status=Open`, Q)).toBe(`/defects?projectId=${Q}&status=Open`)
    expect(retargetPath('/test-repository', '', Q)).toBe(`/test-repository?projectId=${Q}`)
    expect(retargetPath('/reporting', `?project=${P}&view=defects`, Q)).toBe(`/reporting?project=${Q}&view=defects`)
  })

  it('drops the project from a list when going back to all projects', () => {
    expect(retargetPath('/defects', `?projectId=${P}&status=Open`, null)).toBe('/defects?status=Open')
    expect(retargetPath('/reporting', `?project=${P}`, null)).toBe('/reporting')
  })

  it('moves between the project and cross-project Test Runs', () => {
    expect(retargetPath('/test-runs', '', P)).toBe(`/projects/${P}/test-runs`)
    expect(retargetPath(`/projects/${P}/test-runs`, '', Q)).toBe(`/projects/${Q}/test-runs`)
    expect(retargetPath(`/projects/${P}/test-runs`, '', null)).toBe('/test-runs')
  })

  it('leads out of a project to the matching all-projects list, or to Projects', () => {
    expect(retargetPath(`/projects/${P}/test-cases/abc`, '', null)).toBe('/test-repository')
    expect(retargetPath(`/projects/${P}/defects/abc`, '', null)).toBe('/defects')
    expect(retargetPath(`/projects/${P}`, '', null)).toBe('/projects')
    expect(retargetPath(`/projects/${P}/team`, '', null)).toBe('/projects')
  })

  it('drops filters that name a record of the other project', () => {
    expect(retargetPath('/defects', `?projectId=${P}&moduleId=m1&page=3&severity=High`, Q)).toBe(
      `/defects?projectId=${Q}&severity=High`,
    )
  })

  it('keeps the Test Runs status and the queue of active executions', () => {
    expect(retargetPath('/test-runs', '?status=in_progress', P)).toBe(`/projects/${P}/test-runs?status=in_progress`)
    expect(retargetPath('/test-runs', '?tab=executions', P)).toBe(`/test-runs?tab=executions&projectId=${P}`)
  })

  it('takes any other project page to the new project\'s Overview, and leaves other pages alone', () => {
    expect(retargetPath(`/projects/${P}/team`, '', Q)).toBe(`/projects/${Q}`)
    expect(retargetPath('/my-work', '', Q)).toBeNull()
    expect(retargetPath('/repository', '', Q)).toBeNull()
  })

  it('does not trust a malformed project id', () => {
    expect(retargetPath('/defects', '', 'x/../y')).toBeNull()
  })
})

describe('the project a page shows', () => {
  it('is the one in the address', () => {
    expect(projectInLocation(`/projects/${P}/team`, '')).toBe(P)
    expect(projectInLocation('/defects', `?projectId=${P}`)).toBe(P)
    expect(projectInLocation('/test-repository', `?projectId=${P}`)).toBe(P)
    expect(projectInLocation('/reporting', `?project=${P}`)).toBe(P)
    expect(projectInLocation('/test-runs', `?projectId=${P}`)).toBe(P)
    expect(projectInLocation('/', `?project=${P}`)).toBe(P)
  })

  it('is every project on an unfiltered list', () => {
    for (const path of ['/defects', '/test-repository', '/reporting', '/test-runs']) {
      expect(projectInLocation(path, '')).toBeNull()
    }
  })

  it('is left alone by pages without one, the Dashboard included', () => {
    for (const path of ['/', '/my-work', '/projects', '/repository', '/admin/users', '/reporting/builder']) {
      expect(projectInLocation(path, '')).toBeUndefined()
    }
  })
})

describe('both switchers go to the same place', () => {
  const go = (path: string, search = '', target = { id: Q } as Parameters<typeof switchProjectPath>[2]) =>
    switchProjectPath(path, search, target, null)

  it('keeps the tab you are on', () => {
    expect(go(`/projects/${P}/test-cases`)).toBe(`/projects/${Q}/test-cases`)
    expect(go(`/projects/${P}/tasks`)).toBe(`/projects/${Q}/tasks`)
    expect(go(`/projects/${P}/test-plans`, '?section=sprints&sprint=s1')).toBe(`/projects/${Q}/test-plans?section=sprints`)
    expect(go(`/projects/${P}`)).toBe(`/projects/${Q}`)
    expect(go('/defects', `?projectId=${P}&severity=High`)).toBe(`/defects?projectId=${Q}&severity=High`)
  })

  it('opens the list when you were on a record, and the Overview when the tab is hidden there', () => {
    expect(go(`/projects/${P}/test-cases/abc`)).toBe(`/projects/${Q}/test-cases`)
    const noTeam = { id: Q, nav_config: { order: [], hidden: ['team'] } } as Parameters<typeof switchProjectPath>[2]
    expect(go(`/projects/${P}/team`, '', noTeam)).toBe(`/projects/${Q}`)
  })
})
