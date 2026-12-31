import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { TestRunsList } from './TestRunsList'
import { TestRunsOverview } from './TestRunsOverview'

let me: MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
  useCurrentUserId: () => me.user_id,
}))

const listAllTestRuns = vi.fn()
const listTestRuns = vi.fn()
const getTestRun = vi.fn()
vi.mock('@/api/execution', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/execution')>()),
  listAllTestRuns: (...a: unknown[]) => listAllTestRuns(...a),
  listTestRuns: (...a: unknown[]) => listTestRuns(...a),
  getTestRun: (...a: unknown[]) => getTestRun(...a),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjects: () =>
    Promise.resolve({ items: [{ id: 'p1', name: 'Apex' }, { id: 'p2', name: 'Borealis' }], total: 2 }),
  getProject: () => Promise.resolve({ id: 'p1', name: 'Apex' }),
}))
// The list is not what is under test; keep the dialog's own data requests out of it.
vi.mock('./NewTestRunDialog', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./NewTestRunDialog')>()),
  NewTestRunDialog: ({ open }: { open: boolean }) => (open ? <div role="dialog">New Test Run dialog</div> : null),
}))

const RUN = {
  id: 'r1',
  project_id: 'p1',
  name: 'Smoke 1',
  run_type: 'Smoke',
  case_count: 3,
  created_at: '2026-01-01T00:00:00Z',
  finished_at: null,
  paused_at: null,
  environment_name: 'Staging',
  build_name: 'b-42',
}

function user(permissions: string[]): MeResponse {
  return { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role: 'manager', permissions }
}

function setup(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/test-runs" element={<TestRunsOverview />} />
            <Route path="/projects/:projectId/test-runs" element={<TestRunsList />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

async function openFilters() {
  await userEvent.click(await screen.findByRole('button', { name: /^filters/i }))
}

beforeEach(() => {
  me = user(['testrun.create', 'project.view.all'])
  listAllTestRuns.mockReset()
  listTestRuns.mockReset()
  getTestRun.mockReset()
  listTestRuns.mockImplementation((projectId: string) =>
    Promise.resolve(projectId === 'p1' ? [{ ...RUN, finished_at: null }] : []),
  )
  getTestRun.mockResolvedValue({
    id: 'r1',
    name: 'Smoke 1',
    cases: [
      { id: 'c1', title: 'Login works', status: 'in_progress', due_date: null, passed_count: 1, step_count: 4 },
      { id: 'c2', title: 'Already done', status: 'passed', due_date: null, passed_count: 4, step_count: 4 },
    ],
  })
  listAllTestRuns.mockResolvedValue({ items: [RUN], total: 1, page: 1, page_size: 50 })
})

describe('the Active executions view of Test Runs', () => {
  it('is one page with the run list: same title, a switcher between the two views', async () => {
    setup('/test-runs?tab=executions')
    expect(await screen.findByText('Login works')).toBeInTheDocument()
    expect(screen.queryByText('Already done')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Test Runs' })).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Test runs views' })
    expect(within(nav).getByRole('link', { name: 'Active executions' })).toHaveAttribute('aria-current', 'page')
    expect(within(nav).getByRole('link', { name: 'All runs' })).not.toHaveAttribute('aria-current')
    // A row jumps straight into the Execution Console.
    expect(screen.getByRole('link', { name: /Login works/ })).toHaveAttribute('href', '/test-run-cases/c1?runId=r1')
  })

  it('narrows to a project from the URL, and "Show everything" stays on the view', async () => {
    setup('/test-runs?tab=executions&projectId=p1')
    const note = await screen.findByTestId('execution-filter-note')
    await waitFor(() => expect(note).toHaveTextContent('Apex'))
    await userEvent.click(screen.getByRole('button', { name: 'Show everything' }))
    await waitFor(() => expect(screen.queryByTestId('execution-filter-note')).not.toBeInTheDocument())
    expect(screen.getByRole('link', { name: 'Active executions' })).toHaveAttribute('aria-current', 'page')
  })

  it('offers the switcher from the all-runs page, but not inside a project tab', async () => {
    setup('/test-runs')
    await screen.findByRole('link', { name: 'Smoke 1' })
    expect(screen.getByRole('link', { name: 'Active executions' })).toHaveAttribute('href', '/test-runs?tab=executions')
  })
})

describe('the shared test run list', () => {
  it('asks the server for every project when it is the Test Runs page', async () => {
    setup('/test-runs')
    expect(await screen.findByRole('link', { name: 'Smoke 1' })).toBeInTheDocument()
    expect(listAllTestRuns.mock.calls.every(([p]) => p.project_id === undefined)).toBe(true)
    await openFilters()
    expect(screen.getByRole('combobox', { name: 'Project' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New Test Run' })).not.toBeInTheDocument()
  })

  it('has no view switcher inside a project', async () => {
    setup('/projects/p1/test-runs')
    await screen.findByRole('link', { name: 'Smoke 1' })
    expect(screen.queryByRole('navigation', { name: 'Test runs views' })).not.toBeInTheDocument()
  })

  it('scopes the same list to one project, with New Test Run and no project filter', async () => {
    setup('/projects/p1/test-runs')
    expect(await screen.findByRole('link', { name: 'Smoke 1' })).toBeInTheDocument()
    expect(listAllTestRuns.mock.calls.every(([p]) => p.project_id === 'p1')).toBe(true)
    await openFilters()
    expect(screen.getByRole('combobox', { name: 'Type' })).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Project' })).not.toBeInTheDocument()
    // The project header above already names and links the project.
    expect(screen.queryByRole('link', { name: /Apex/ })).not.toBeInTheDocument()
    // Environment and build are on by default inside a project.
    expect(await screen.findByText('Staging')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'New Test Run' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('New Test Run dialog')
  })

  it('opens the create dialog from the top bar link (?action=create)', async () => {
    setup('/projects/p1/test-runs?action=create')
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('passes the type filter to the server', async () => {
    setup('/projects/p1/test-runs')
    await screen.findByRole('link', { name: 'Smoke 1' })
    await openFilters()
    await userEvent.click(screen.getByRole('combobox', { name: 'Type' }))
    fireEvent.click(await screen.findByRole('option', { name: 'Smoke' }))
    await waitFor(() =>
      expect(listAllTestRuns.mock.calls.some(([p]) => p.run_type === 'Smoke' && p.project_id === 'p1')).toBe(true),
    )
  })

  it('offers to create the first run only inside a project, and only to people who may', async () => {
    listAllTestRuns.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
    setup('/projects/p1/test-runs')
    expect(await screen.findByRole('button', { name: 'Create your first test run' })).toBeInTheDocument()
  })

  it('shows no create prompt on the all-projects empty state', async () => {
    listAllTestRuns.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
    setup('/test-runs')
    expect(await screen.findByText('No test runs yet')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create your first test run' })).not.toBeInTheDocument()
  })
})
