import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import type { User } from '@/api/users'
import { ToastProvider } from '@/lib/toast'

import { UsersRoles } from './UsersRoles'

const listUsers = vi.fn()
const updateUser = vi.fn()
const deactivateUser = vi.fn()
vi.mock('@/api/users', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/users')>()),
  listUsers: () => listUsers(),
  updateUser: (...a: unknown[]) => updateUser(...a),
  deactivateUser: (...a: unknown[]) => deactivateUser(...a),
}))
vi.mock('@/api/roles', () => ({
  listRoles: () =>
    Promise.resolve([
      { id: 'r-admin', name: 'Admin', code: 'admin', is_system: true, is_active: true, permission_codes: [], user_count: 1 },
      { id: 'r-tester', name: 'Tester', code: 'tester', is_system: true, is_active: true, permission_codes: [], user_count: 2 },
      { id: 'r-lead', name: 'Lead', code: null, is_system: false, is_active: true, permission_codes: [], user_count: 0 },
    ]),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjects: () => Promise.resolve({ items: [], total: 0 }),
}))

let currentUser: MeResponse
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: currentUser }) }))

function person(id: string, name: string, over: Partial<User> = {}): User {
  return {
    id,
    name,
    email: `${id}@x.co`,
    role: 'tester',
    role_id: 'r-tester',
    is_active: true,
    created_at: '',
    last_login_at: null,
    ...over,
  }
}

const USERS = [
  person('me', 'Me', { role: 'admin', role_id: 'r-admin' }),
  person('ann', 'Ann'),
  person('bo', 'Bo', { is_active: false }),
  person('gone', 'Gone', { erased_at: '2026-01-01', is_active: false }),
]

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter>
          <UsersRoles />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

function me(permissions: string[]): MeResponse {
  return { user_id: 'me', tenant_id: 't', email: 'me@x.co', name: 'Me', role: 'admin', permissions }
}

beforeEach(() => {
  listUsers.mockReset().mockResolvedValue(USERS)
  updateUser.mockReset().mockResolvedValue({})
  deactivateUser.mockReset().mockResolvedValue({})
  currentUser = me(['user.erase'])
})

const itemsOf = () => within(screen.getByRole('menu')).getAllByRole('menuitem').map((i) => i.textContent)

async function openRowMenu(name: string) {
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: `Actions for ${name}` }))
  return user
}

describe('Users page header (3.3)', () => {
  it('has one Add user button, not three', async () => {
    setup()
    expect(await screen.findByRole('button', { name: 'Add user' })).toBeInTheDocument()
    for (const old of ['Invite User', 'New User (set password directly)', 'Invite from CSV']) {
      expect(screen.queryByRole('button', { name: old })).toBeNull()
    }
  })

  it('lists Invite by email first, then CSV, then a password', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(await screen.findByRole('button', { name: 'Add user' }))
    expect(itemsOf()).toEqual(['Invite by email', 'Invite from CSV', 'Create with a password'])
  })

  it('Invite by email opens the invite dialog; Create with a password opens New User', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(await screen.findByRole('button', { name: 'Add user' }))
    await user.click(screen.getByRole('menuitem', { name: 'Invite by email' }))
    expect(await screen.findByRole('dialog', { name: 'Invite User' })).toBeInTheDocument()
  })

  it('Create with a password opens the New User dialog', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(await screen.findByRole('button', { name: 'Add user' }))
    await user.click(screen.getByRole('menuitem', { name: 'Create with a password' }))
    expect(await screen.findByRole('dialog', { name: 'New User' })).toBeInTheDocument()
  })
})

