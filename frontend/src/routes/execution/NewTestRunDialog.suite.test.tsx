import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { NewTestRunDialog } from './NewTestRunDialog'

let me: MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
}))
const createRunFromSuite = vi.fn()
const createTestRun = vi.fn()
vi.mock('@/api/testSuites', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testSuites')>()),
  createRunFromSuite: (...a: unknown[]) => createRunFromSuite(...a),
}))
vi.mock('@/api/execution', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/execution')>()),
  createTestRun: (...a: unknown[]) => createTestRun(...a),
}))
vi.mock('@/api/settings', () => ({ getSettings: () => Promise.resolve({ require_run_environment_build: false }) }))
// What a run is run against is covered by its own tests.
vi.mock('@/components/RunContextFields', () => ({
  NO_CONTEXT: { environment_id: '', build_id: '', release_id: '' },
  RunContextFields: () => null,
}))
vi.mock('@/components/ApprovedCasePicker', () => ({ ApprovedCasePicker: () => <div>case picker</div> }))

function Where() {
  return <output aria-label="where">{useLocation().pathname}</output>
}

function setup() {
  me = { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role: 'manager', permissions: ['testrun.create'] }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter>
          <Routes>
            <Route
              path="*"
              element={
                <>
                  <NewTestRunDialog
                    projectId="p1"
                    open
                    onClose={() => {}}
                    suite={{ id: 's1', name: 'Smoke pack', caseCount: 4 }}
                  />
                  <Where />
                </>
              }
            />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  createRunFromSuite.mockReset().mockResolvedValue({ id: 'r9', project_id: 'p1', cases: [] })
  createTestRun.mockReset()
})

describe('NewTestRunDialog opened from a suite', () => {
  it('is prefilled with the suite and does not ask for cases again', async () => {
    setup()
    expect((screen.getByLabelText('Name') as HTMLInputElement).value).toMatch(/^Smoke pack · \d{4}-\d{2}-\d{2}$/)
    expect(screen.getByText(/4 test cases from the suite “Smoke pack”/)).toBeInTheDocument()
    expect(screen.queryByText('case picker')).not.toBeInTheDocument()
  })

  it('creates the run from the suite with the name and type chosen, then opens it', async () => {
    setup()
    const name = screen.getByLabelText('Name')
    await userEvent.clear(name)
    await userEvent.type(name, 'Nightly smoke')
    await userEvent.click(screen.getByRole('button', { name: 'Create Test Run' }))
    await waitFor(() =>
      expect(createRunFromSuite).toHaveBeenCalledWith('s1', expect.objectContaining({ name: 'Nightly smoke', run_type: 'Regression' })),
    )
    expect(createTestRun).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.getByLabelText('where')).toHaveTextContent('/projects/p1/test-runs/r9'))
  })
})
