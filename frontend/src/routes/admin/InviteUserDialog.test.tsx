import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { InviteUserDialog } from './UsersRoles'

const inviteUser = vi.fn()
vi.mock('@/api/users', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/users')>()),
  inviteUser: (...a: unknown[]) => inviteUser(...a),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjects: () =>
    Promise.resolve({
      items: [
        { id: 'p1', name: 'Claims modernisation' },
        { id: 'p2', name: 'Policy admin' },
      ],
      total: 2,
    }),
}))

function setup() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter>
          <InviteUserDialog open onClose={() => {}} />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => inviteUser.mockReset().mockResolvedValue({ id: 'i', email: 'a@b.co', expires_at: '', invite_token: null }))

describe('InviteUserDialog', () => {
  it('sends the projects ticked, so the person joins them on accepting', async () => {
    setup()
    await userEvent.type(screen.getByLabelText('Name'), 'New Hire')
    await userEvent.type(screen.getByLabelText('Email'), 'new@hire.co')
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Policy admin' }))
    await userEvent.click(screen.getByRole('button', { name: 'Send Invite' }))
    await waitFor(() => expect(inviteUser).toHaveBeenCalled())
    expect(inviteUser).toHaveBeenCalledWith({ email: 'new@hire.co', name: 'New Hire', role: 'tester', project_ids: ['p2'] })
  })

  it('still invites with no project, and says what that means', async () => {
    setup()
    await userEvent.type(screen.getByLabelText('Name'), 'New Hire')
    await userEvent.type(screen.getByLabelText('Email'), 'new@hire.co')
    expect(await screen.findByText(/will not see any project until they are added/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Send Invite' }))
    await waitFor(() => expect(inviteUser).toHaveBeenCalledWith(expect.objectContaining({ project_ids: [] })))
  })
})