describe('Users page row menu (3.3)', () => {
  it('replaces the text buttons with one menu, Erase last and in red', async () => {
    setup()
    await openRowMenu('Ann')
    expect(itemsOf()).toEqual(['Reset password', 'Deactivate', 'Erase personal data'])
    const erase = screen.getByRole('menuitem', { name: 'Erase personal data' })
    expect(erase.className).toMatch(/destructive/)
    expect(screen.queryByRole('button', { name: 'Reset Password' })).toBeNull()
  })

  it('offers Activate instead of Deactivate for a deactivated person', async () => {
    setup()
    await openRowMenu('Bo')
    expect(itemsOf()).toEqual(['Reset password', 'Activate', 'Erase personal data'])
  })

  it('never offers you Deactivate or Erase on yourself', async () => {
    setup()
    await openRowMenu('Me')
    expect(itemsOf()).toEqual(['Reset password'])
  })

  it('has no menu at all for an erased account', async () => {
    setup()
    await screen.findByRole('button', { name: 'Actions for Ann' })
    expect(screen.queryByRole('button', { name: 'Actions for Gone' })).toBeNull()
  })

  it('leaves Erase out without the erase right', async () => {
    currentUser = me([])
    setup()
    await openRowMenu('Ann')
    expect(itemsOf()).toEqual(['Reset password', 'Deactivate'])
  })

  it('Deactivate still asks first, then deactivates', async () => {
    setup()
    const user = await openRowMenu('Ann')
    await user.click(screen.getByRole('menuitem', { name: 'Deactivate' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Deactivate Ann?')
    expect(deactivateUser).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'Deactivate user' }))
    await waitFor(() => expect(deactivateUser).toHaveBeenCalledWith('ann'))
  })
})

describe('Users page bulk actions (3.3)', () => {
  async function select(...names: string[]) {
    const user = userEvent.setup()
    for (const n of names) await user.click(await screen.findByRole('checkbox', { name: `Select ${n}` }))
    return user
  }

  it('shows the bar only while people are selected, with a count', async () => {
    setup()
    await screen.findByRole('checkbox', { name: 'Select Ann' })
    expect(screen.queryByRole('region', { name: 'Change the selected users' })).toBeNull()
    await select('Ann', 'Bo')
    expect(within(screen.getByRole('region', { name: 'Change the selected users' })).getByText('2 selected')).toBeInTheDocument()
  })

  it('deactivates the people who can be, skips the rest and says so', async () => {
    setup()
    const user = await select('Me', 'Ann', 'Bo')
    const bar = screen.getByRole('region', { name: 'Change the selected users' })
    await user.click(within(bar).getByRole('button', { name: 'Deactivate selected' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Deactivate 1 user?')
    expect(dialog).toHaveTextContent('2 will be skipped')
    await user.click(within(dialog).getByRole('button', { name: 'Deactivate users' }))
    await waitFor(() => expect(deactivateUser).toHaveBeenCalledTimes(1))
    expect(deactivateUser).toHaveBeenCalledWith('ann')
    expect(await screen.findByRole('status')).toHaveTextContent(
      '1 user deactivated. 2 skipped (Me: you cannot deactivate yourself; Bo: already deactivated).',
    )
  })

  it('keeps going when one person fails and names them', async () => {
    deactivateUser.mockImplementation((id: string) =>
      id === 'ann' ? Promise.reject(new Error('Cannot deactivate the last admin')) : Promise.resolve({}),
    )
    listUsers.mockResolvedValue([person('ann', 'Ann'), person('cy', 'Cy')])
    setup()
    const user = await select('Ann', 'Cy')
    await user.click(screen.getByRole('button', { name: 'Deactivate selected' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Deactivate users' }))
    await waitFor(() => expect(deactivateUser).toHaveBeenCalledTimes(2))
    expect(await screen.findByRole('alert')).toHaveTextContent('1 failed (Ann: Cannot deactivate the last admin)')
  })

  it('activates deactivated people', async () => {
    setup()
    const user = await select('Ann', 'Bo')
    await user.click(screen.getByRole('button', { name: 'Activate selected' }))
    await waitFor(() => expect(updateUser).toHaveBeenCalledWith('bo', { is_active: true }))
    expect(updateUser).toHaveBeenCalledTimes(1)
  })

  it('changes the role of the people who do not already have it, never your own', async () => {
    setup()
    const user = await select('Me', 'Ann', 'Bo')
    const bar = screen.getByRole('region', { name: 'Change the selected users' })
    await user.click(within(bar).getByRole('combobox', { name: 'Role for the selected users' }))
    await user.click(await screen.findByRole('option', { name: 'Lead' }))
    await user.click(within(bar).getByRole('button', { name: 'Apply role' }))
    await waitFor(() => expect(updateUser).toHaveBeenCalledTimes(2))
    expect(updateUser).toHaveBeenCalledWith('ann', { role_id: 'r-lead' })
    expect(updateUser).toHaveBeenCalledWith('bo', { role_id: 'r-lead' })
  })

  it('Clear selection hides the bar', async () => {
    setup()
    const user = await select('Ann')
    await user.click(screen.getByRole('button', { name: 'Clear selection' }))
    expect(screen.queryByRole('region', { name: 'Change the selected users' })).toBeNull()
  })
})
