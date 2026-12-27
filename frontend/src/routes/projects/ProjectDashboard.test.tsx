import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'

import { ProjectDashboard } from './ProjectDashboard'

let me: MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  getProject: () => Promise.resolve({ id: 'p1', name: 'Apex', archived_at: null }),
}))
vi.mock('@/api/projectDashboard', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projectDashboard')>()),
  getProjectLayout: () => Promise.resolve({ widgets: [] }),
}))

function setup(permissions: string[]) {
  me = { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role: 'manager', permissions }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/projects/p1']}>
        <ProjectDashboard />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ProjectDashboard quick actions', () => {
  it('"New test run" opens the create dialog on the runs page, not just the list (F30)', async () => {
    setup(['testrun.create'])
    const link = await screen.findByRole('link', { name: 'New test run' })
    expect(link).toHaveAttribute('href', '/projects/p1/test-runs?action=create')
  })

  it('offers no "New test run" without the permission', async () => {
    setup([])
    await screen.findByText('Apex')
    expect(screen.queryByRole('link', { name: 'New test run' })).not.toBeInTheDocument()
  })
})
