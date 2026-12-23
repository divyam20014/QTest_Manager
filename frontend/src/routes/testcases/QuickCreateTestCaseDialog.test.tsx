import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { QuickCreateTestCaseDialog } from './QuickCreateTestCaseDialog'

const createTestCase = vi.fn()
vi.mock('@/api/testCases', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testCases')>()),
  createTestCase: (...a: unknown[]) => createTestCase(...a),
}))
vi.mock('@/api/fieldCustomization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/fieldCustomization')>()),
  listFieldOptions: () =>
    Promise.resolve([
      { code: 'Low', label: 'Low' },
      { code: 'Medium', label: 'Medium' },
      { code: 'High', label: 'High' },
    ]),
}))

function open(onClose = vi.fn()) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <QuickCreateTestCaseDialog
          open
          onClose={onClose}
          projectId="p1"
          modules={[{ id: 'm1', name: 'Claims', parent_id: null }]}
          onMoreOptions={() => {}}
        />
      </ToastProvider>
    </QueryClientProvider>,
  )
  return onClose
}

beforeEach(() => {
  createTestCase.mockReset().mockResolvedValue({ id: 'c1', display_id: 'TC_000001' })
})

describe('Quick add test case (a draft needs only a title)', () => {
  it('shows the title, priority and module, with the other fields behind "Add details"', async () => {
    open()
    expect(screen.getByRole('textbox', { name: /Title/ })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: /Module/ })).toBeInTheDocument()
    const toggle = screen.getByRole('button', { name: /Add details/ })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('textbox', { name: /Preconditions/ })).toBeNull()
    expect(screen.queryByRole('textbox', { name: /Expected Result/ })).toBeNull()
    await userEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('textbox', { name: /Preconditions/ })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: /Expected Result/ })).toBeInTheDocument()
  })

  it('creates a draft from a title alone, leaving the rest out of the request', async () => {
    const onClose = open()
    await userEvent.type(screen.getByRole('textbox', { name: /Title/ }), 'Login works')
    await userEvent.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(createTestCase).toHaveBeenCalled())
    const [projectId, body] = createTestCase.mock.calls[0]
    expect(projectId).toBe('p1')
    expect(body).toMatchObject({ title: 'Login works', module_id: null, steps: [] })
    expect(body.preconditions).toBeUndefined()
    expect(body.test_data).toBeUndefined()
    expect(body.expected_result).toBeUndefined()
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('still asks for a title of at least five characters', async () => {
    open()
    await userEvent.type(screen.getByRole('textbox', { name: /Title/ }), 'abc')
    await userEvent.click(screen.getByRole('button', { name: 'Create' }))
    expect(await screen.findByText('At least 5 characters')).toBeInTheDocument()
    expect(createTestCase).not.toHaveBeenCalled()
  })

  it('opens the details and stops on a half-filled step', async () => {
    open()
    await userEvent.type(screen.getByRole('textbox', { name: /Title/ }), 'Login works')
    await userEvent.click(screen.getByRole('button', { name: /Add details/ }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Step 1 action' }), 'Open the page')
    await userEvent.click(screen.getByRole('button', { name: 'Create' }))
    expect(await screen.findByText(/Step 1: enter both an action and an expected outcome/)).toBeInTheDocument()
    expect(createTestCase).not.toHaveBeenCalled()
  })
})
