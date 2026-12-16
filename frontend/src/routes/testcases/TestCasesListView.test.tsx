import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { TestCasesList } from './TestCasesList'
import { TestRepository } from '../testrepository/TestRepository'

let me: MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
  useCurrentUserId: () => me.user_id,
}))

const listAllTestCases = vi.fn()
const listTestCases = vi.fn()
const submitForReview = vi.fn()
const deleteTestCase = vi.fn()
vi.mock('@/api/testCases', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testCases')>()),
  listAllTestCases: (...a: unknown[]) => listAllTestCases(...a),
  listTestCases: (...a: unknown[]) => listTestCases(...a),
  submitForReview: (...a: unknown[]) => submitForReview(...a),
  deleteTestCase: (...a: unknown[]) => deleteTestCase(...a),
  getTestCaseColumns: () => Promise.reject(new Error('no catalogue in this test')),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjects: () =>
    Promise.resolve({ items: [{ id: 'p1', name: 'Apex' }, { id: 'p2', name: 'Borealis' }], total: 2 }),
  getProject: () => Promise.resolve({ id: 'p1', name: 'Apex' }),
}))
vi.mock('@/api/modules', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/modules')>()),
  listModules: () => Promise.resolve([]),
}))
vi.mock('@/api/users', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/users')>()),
  listUsers: () => Promise.resolve([]),
}))
vi.mock('@/api/fieldCustomization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/fieldCustomization')>()),
  listFieldOptions: () => Promise.resolve([]),
}))
vi.mock('../testrepository/copySavedFilters', () => ({ copySavedFilters: () => Promise.resolve(0) }))

function tc(id: string, title: string, projectId: string, status = 'draft') {
  return {
    id,
    project_id: projectId,
    display_id: `TC-${id}`,
    title,
    description: '',
    status,
    status_label: status,
    review_status_label: status,
    priority: 'Medium',
    steps: [],
    quarantined: false,
    quarantine_reason: null,
    execution_status: 'Not Executed',
    version_number: 1,
    row_version: 1,
    assignee_id: null,
    module_path: null,
    created_at: '2026-01-01T00:00:00Z',
  }
}

const CASES = [tc('1', 'Login works', 'p1'), tc('2', 'Refund flows', 'p2', 'approved')]

function user(permissions: string[]): MeResponse {
  return { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role: 'manager', permissions }
}

function Where() {
  const l = useLocation()
  return <div data-testid="where">{l.pathname + l.search}</div>
}

function setup(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Where />
          <Routes>
            <Route path="/test-repository" element={<TestRepository />} />
            <Route path="/projects/:projectId/test-cases" element={<TestCasesList />} />
            <Route path="/projects/:projectId/test-cases/new" element={<div>new case form</div>} />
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
  me = user(['testcase.create', 'testcase.edit', 'testcase.delete', 'testcase.approve', 'project.view.all'])
  for (const f of [listAllTestCases, listTestCases, submitForReview, deleteTestCase]) f.mockReset()
  listAllTestCases.mockResolvedValue({ items: CASES, total: 2 })
  listTestCases.mockResolvedValue({ items: [CASES[0]], total: 1 })
  submitForReview.mockResolvedValue({})
  deleteTestCase.mockResolvedValue(undefined)
})

describe('the shared test case list', () => {
  it('is the all-projects list at /test-repository, with a Project column', async () => {
    setup('/test-repository')
    expect(await screen.findByRole('link', { name: 'Login works' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Refund flows' })).toBeInTheDocument()
    expect(listAllTestCases).toHaveBeenCalled()
    expect(listTestCases).not.toHaveBeenCalled()
    // Each row says which project it belongs to.
    expect(within(screen.getByRole('link', { name: 'Refund flows' }).closest('tr')!).getByText('Borealis')).toBeInTheDocument()
    expect(within(screen.getByRole('link', { name: 'Login works' }).closest('tr')!).getByText('Apex')).toBeInTheDocument()
  })

  it('is one project in the project tab: its own endpoint, no Project column or filter', async () => {
    setup('/projects/p1/test-cases')
    expect(await screen.findByRole('link', { name: 'Login works' })).toBeInTheDocument()
    expect(listTestCases.mock.calls.every(([id]) => id === 'p1')).toBe(true)
    expect(listAllTestCases).not.toHaveBeenCalled()
    expect(within(screen.getByRole('link', { name: 'Login works' }).closest('tr')!).queryByText('Apex')).not.toBeInTheDocument()
    await openFilters()
    expect(screen.queryByRole('combobox', { name: 'Project' })).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Module' })).toBeInTheDocument()
  })

  it('narrows to one project from the URL, switching endpoint and offering that project’s tools', async () => {
    setup('/test-repository?projectId=p1')
    expect(await screen.findByRole('link', { name: 'Login works' })).toBeInTheDocument()
    expect(listTestCases.mock.calls.some(([id]) => id === 'p1')).toBe(true)
    expect(within(screen.getByRole('link', { name: 'Login works' }).closest('tr')!).queryByText('Apex')).not.toBeInTheDocument()
    await openFilters()
    expect(screen.getByRole('combobox', { name: 'Module' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'More actions' })).toBeInTheDocument()
  })

  it('hides the project-only tools while it spans every project', async () => {
    setup('/test-repository')
    await screen.findByRole('link', { name: 'Login works' })
    await openFilters()
    expect(screen.queryByRole('combobox', { name: 'Module' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'More actions' })).not.toBeInTheDocument()
  })

  it('asks which project when a new case is started from the all-projects list', async () => {
    setup('/test-repository')
    await screen.findByRole('link', { name: 'Login works' })
    await userEvent.click(screen.getByRole('button', { name: 'New Test Case' }))
    const dialog = await screen.findByRole('dialog', { name: 'New Test Case' })
    expect(within(dialog).getByRole('button', { name: 'Continue' })).toBeDisabled()
  })

  it('goes straight to the form for a chosen project, and for ?action=create with one in the URL', async () => {
    setup('/test-repository?projectId=p2&action=create')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/projects/p2/test-cases/new'))
  })

  it('turns the old ?assignee=me link into the assignee filter', async () => {
    setup('/test-repository?assignee=me')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('assigneeId=u'))
    expect(screen.getByTestId('where')).not.toHaveTextContent('assignee=me')
  })

  it('moves a case to its next review step from the row menu', async () => {
    setup('/test-repository')
    await screen.findByRole('link', { name: 'Login works' })
    await userEvent.click(screen.getByRole('button', { name: /Actions for TC-1/ }))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Submit for review' }))
    await waitFor(() => expect(submitForReview).toHaveBeenCalledWith('1'))
  })

  it('offers bulk delete across projects but never inside a project', async () => {
    setup('/test-repository')
    await screen.findByRole('link', { name: 'Login works' })
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select Login works' }))
    const bar = await screen.findByRole('region', { name: 'Bulk actions' })
    expect(within(bar).getByRole('button', { name: 'Delete' })).toBeInTheDocument()
    expect(within(bar).getByRole('button', { name: 'Advance status' })).toBeInTheDocument()
    // Modules belong to one project, so they cannot be offered here.
    expect(within(bar).queryByRole('button', { name: 'Move to module' })).not.toBeInTheDocument()
  })

  it('keeps bulk delete out of a project tab', async () => {
    setup('/projects/p1/test-cases')
    await screen.findByRole('link', { name: 'Login works' })
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select Login works' }))
    const bar = await screen.findByRole('region', { name: 'Bulk actions' })
    expect(within(bar).queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
    expect(within(bar).getByRole('button', { name: 'Move to module' })).toBeInTheDocument()
  })
})
