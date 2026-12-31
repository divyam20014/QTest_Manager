import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ReportTabs } from './ReportTabs'

let permissions: string[] = []
let single = false
vi.mock('@/lib/workspaceConfig', () => ({ useSingleSidebar: () => ({ single, isLoading: false }) }))
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { permissions } as MeResponse }) }))

function tabNames(path = '/reporting') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <ReportTabs />
    </MemoryRouter>,
  )
  return screen.getAllByRole('link').map((l) => l.textContent)
}

describe('ReportTabs', () => {
  const VIEWS = ['Execution', 'Defects', 'Quality']

  it('shows the three views and the Report builder without the compliance permission', () => {
    permissions = []
    expect(tabNames()).toEqual([...VIEWS, 'Metrics', 'Report builder'])
  })

  it('adds Traceability in the single sidebar once a project is chosen', () => {
    permissions = []
    single = true
    try {
      expect(tabNames('/reporting?project=p1')).toEqual([...VIEWS, 'Traceability', 'Metrics', 'Report builder'])
    } finally {
      single = false
    }
  })

  it('adds Compliance for roles that can export it', () => {
    permissions = ['report.compliance_export']
    expect(tabNames()).toEqual([...VIEWS, 'Metrics', 'Compliance', 'Report builder'])
  })

  it('marks the open view from the address, Execution being the default', () => {
    permissions = []
    tabNames('/reporting?view=defects')
    expect(screen.getByRole('link', { name: 'Defects' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Execution' })).not.toHaveAttribute('aria-current')
  })

  it('opens Execution when no view (or an unknown one) is asked for', () => {
    permissions = []
    tabNames('/reporting?view=nonsense')
    expect(screen.getByRole('link', { name: 'Execution' })).toHaveAttribute('aria-current', 'page')
  })

  it('marks no view on the Report builder page, and keeps the chosen project in the links', () => {
    permissions = []
    tabNames('/reporting/builder?project=p1')
    for (const v of VIEWS) expect(screen.getByRole('link', { name: v })).not.toHaveAttribute('aria-current')
    expect(screen.getByRole('link', { name: 'Defects' })).toHaveAttribute('href', '/reporting?view=defects&project=p1')
    expect(screen.getByRole('link', { name: 'Execution' })).toHaveAttribute('href', '/reporting?project=p1')
    expect(screen.getByRole('link', { name: 'Report builder' })).toHaveAttribute('href', '/reporting/builder?project=p1')
  })
})
