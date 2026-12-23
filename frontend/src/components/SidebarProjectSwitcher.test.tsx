import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SidebarProjectSwitcher } from './SidebarProjectSwitcher'

const P = '3f2a9c1e-1111-4222-8333-444455556666'
const Q = '9a8b7c6d-1111-4222-8333-444455556666'
const projects = [
  { id: P, name: 'Apollo', status: 'Active' },
  { id: Q, name: 'Borealis', status: 'Active' },
]

const getProject = vi.fn()
vi.mock('@/api/projects', () => ({
  listProjects: () => Promise.resolve({ items: projects, total: 2 }),
  getProject: (id: string) => getProject(id),
}))
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { user_id: 'u1', permissions: [] } }) }))

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

function setup(path = '/defects', collapsed = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <SidebarProjectSwitcher collapsed={collapsed} />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  localStorage.clear()
  getProject.mockReset()
  getProject.mockImplementation((id: string) => Promise.resolve(projects.find((p) => p.id === id)))
})

describe('sidebar project switcher (2.3)', () => {
  it('says All projects until one is chosen', () => {
    setup()
    expect(screen.getByRole('button', { name: /Switch project/ })).toHaveTextContent('All projects')
  })

  it('shows the remembered project by name', async () => {
    localStorage.setItem('qvera.activeProject.u1', P)
    setup()
    expect(await screen.findByText('Apollo')).toBeInTheDocument()
  })

  it('choosing a project re-scopes the list you are on and remembers it', async () => {
    setup('/defects?status=Open')
    await userEvent.click(screen.getByRole('button', { name: /Switch project/ }))
    await userEvent.click(await screen.findByRole('option', { name: /Borealis/ }))
    expect(screen.getByTestId('where')).toHaveTextContent(`/defects?status=Open&projectId=${Q}`)
    expect(localStorage.getItem('qvera.activeProject.u1')).toBe(Q)
    expect(await screen.findByRole('button', { name: /Switch project/ })).toHaveTextContent('Borealis')
  })

  it('All projects forgets the choice and drops it from the list address', async () => {
    localStorage.setItem('qvera.activeProject.u1', P)
    setup(`/defects?projectId=${P}`)
    await userEvent.click(screen.getByRole('button', { name: /Switch project/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'All projects' }))
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/defects$/)
    expect(localStorage.getItem('qvera.activeProject.u1')).toBeNull()
  })

  it('stays where it is on a page that has no project', async () => {
    setup('/my-work')
    await userEvent.click(screen.getByRole('button', { name: /Switch project/ }))
    await userEvent.click(await screen.findByRole('option', { name: /Apollo/ }))
    expect(screen.getByTestId('where')).toHaveTextContent('/my-work')
    expect(localStorage.getItem('qvera.activeProject.u1')).toBe(P)
  })

  it('forgets a remembered project that can no longer be opened', async () => {
    localStorage.setItem('qvera.activeProject.u1', P)
    getProject.mockRejectedValue(new Error('not found'))
    setup()
    await waitFor(() => expect(localStorage.getItem('qvera.activeProject.u1')).toBeNull())
    expect(screen.getByRole('button', { name: /Switch project/ })).toHaveTextContent('All projects')
  })

  it('is left out of the collapsed rail', () => {
    setup('/defects', true)
    expect(screen.queryByRole('button', { name: /Switch project/ })).toBeNull()
  })
})
