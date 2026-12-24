import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AuthProvider } from '@/lib/auth'
import { Login } from './Login'

const TENANT_ID = '11111111-1111-4111-8111-111111111111'
const TENANT_ID_B = '22222222-2222-4222-8222-222222222222'

function renderLogin() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/login']}>
        <AuthProvider>
          <Login />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function envelope(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ data, error: null }), { status })
}

function failure(code: string, message: string, status: number): Response {
  return new Response(JSON.stringify({ data: null, error: { code, message } }), { status })
}

type Handler = (body: Record<string, unknown>) => Response | Promise<Response>

function stubFetch(handlers: Partial<Record<'login' | 'resend', Handler>>) {
  const calls: { url: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/auth/me')) return failure('unauthorized', 'Not authenticated', 401)
      const body = init?.body ? (JSON.parse(init.body as string) as Record<string, unknown>) : {}
      calls.push({ url, body })
      if (url.endsWith('/auth/login') && handlers.login) return handlers.login(body)
      if (url.endsWith('/auth/resend-verification') && handlers.resend) return handlers.resend(body)
      throw new Error(`Unexpected fetch to ${url}`)
    }),
  )
  return calls
}

// 3.9: the email and the password are on one screen; this types the email.
async function enterEmail(user: ReturnType<typeof userEvent.setup>, email: string) {
  await waitFor(() => expect(screen.getByLabelText('Email')).toBeInTheDocument())
  await user.type(screen.getByLabelText('Email'), email)
}

describe('Login', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    localStorage.clear()
  })

  it('shows the email and the password together, with no Continue step', async () => {
    stubFetch({})
    renderLogin()
    expect(await screen.findByLabelText('Email')).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /continue to password/i })).toBeNull()
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('signs in from one screen without looking the address up first, then reaches MFA', async () => {
    const user = userEvent.setup()
    const calls = stubFetch({
      login: (body) => {
        expect(body).toMatchObject({ email: 'admin@horizon.com', password: 'AdminPassw0rd!' })
        expect(body).not.toHaveProperty('tenant_id')
        return envelope({ mfa_required: true, debug_code: '123456' })
      },
    })
    renderLogin()
    await enterEmail(user, 'admin@horizon.com')

    expect(calls).toHaveLength(0) // nothing about the address was sent yet

    await user.type(screen.getByLabelText('Password'), 'AdminPassw0rd!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText(/enter your verification code/i)).toBeInTheDocument()
    expect(await screen.findByText('123456')).toBeInTheDocument()
  })

  it('shows the organization picker only after the password was right, then signs in to the choice', async () => {
    const user = userEvent.setup()
    const calls = stubFetch({
      login: (body) =>
        body.tenant_id
          ? envelope({ mfa_required: true, debug_code: '654321' })
          : envelope({
              choose_tenant: [
                { tenant_id: TENANT_ID, tenant_name: 'Tenant A' },
                { tenant_id: TENANT_ID_B, tenant_name: 'Tenant B' },
              ],
            }),
    })
    renderLogin()
    await enterEmail(user, 'shared@example.com')
    await user.type(await screen.findByLabelText('Password'), 'SharedPassw0rd!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText(/choose which one to sign in to/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tenant B' }))

    expect(await screen.findByText(/enter your verification code/i)).toBeInTheDocument()
    expect(calls.at(-1)?.body).toMatchObject({
      tenant_id: TENANT_ID_B,
      email: 'shared@example.com',
      password: 'SharedPassw0rd!',
    })
    expect(localStorage.getItem('qth_remembered_tenants')).toContain(TENANT_ID_B)
  })

  it('shows the server message for a wrong password and stays on the password step', async () => {
    const user = userEvent.setup()
    stubFetch({
      login: () => failure('unauthorized', 'Invalid tenant, email, or password', 401),
    })
    renderLogin()
    await enterEmail(user, 'nobody@example.com')
    await user.type(await screen.findByLabelText('Password'), 'wrong')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('Invalid tenant, email, or password')).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toBeInTheDocument()
  })

  it('sends the remembered organization with the sign-in', async () => {
    const user = userEvent.setup()
    localStorage.setItem(
      'qth_remembered_tenants',
      JSON.stringify({ 'admin@horizon.com': { tenantId: TENANT_ID, tenantName: 'Horizon Mutual' } }),
    )
    const calls = stubFetch({ login: () => envelope({ mfa_required: true }) })
    renderLogin()
    await enterEmail(user, 'admin@horizon.com')

    expect(await screen.findByText('Horizon Mutual')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Password'), 'AdminPassw0rd!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByText(/enter your verification code/i)
    expect(calls[0].body).toMatchObject({ tenant_id: TENANT_ID })
  })

  it('"switch organization" forgets the remembered tenant so the next sign-in names none', async () => {
    const user = userEvent.setup()
    localStorage.setItem(
      'qth_remembered_tenants',
      JSON.stringify({ 'admin@horizon.com': { tenantId: TENANT_ID, tenantName: 'Stale Org' } }),
    )
    const calls = stubFetch({ login: () => envelope({ mfa_required: true }) })
    renderLogin()
    await enterEmail(user, 'admin@horizon.com')

    await user.click(await screen.findByRole('button', { name: /switch organization/i }))
    await user.type(screen.getByLabelText('Password'), 'AdminPassw0rd!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByText(/enter your verification code/i)
    expect(calls[0].body).not.toHaveProperty('tenant_id')
    expect(localStorage.getItem('qth_remembered_tenants')).not.toContain('Stale Org')
  })

  it('offers to resend the confirmation link when the email was never confirmed', async () => {
    const user = userEvent.setup()
    const calls = stubFetch({
      login: () => failure('email_not_verified', 'Confirm your email address first.', 403),
      resend: () => envelope({ sent: true }),
    })
    renderLogin()
    await enterEmail(user, 'new@example.com')
    await user.type(await screen.findByLabelText('Password'), 'FoundingAdmin1!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    await user.click(await screen.findByRole('button', { name: /send the confirmation link again/i }))
    expect(await screen.findByText(/new link is on its way/i)).toBeInTheDocument()
    expect(calls.at(-1)?.url).toContain('/auth/resend-verification')
    expect(calls.at(-1)?.body).toEqual({ email: 'new@example.com' })
  })

  it('links to the forgot-password page from the password step', async () => {
    const user = userEvent.setup()
    stubFetch({})
    renderLogin()
    await enterEmail(user, 'admin@horizon.com')
    expect(await screen.findByRole('link', { name: /forgot your password/i })).toHaveAttribute(
      'href',
      '/forgot-password',
    )
  })
})
