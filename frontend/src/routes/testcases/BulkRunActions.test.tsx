import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { BulkRunDialog, BulkSuiteDialog } from './BulkRunActions'

const createTestRun = vi.fn()
const listTestSuites = vi.fn()
const setTestSuiteCases = vi.fn()
vi.mock('@/api/execution', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/execution')>()),
  createTestRun: (...a: unknown[]) => createTestRun(...a),
}))
vi.mock('@/api/testSuites', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testSuites')>()),
  listTestSuites: (...a: unknown[]) => listTestSuites(...a),
  setTestSuiteCases: (...a: unknown[]) => setTestSuiteCases(...a),
}))

const selected = new Map([
  ['a', { title: 'Approved one', quarantined: false, status: 'approved' as const }],
  ['b', { title: 'Approved two', quarantined: true, status: 'approved' as const }],
  ['c', { title: 'A draft', quarantined: false, status: 'draft' as const }],
])

function wrap(node: React.ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter>{node}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  createTestRun.mockReset().mockResolvedValue({ id: 'r1', project_id: 'p1', cases: [] })
  listTestSuites.mockReset().mockResolvedValue([{ id: 's1', project_id: 'p1', name: 'Smoke pack', description: null, created_at: '', test_case_ids: ['x'] }])
  setTestSuiteCases.mockReset().mockResolvedValue({})
})

describe('BulkRunDialog', () => {
  it('creates a run from the approved cases only and says how many were left out', async () => {
    const onDone = vi.fn()
    wrap(<BulkRunDialog open projectId="p1" selected={selected} onClose={() => {}} onDone={onDone} />)
    expect(screen.getByText(/1 selected case is not approved and will be left out/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText(/^Name/), 'Nightly')
    await userEvent.click(screen.getByRole('button', { name: 'Create Test Run' }))
    await waitFor(() => expect(createTestRun).toHaveBeenCalled())
    expect(createTestRun).toHaveBeenCalledWith('p1', expect.objectContaining({ name: 'Nightly', test_case_ids: ['a', 'b'] }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
  })

  it('cannot create a run when no selected case is approved', () => {
    wrap(<BulkRunDialog open projectId="p1" selected={new Map([['c', selected.get('c')!]])} onClose={() => {}} onDone={() => {}} />)
    expect(screen.getByRole('button', { name: 'Create Test Run' })).toBeDisabled()
  })
})

describe('BulkSuiteDialog', () => {
  it('adds the selected cases to a suite without dropping the ones it already has', async () => {
    wrap(<BulkSuiteDialog open projectId="p1" selected={selected} onClose={() => {}} onDone={() => {}} />)
    await userEvent.click(screen.getByRole('combobox', { name: /Suite/ }))
    await userEvent.click(await screen.findByRole('option', { name: /Smoke pack/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Add to suite' }))
    await waitFor(() => expect(setTestSuiteCases).toHaveBeenCalledWith('s1', ['x', 'a', 'b', 'c']))
  })
})
