import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { TestRunDetail } from './TestRunDetail'

const getTestRun = vi.fn()
const pauseTestRun = vi.fn()
const finishTestRun = vi.fn()
const deleteTestRun = vi.fn()
vi.mock('@/api/execution', () => ({
  addTestRunCases: vi.fn(),
  assignRunCase: vi.fn(),
  bulkAssignRunCases: vi.fn(),
  deleteTestRun: (...a: unknown[]) => deleteTestRun(...a),
  finishTestRun: (...a: unknown[]) => finishTestRun(...a),
  reopenTestRun: vi.fn(),
  getTestRun: (...a: unknown[]) => getTestRun(...a),
  pauseTestRun: (...a: unknown[]) => pauseTestRun(...a),
  removeTestRunCase: vi.fn(),
  rerunFailedTestRun: vi.fn(),
  resumeTestRun: vi.fn(),
  updateTestRun: vi.fn(),
}))
vi.mock('@/api/defects', () => ({ listDefects: () => Promise.resolve([]) }))
vi.mock('@/api/users', () => ({ listUsers: () => Promise.resolve([]) }))
vi.mock('@/lib/useCanListUsers', () => ({ useCanListUsers: () => false }))
let isManager = true
vi.mock('@/lib/useProjectAccess', () => ({ useProjectAccess: () => ({ isManager }) }))
vi.mock('@/components/ApprovedCasePicker', () => ({ ApprovedCasePicker: () => null }))
vi.mock('@/components/RunContextFields', () => ({ RunContextFields: () => null }))
vi.mock('@/components/RecordPin', () => ({ RecordPin: () => null }))

let currentUser: MeResponse
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: currentUser }) }))

function me(permissions: string[]): MeResponse {
  return { user_id: 'u1', tenant_id: 't1', email: 'a@b.c', name: 'A', role: 'manager', permissions }
}

function runCase(status: string, started = false) {
  return {
    id: `rc-${status}`,
    test_case_id: 'tc',
    title: `Case ${status}`,
    status,
    step_count: 1,
    passed_count: 0,
    failed_count: 0,
    ignored_count: 0,
    assigned_to: null,
    due_date: null,
    started_at: started ? '2026-01-01T00:00:00Z' : null,
    blocked_reason: null,
  }
}

function run(over: Record<string, unknown> = {}) {
  return {
    id: 'run1',
    project_id: 'p1',
    name: 'Smoke run',
    run_type: 'Smoke',
    finished_at: null,
    paused_at: null,
    allocation_name: null,
    environment_name: null,
    build_name: null,
    release_name: null,
    cases: [runCase('pending')],
    ...over,
  }
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/test-runs/run1']}>
          <Routes>
            <Route path="/test-runs/:runId" element={<TestRunDetail />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const FULL = ['testrun.create', 'testrun.delete']

beforeEach(() => {
  getTestRun.mockReset()
  pauseTestRun.mockReset().mockResolvedValue({})
  finishTestRun.mockReset().mockResolvedValue({})
  deleteTestRun.mockReset().mockResolvedValue({})
  currentUser = me(FULL)
  isManager = true
})

async function openMore() {
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: 'More run actions' }))
  return user
}

describe('TestRunDetail header (3.1)', () => {
  it('an active run shows Finish Run as its one button and keeps the rest in More', async () => {
    getTestRun.mockResolvedValue(run())
    setup()
    expect(await screen.findByRole('button', { name: 'Finish Run' })).toBeInTheDocument()
    for (const name of ['Edit Run', 'Add Test Cases', 'Pause Run', 'Delete Run', 'Reopen Run', 'Resume Run']) {
      expect(screen.queryByRole('button', { name })).toBeNull()
    }
    await openMore()
    const menu = screen.getByRole('menu')
    expect(within(menu).getAllByRole('menuitem').map((i) => i.textContent)).toEqual([
      'Edit Run',
      'Add Test Cases',
      'Pause Run',
      'Delete Run',
    ])
  })

  it('pausing from the menu works, and a paused run leads with Resume Run', async () => {
    getTestRun.mockResolvedValue(run())
    setup()
    const user = await openMore()
    await user.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Pause Run' }))
    await waitFor(() => expect(pauseTestRun).toHaveBeenCalledWith('run1'))

    getTestRun.mockResolvedValue(run({ paused_at: '2026-01-02T00:00:00Z' }))
    setup()
    expect((await screen.findAllByRole('button', { name: 'Resume Run' })).length).toBeGreaterThan(0)
  })

  it('Delete Run is the last menu item, red, and still asks first', async () => {
    getTestRun.mockResolvedValue(run())
    setup()
    const user = await openMore()
    const items = within(screen.getByRole('menu')).getAllByRole('menuitem')
    const del = items[items.length - 1]
    expect(del).toHaveTextContent('Delete Run')
    expect(del.className).toMatch(/destructive/)
    await user.click(del)
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Delete test run "Smoke run"?')
    expect(deleteTestRun).not.toHaveBeenCalled()
  })

  it('a finished run with a failed case leads with Rerun failed; Reopen Run is in More', async () => {
    getTestRun.mockResolvedValue(run({ finished_at: '2026-01-03T00:00:00Z', cases: [runCase('failed', true)] }))
    setup()
    expect(await screen.findByRole('button', { name: 'Rerun failed' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reopen Run' })).toBeNull()
    await openMore()
    expect(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'Reopen Run' })).toBeInTheDocument()
  })

  it('someone without run rights sees no run buttons and no menu', async () => {
    currentUser = me([])
    isManager = false
    getTestRun.mockResolvedValue(run())
    setup()
    await screen.findByRole('heading', { name: 'Smoke run' })
    for (const name of ['Finish Run', 'Rerun failed', 'Resume Run', 'More run actions']) {
      expect(screen.queryByRole('button', { name })).toBeNull()
    }
  })
})
