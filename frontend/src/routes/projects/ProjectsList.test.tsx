import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { ProjectsList } from './ProjectsList'

let me: MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
  useCurrentUserId: () => me.user_id,
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjects: () => Promise.resolve({ items: [], total: 0 }),
}))
vi.mock('@/api/settings', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/settings')>()),
  getBranding: () => Promise.resolve({ primary_domain: null, project_domains: [] }),
}))
vi.mock('@/api/users', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/users')>()),
  listUsers: () => Promise.resolve([]),
}))

function setup(role: string, permissions: string[] = []) {
  me = { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role, permissions }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter>
          <ProjectsList />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

describe('ProjectsList with no projects', () => {
  it('tells a person who is on no project yet who can add them', async () => {
    setup('tester')
    expect(await screen.findByText('You are not on any project yet')).toBeInTheDocument()
    expect(screen.getByText(/Ask a manager or admin to add you/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create your first project' })).not.toBeInTheDocument()
  })

  it('invites someone who can create projects to make the first one', async () => {
    setup('admin', ['project.create'])
    expect(await screen.findByText('No projects yet')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create your first project' })).toBeInTheDocument()
  })

  it('follows the project.create permission, not the manager tier (audit F1)', async () => {
    setup('Delivery lead', ['project.create']) // a custom role
    expect(await screen.findByRole('button', { name: 'Create your first project' })).toBeInTheDocument()
  })

  it('offers no way to create one to a manager who lacks project.create', async () => {
    setup('manager', ['project.view.all'])
    expect(await screen.findByText('You are not on any project yet')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create your first project' })).not.toBeInTheDocument()
  })
})
