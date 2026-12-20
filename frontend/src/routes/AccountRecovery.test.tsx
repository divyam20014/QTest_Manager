import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ForgotPassword, ResetPassword, VerifyEmail } from './AccountRecovery'

function renderAt(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password/:token" element={<ResetPassword />} />
          <Route path="/verify-email/:token" element={<VerifyEmail />} />
          <Route path="/login" element={<p>login page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function stub(respond: (url: string, body: Record<string, unknown>) => Response) {
  const calls: { url: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      const body = init?.body ? (JSON.parse(init.body as string) as Record<string, unknown>) : {}
      calls.push({ url, body })
      return respond(url, body)
    }),
  )
  return calls
}

const ok = (data: unknown) => new Response(JSON.stringify({ data, error: null }), { status: 200 })
const invalid = () =>
  new Response(
    JSON.stringify({ data: null, error: { code: 'validation_error', message: 'This link is invalid or has expired. Request a new one.' } }),
    { status: 422 },
  )

describe('account recovery pages', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('forgot password: shows the same confirmation whatever the address', async () => {
    const user = userEvent.setup()
    const calls = stub(() => ok({ sent: true }))
    renderAt('/forgot-password')
    await user.type(screen.getByLabelText('Email'), 'anyone@example.com')
    await user.click(screen.getByRole('button', { name: 'Send reset link' }))

    expect(await screen.findByText(/if an account uses that address/i)).toBeInTheDocument()
    expect(calls[0].body).toEqual({ email: 'anyone@example.com' })
  })

  it('reset password: sends the link token with the new password and returns to sign in', async () => {
    const user = userEvent.setup()
    const calls = stub(() => ok({ reset: true }))
    renderAt('/reset-password/abc.def.ghi')
    await user.type(screen.getByLabelText('New password'), 'BrandNewPassw0rd!')
    await user.click(screen.getByRole('button', { name: 'Change password' }))

    expect(await screen.findByText(/password changed/i)).toBeInTheDocument()
    expect(calls[0].body).toEqual({ token: 'abc.def.ghi', new_password: 'BrandNewPassw0rd!' })
  })

  it('reset password: an invalid link shows the reason and a way to request a new one', async () => {
    const user = userEvent.setup()
    stub(() => invalid())
    renderAt('/reset-password/stale')
    await user.type(screen.getByLabelText('New password'), 'BrandNewPassw0rd!')
    await user.click(screen.getByRole('button', { name: 'Change password' }))

    expect(await screen.findByText(/invalid or has expired/i)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /request a new link/i })).toHaveAttribute('href', '/forgot-password')
  })

  it('verify email: confirms on arrival', async () => {
    const calls = stub(() => ok({ verified: true }))
    renderAt('/verify-email/tok.en.value')
    expect(await screen.findByText(/email confirmed/i)).toBeInTheDocument()
    expect(calls[0].body).toEqual({ token: 'tok.en.value' })
  })

  it('verify email: reports an expired link', async () => {
    stub(() => invalid())
    renderAt('/verify-email/old')
    expect(await screen.findByText(/invalid or has expired/i)).toBeInTheDocument()
  })
})
