import { readFileSync } from 'node:fs'

import { describe, expect, it } from 'vitest'

import { buildCrumbs } from '@/lib/breadcrumbs'
import { getPageTitle } from '@/lib/pageTitle'

describe('page titles (ADR-114)', () => {
  it('titles the User Guide', () => {
    expect(getPageTitle('/user-guide')).toBe('User Guide')
  })

  it('no longer has a Documentation title in the tenant app', () => {
    expect(getPageTitle('/brd')).not.toBe('Documentation')
    expect(getPageTitle('/brd/user-guide')).not.toBe('Documentation')
  })
})

describe('one name per page (2.1)', () => {
  it('calls the reporting area Reports everywhere', () => {
    expect(getPageTitle('/reporting')).toBe('Reports')
  })

  it('calls the planning tab Plan', () => {
    expect(getPageTitle('/projects/3f2a9c1e-1111-4222-8333-444455556666/test-plans')).toBe('Project Plan')
  })

  it('gives every admin page its own title', () => {
    expect(getPageTitle('/admin/roles')).toBe('Admin › Roles & Permissions')
    expect(getPageTitle('/admin/access-rules')).toBe('Admin › Access Rules')
    expect(getPageTitle('/admin/workspace')).toBe('Admin › Navigation & layout')
  })
})

describe('record page titles inside a project (ADR-127)', () => {
  const P = '3f2a9c1e-1111-4222-8333-444455556666'
  const ID = '9a8b7c6d-1111-4222-8333-444455556666'

  it('titles detail, edit and new pages', () => {
    expect(getPageTitle(`/projects/${P}/requirements/${ID}`)).toBe('Requirement Detail')
    expect(getPageTitle(`/projects/${P}/test-cases/${ID}`)).toBe('Test Case Detail')
    expect(getPageTitle(`/projects/${P}/test-cases/${ID}/edit`)).toBe('Edit Test Case')
    expect(getPageTitle(`/projects/${P}/test-cases/new`)).toBe('New Test Case')
    expect(getPageTitle(`/projects/${P}/test-runs/${ID}`)).toBe('Test Run Detail')
    expect(getPageTitle(`/projects/${P}/defects/${ID}`)).toBe('Defect Detail')
    expect(getPageTitle(`/projects/${P}/defects/${ID}/edit`)).toBe('Edit Defect')
    expect(getPageTitle(`/projects/${P}/defects/new`)).toBe('New Defect')
    expect(getPageTitle(`/projects/${P}/tasks/${ID}`)).toBe('Task Detail')
    expect(getPageTitle(`/projects/${P}/tasks`)).toBe('Project Work items')
  })
})

describe('every page has a real name', () => {
  const app = readFileSync('src/App.tsx', 'utf8').split('<AppShell />')[1]
  const paths = [...app.matchAll(/path="(\/[^":*]*)"/g)].map((m) => m[1]).filter((p) => !['/admin', '/brd', '/execution'].includes(p)) // redirects

  it('in the browser tab', () => {
    expect(paths.length).toBeGreaterThan(20)
    for (const path of paths) expect(getPageTitle(path), path).not.toBe('Q-Vera')
    expect(getPageTitle('/ai')).toBe('AI')
    expect(getPageTitle('/projects/3f2a9c1e-1111-4222-8333-444455556666/traceability-matrix')).toBe('Project Traceability Matrix')
  })

  it('in the breadcrumb', () => {
    for (const path of paths) {
      for (const crumb of buildCrumbs(path)) expect(crumb.label, path).toMatch(/^[A-Z]/)
    }
    expect(buildCrumbs('/reporting/builder').at(-1)?.label).toBe('Report builder')
  })
})
