import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { ProjectSwitcher } from './ProjectSwitcher'

const P = '3f2a9c1e-1111-4222-8333-444455556666'
const Q = '9a8b7c6d-1111-4222-8333-444455556666'
const projects = [
  { id: P, name: 'Apollo', status: 'Active' },
  { id: Q, name: 'Borealis', status: 'Active' },
]
vi.mock('@/api/projects', () => ({ listProjects: () => Promise.resolve({ items: projects, total: 2 }) }))
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { user_id: 'u1', role: 'admin', permissions: [] } }) }))
vi.mock('@/lib/workspaceConfig', () => ({
  useWorkspaceConfig: () => ({ config: { project_tabs: { order: [], hidden: [] }, sidebar: { order: [], hidden: [] } } }),
}))

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}

describe('project header switcher', () => {
  it('lists the projects, marks the current one and opens another project', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[`/projects/${P}`]}>
          <ProjectSwitcher projectId={P} projectName="Apollo" tabKey={null} />
          <Where />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Switch project' }))
    expect(await screen.findByRole('option', { name: /Apollo/ })).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(screen.getByRole('option', { name: /Borealis/ }))
    expect(screen.getByTestId('where')).toHaveTextContent(`/projects/${Q}`)
  })
})
