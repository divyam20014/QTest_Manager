import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AuthProvider } from '@/lib/auth'
import { ProtectedRoute } from './ProtectedRoute'

function renderGate() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/']}>
        <AuthProvider>
          <ProtectedRoute />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const ME = {
  user_id: 'u1',
  tenant_id: 't1',
  email: 'tester@horizon.com',
  name: 'T',
  role: 'tester',
  permissions: [],
}

describe('forced password change', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('replaces the app with the change-password screen while the flag is set, then lets the app through', async () => {
    const user = userEvent.setup()
    let flagged = true
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString()
        calls.push(url)
        if (url.endsWith('/auth/me')) {
          return new Response(
            JSON.stringify({ data: { ...ME, must_change_password: flagged }, error: null }),
            { status: 200 },
          )
        }
        if (url.endsWith('/auth/change-password')) {
          expect(JSON.parse(init?.body as string)).toEqual({
            current_password: 'TempPassw0rd!1',
            new_password: 'MyOwnPassw0rd!1',
          })
          flagged = false
          return new Response(JSON.stringify({ data: { changed: true }, error: null }), { status: 200 })
        }
        throw new Error(`Unexpected fetch to ${url}`)
      }),
    )
    renderGate()

    expect(await screen.findByRole('heading', { name: /choose a new password/i })).toBeInTheDocument()
    await user.type(screen.getByLabelText(/current \(temporary\) password/i), 'TempPassw0rd!1')
    await user.type(screen.getByLabelText('New password'), 'MyOwnPassw0rd!1')
    await user.click(screen.getByRole('button', { name: 'Change password' }))

    await vi.waitFor(() =>
      expect(screen.queryByRole('heading', { name: /choose a new password/i })).not.toBeInTheDocument(),
    )
    expect(calls.some((u) => u.endsWith('/auth/change-password'))).toBe(true)
  })
})
