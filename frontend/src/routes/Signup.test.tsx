import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Signup } from './Signup'

function renderSignup() {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Signup />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Signup (3.9)', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('asks for the organization and the person only, with no insurance domain', async () => {
    renderSignup()
    expect(screen.queryByLabelText(/insurance domain/i)).toBeNull()
    expect(screen.getByLabelText('Organization Name')).toBeInTheDocument()
    expect(screen.getByLabelText('Your Name')).toBeInTheDocument()
    expect(screen.getByLabelText('Work Email')).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toBeInTheDocument()
  })

  it('creates the account without a primary_domain', async () => {
    const bodies: Record<string, unknown>[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) => {
        bodies.push(JSON.parse(init?.body as string))
        return new Response(JSON.stringify({ data: { verification_required: true }, error: null }), { status: 200 })
      }),
    )
    const user = userEvent.setup()
    renderSignup()
    await user.type(screen.getByLabelText('Organization Name'), 'Horizon Mutual')
    await user.type(screen.getByLabelText('Your Name'), 'Ada Admin')
    await user.type(screen.getByLabelText('Work Email'), 'ada@horizon.com')
    await user.type(screen.getByLabelText('Password'), 'AdminPassw0rd!')
    await user.click(screen.getByRole('button', { name: 'Create Account' }))
    await screen.findByText(/account created/i)
    expect(bodies[0]).not.toHaveProperty('primary_domain')
  })
})
