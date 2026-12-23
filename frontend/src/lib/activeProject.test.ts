import { beforeEach, describe, expect, it } from 'vitest'

import { NAV_REGISTRY, isLeafActive, type NavLeaf } from './navRegistry'
import {
  clearActiveProject,
  readActiveProject,
  retargetPath,
  scopeEntries,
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
    expect(to(scoped, 'test-cases')).toBe(`/test-repository?projectId=${P}`)
    expect(to(scoped, 'defects')).toBe(`/defects?projectId=${P}`)
    expect(to(scoped, 'reports')).toBe(`/reporting?project=${P}`)
    expect(to(scoped, 'test-runs')).toBe(`/projects/${P}/test-runs`)
  })

  it('keeps the entry lit on its own page (a link with a query must not break the highlight)', () => {
    const scoped = scopeEntries(NAV_REGISTRY, P) as NavLeaf[]
    const lit = (id: string, pathname: string) => isLeafActive(scoped.find((e) => e.id === id)!, pathname)
    expect(lit('defects', '/defects')).toBe(true)
    expect(lit('defects', `/projects/${P}/defects/abc`)).toBe(false)
    expect(lit('test-cases', '/test-repository')).toBe(true)
    expect(lit('reports', '/reporting/builder')).toBe(true)
    expect(lit('test-runs', '/test-runs')).toBe(true)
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

  it('takes any other project page to the new project\'s Overview, and leaves other pages alone', () => {
    expect(retargetPath(`/projects/${P}/team`, '', Q)).toBe(`/projects/${Q}`)
    expect(retargetPath(`/projects/${P}/team`, '', null)).toBeNull()
    expect(retargetPath('/my-work', '', Q)).toBeNull()
    expect(retargetPath('/repository', '', Q)).toBeNull()
  })

  it('does not trust a malformed project id', () => {
    expect(retargetPath('/defects', '', 'x/../y')).toBeNull()
  })
})
