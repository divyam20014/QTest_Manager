import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { TestCase } from '@/api/testCases'
import { ToastProvider } from '@/lib/toast'

import { SubmitForReviewDialog } from './SubmitForReviewDialog'

const submitForReview = vi.fn()
const updateTestCase = vi.fn()
vi.mock('@/api/testCases', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testCases')>()),
  submitForReview: (...a: unknown[]) => submitForReview(...a),
  updateTestCase: (...a: unknown[]) => updateTestCase(...a),
}))
vi.mock('@/api/modules', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/modules')>()),
  listModules: () => Promise.resolve([{ id: 'm1', name: 'Claims', parent_id: null }]),
}))

const complete = {
  id: 'c1',
  project_id: 'p1',
  row_version: 3,
  module_id: 'm1',
  preconditions: 'A policy exists',
  test_data: 'Policy 1',
  expected_result: 'It is saved',
  steps: [{ step_no: 1, action: 'Save', expected: 'Saved' }],
} as unknown as TestCase

function open(over: Partial<TestCase> = {}, canEdit = true) {
  const onClose = vi.fn()
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ToastProvider>
          <SubmitForReviewDialog testCase={{ ...complete, ...over }} users={[]} canEdit={canEdit} open onClose={onClose} />
        </ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  )
  return onClose
}

beforeEach(() => {
  submitForReview.mockReset().mockResolvedValue({})
  updateTestCase.mockReset().mockResolvedValue({})
})

describe('Submit for Review', () => {
  it('submits a complete case without touching it', async () => {
    const onClose = open()
    expect(screen.queryByRole('combobox', { name: /Module/ })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(submitForReview).toHaveBeenCalledWith('c1', null)
    expect(updateTestCase).not.toHaveBeenCalled()
  })

  it('asks for a missing module, saves it, then submits', async () => {
    const onClose = open({ module_id: null })
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled()
    await userEvent.click(await screen.findByRole('combobox', { name: /Module/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Claims' }))
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(updateTestCase).toHaveBeenCalledWith('c1', { module_id: 'm1', expected_version: 3 })
    expect(updateTestCase.mock.invocationCallOrder[0]).toBeLessThan(submitForReview.mock.invocationCallOrder[0])
  })

  it('does not submit when the module could not be saved, and says why in the dialog', async () => {
    updateTestCase.mockRejectedValue(new ApiError('Someone else changed it', 'stale_write', 409))
    const onClose = open({ module_id: null })
    await userEvent.click(await screen.findByRole('combobox', { name: /Module/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Claims' }))
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }))
    expect(await screen.findByText('Someone else changed it')).toBeInTheDocument()
    expect(submitForReview).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('names everything missing and offers the form', () => {
    open({ module_id: null, test_data: ' ', steps: [] })
    expect(screen.getByRole('alert')).toHaveTextContent('Module, Test data, Steps')
    expect(screen.getByRole('button', { name: 'Edit test case' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Submit' })).toBeNull()
  })

  it('without the edit permission, says who can fix it', () => {
    open({ module_id: null }, false)
    expect(screen.getByRole('alert')).toHaveTextContent('Edit test case permission')
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled()
  })
})
