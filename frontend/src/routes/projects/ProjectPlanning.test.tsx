import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { ProjectPlanning } from './ProjectPlanning'

const P = '3f2a9c1e-1111-4222-8333-444455556666'

let permissions: string[] = []
let archived: string | null = null
let single = false
vi.mock('@/lib/workspaceConfig', () => ({ useSingleSidebar: () => ({ single, isLoading: false }) }))
vi.mock('@/lib/auth', () => ({
  useAuth: () => ({ user: { user_id: 'u1', role: 'manager', permissions } }),
}))
vi.mock('@/lib/useProjectAccess', () => ({ useProjectAccess: () => ({ isManager: true, can: () => true }) }))
vi.mock('@/api/projects', () => ({
  getProject: () => Promise.resolve({ id: P, name: 'Apollo', archived_at: archived }),
}))
vi.mock('@/api/testSuites', () => ({
  listTestSuites: () => Promise.resolve([]),
  createTestSuite: vi.fn(),
  deleteTestSuite: vi.fn(),
}))
vi.mock('@/api/testPlans', () => ({
  listTestPlans: () => Promise.resolve([]),
  createTestPlan: vi.fn(),
  deleteTestPlan: vi.fn(),
  getTestPlanRollup: vi.fn(),
}))
vi.mock('@/api/testCases', () => ({ listTestCases: () => Promise.resolve({ items: [], total: 0 }) }))
vi.mock('@/api/execution', () => ({ listTestRuns: () => Promise.resolve([]) }))
// The views themselves are covered by their own tests; here only where they are and what they are given.
vi.mock('@/routes/tasks/Sprints', () => ({
  Sprints: (p: { canPlan: boolean; selectedId: string }) => (
    <p>Sprints view canPlan={String(p.canPlan)} selected={p.selectedId || 'none'}</p>
  ),
}))
vi.mock('@/routes/tasks/Backlog', () => ({
  Backlog: (p: { canReorder: boolean }) => <p>Backlog view canReorder={String(p.canReorder)}</p>,
}))
vi.mock('@/routes/tasks/RequirementsView', () => ({
  RequirementsView: (p: { canImport: boolean }) => <p>Requirements view canImport={String(p.canImport)}</p>,
}))
vi.mock('./ProjectMilestones', () => ({ MilestonesCard: () => <p>Milestones view</p> }))
vi.mock('./ProjectResourcing', () => ({ ProjectResourcing: () => <p>Workload view</p> }))
vi.mock('./ProjectReleases', () => ({ BuildsReleasesCard: () => <p>Releases view</p> }))

function Where() {
  const { pathname, search } = useLocation()
  return <p data-testid="where">{pathname + search}</p>
}

function setup(search = '') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[`/projects/${P}/test-plans${search}`]}>
          <Routes>
            <Route path="/projects/:projectId/test-plans" element={<ProjectPlanning />} />
            <Route path="*" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

describe('Plan tab (2.4)', () => {
  it('shows the planning areas as visible sub-tabs, in one place', () => {
    permissions = []
    setup()
    expect(screen.getByRole('heading', { name: 'Plan' })).toBeInTheDocument()
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Suites & plans',
      'Sprints',
      'Backlog',
      'Requirements',
      'Milestones',
      'Workload',
      'Releases & builds',
    ])
  })

  it('opens Suites & plans by default, as before, so older links still land where they did', async () => {
    permissions = []
    setup()
    expect(screen.getByRole('tab', { name: 'Suites & plans' })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByText('Test Suites')).toBeInTheDocument()
    expect(screen.getByText('Test Plans')).toBeInTheDocument()
  })

  it.each([
    ['sprints', 'Sprints', /Sprints view/],
    ['backlog', 'Backlog', /Backlog view/],
    ['requirements', 'Requirements', /Requirements view/],
    ['milestones', 'Milestones', /Milestones view/],
    ['releases', 'Releases & builds', /Releases view/],
    ['resourcing', 'Workload', /Workload view/],
  ])('?section=%s opens %s', async (section, tab, content) => {
    permissions = []
    setup(`?section=${section}`)
    expect(screen.getByRole('tab', { name: tab })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByText(content)).toBeInTheDocument()
  })

  it('gives each view the same rights the Tasks tab gives it', async () => {
    permissions = ['planning.manage', 'task.manage', 'requirement.manage']
    setup('?section=sprints')
    expect(await screen.findByText(/Sprints view canPlan=true selected=none/)).toBeInTheDocument()
  })

  it('takes planning and reordering away on an archived project', async () => {
    permissions = ['planning.manage', 'task.manage', 'requirement.manage']
    archived = '2026-01-01T00:00:00Z'
    setup('?section=backlog')
    expect(await screen.findByText(/Backlog view canReorder=false/)).toBeInTheDocument()
    archived = null
  })
})

describe('Plan in the single-sidebar layout (ADR-237)', () => {
  beforeEach(() => {
    single = true
  })
  afterEach(() => {
    single = false
  })

  it('is Releases, with only what belongs to it', () => {
    setup()
    expect(screen.getByRole('heading', { name: 'Releases' })).toBeInTheDocument()
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Releases & builds', 'Milestones', 'Workload'])
  })

  it.each([
    ['?section=suites', 'test-cases?section=suites'],
    ['?action=new-suite', 'test-cases?action=new-suite&section=suites'],
    ['?section=plans', 'test-runs?section=plans'],
    ['?section=sprints&sprint=s1&action=new-sprint', 'tasks?sprint=s1&action=new-sprint&view=sprints'],
    ['?section=backlog', 'tasks?view=backlog'],
    ['?section=requirements', 'tasks?view=requirements'],
  ])('sends %s to its one home', (search, target) => {
    setup(search)
    expect(screen.getByTestId('where')).toHaveTextContent(`/projects/${P}/${target}`)
  })
})
