// ADR-186: the Trash tab lists deleted repository cases and restores them.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { TrashTab } from './TrashTab'

vi.setConfig({ testTimeout: 20_000 })

const api = vi.hoisted(() => ({ listTrash: vi.fn(), undeleteCase: vi.fn() }))
vi.mock('@/api/repository', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/api/repository')>()
  return {
    ...real,
    listTrash: (...a: unknown[]) => api.listTrash(...a),
    undeleteCase: (...a: unknown[]) => api.undeleteCase(...a),
  }
})

const row = {
  id: 'c1',
  display_id: 'TC_000007',
  title: 'Decline an expired card',
  priority: 'High',
  status: 'draft',
  module: { id: 'm1', name: 'Payments' },
  deleted_at: '2026-12-01T10:00:00Z',
  deleted_by_name: 'Ana',
}

function renderTab() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <ToastProvider>
          <TrashTab />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => vi.clearAllMocks())

describe('TrashTab', () => {
  it('lists deleted cases and restores one', async () => {
    const user = userEvent.setup()
    api.listTrash.mockResolvedValue({ items: [row], total: 1, page: 1, page_size: 50 })
    api.undeleteCase.mockResolvedValue({ ...row })
    renderTab()
    expect(await screen.findByText('Decline an expired card')).toBeInTheDocument()
    expect(screen.getAllByText(/Payments/).length).toBeGreaterThan(0)
    await user.click(screen.getAllByRole('button', { name: 'Restore Decline an expired card' })[0])
    await waitFor(() => expect(api.undeleteCase.mock.calls[0][0]).toBe('c1'))
  })

  it('says so when nothing is deleted', async () => {
    api.listTrash.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 })
    renderTab()
    expect(await screen.findByText('Nothing deleted')).toBeInTheDocument()
  })
})
