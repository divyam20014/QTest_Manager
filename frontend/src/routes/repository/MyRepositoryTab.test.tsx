// 3.8b: My Library uses the shared list toolbar (search, Filters popover, removable chips) like
// the Defects, Test Cases, Test Runs and Projects lists, and the filters still reach the API.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { MyRepositoryTab } from './MyRepositoryTab'

vi.setConfig({ testTimeout: 30_000 })

const api = vi.hoisted(() => ({ getHierarchy: vi.fn(), listRepoCases: vi.fn() }))
vi.mock('@/api/repository', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/repository')>()),
  getHierarchy: (...a: unknown[]) => api.getHierarchy(...a),
  listRepoCases: (...a: unknown[]) => api.listRepoCases(...a),
}))
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({
    user: { user_id: 'u1', role: 'manager', permissions: ['repository.create', 'repository.edit', 'repository.export'] },
  }),
}))

function Where() {
  return <p data-testid="search">{useLocation().search}</p>
}

function setup(url = '/') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <ToastProvider>
          <MyRepositoryTab />
          <Where />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  api.getHierarchy.mockReset().mockResolvedValue({ domains: [], products: [], modules: [], unclassified_count: 0 })
  api.listRepoCases.mockReset().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 })
})

describe('My Library toolbar', () => {
  it('shows the filters set in the address as removable chips', async () => {
    setup('/?status=draft&priority=High')
    const chips = await screen.findByRole('list', { name: 'Active filters' })
    expect(within(chips).getByText('Status: Draft')).toBeInTheDocument()
    expect(within(chips).getByText('Priority: High')).toBeInTheDocument()
    await waitFor(() =>
      expect(api.listRepoCases).toHaveBeenCalledWith(expect.objectContaining({ status: 'draft', priority: 'High' })),
    )
  })

  it('removing a chip clears that filter only, in the address and in the request', async () => {
    setup('/?status=draft&priority=High')
    await userEvent.click(await screen.findByRole('button', { name: 'Remove Status filter' }))
    await waitFor(() => expect(screen.getByTestId('search')).not.toHaveTextContent('status=draft'))
    expect(screen.getByTestId('search')).toHaveTextContent('priority=High')
    await waitFor(() =>
      expect(api.listRepoCases).toHaveBeenLastCalledWith(expect.objectContaining({ status: '', priority: 'High' })),
    )
  })

  it('searches from the shared search box and goes back to page 1', async () => {
    setup('/?page=3')
    await userEvent.type(await screen.findByRole('searchbox', { name: 'Search' }), 'refund')
    await waitFor(() => expect(screen.getByTestId('search')).toHaveTextContent('q=refund'))
    expect(screen.getByTestId('search')).not.toHaveTextContent('page=3')
  })

  it('keeps status, priority, source and archived inside the Filters popover', async () => {
    setup()
    await userEvent.click(await screen.findByRole('button', { name: /Filters/ }))
    for (const name of ['Status', 'Priority', 'Source']) {
      expect(await screen.findByRole('combobox', { name })).toBeInTheDocument()
    }
    expect(screen.getByRole('checkbox', { name: 'Show archived only' })).toBeInTheDocument()
  })
})
