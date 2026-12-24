// 3.10: the permission matrix reads in plain language and can copy one role's permissions to another.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'
import { RolesPermissions } from './RolesPermissions'

vi.mock('@/api/roles', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/roles')>()),
  listPermissions: async () => [
    { code: 'repository.view', description: 'See the Test Library' },
    { code: 'defect.create', description: 'Log a defect' },
  ],
  listRoles: async () => [
    { id: 'r-mgr', name: 'Manager', code: 'manager', is_system: true, is_active: true, permission_codes: ['repository.view', 'defect.create'], user_count: 1 },
    { id: 'r-aud', name: 'Auditor', code: null, is_system: false, is_active: true, permission_codes: [], user_count: 0 },
  ],
}))
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'admin', permissions: ['user.manage'] } }),
}))
vi.mock('@/lib/useMediaQuery', () => ({ useIsMobile: () => false }))

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter>
          <RolesPermissions />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

describe('Permission matrix (3.10)', () => {
  it('groups under plain-language area names and leads each row with its description', async () => {
    renderPage()
    const table = await screen.findByRole('table', { name: 'Permission matrix' })
    expect(within(table).getByRole('button', { name: /Test Library/ })).toBeInTheDocument()
    expect(within(table).getByRole('button', { name: /Defects/ })).toBeInTheDocument()
    expect(within(table).getByText('See the Test Library')).toBeInTheDocument()
    // the code is still there, as the small second line
    expect(within(table).getByText('repository.view')).toBeInTheDocument()
  })

  it('copies the permissions of one role into another as an unsaved change', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByRole('table', { name: 'Permission matrix' })
    expect(screen.getByRole('checkbox', { name: 'Enable defect.create for Auditor' })).toHaveAttribute('aria-checked', 'false')

    await user.click(screen.getByRole('combobox', { name: 'Copy permissions from' }))
    await user.click(await screen.findByRole('option', { name: 'Manager' }))
    await user.click(screen.getByRole('combobox', { name: 'Copy permissions to' }))
    await user.click(await screen.findByRole('option', { name: 'Auditor' }))
    await user.click(screen.getByRole('button', { name: 'Copy permissions' }))

    expect(screen.getByRole('checkbox', { name: 'Disable defect.create for Auditor' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('checkbox', { name: 'Disable repository.view for Auditor' })).toHaveAttribute('aria-checked', 'true')
    // not saved yet: the person still has to press Save role
    expect(screen.getByRole('button', { name: 'Save role' })).toBeInTheDocument()
  })
})
