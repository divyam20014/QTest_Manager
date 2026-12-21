import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { TenantBranding } from '@/api/settings'
import { ToastProvider } from '@/lib/toast'

import { BrandingForm } from './BrandingCard'

const updateBranding = vi.fn()
vi.mock('@/api/settings', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/settings')>()),
  updateBranding: (...args: unknown[]) => updateBranding(...args),
}))

const base: TenantBranding = { display_name: 'Acme', primary_color: null, has_logo: false, primary_domain: null }

function setup(branding: TenantBranding) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <BrandingForm initial={branding} />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  updateBranding.mockReset()
  updateBranding.mockResolvedValue({ ...base, can_rename: false })
})

describe('BrandingForm application name (ADR-219)', () => {
  it('locks the display name and never sends it when renaming is not allowed', async () => {
    setup({ ...base, can_rename: false })
    expect(screen.getByLabelText('Display Name')).toBeDisabled()
    expect(screen.getByText(/set by the platform/i)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Save Branding' }))
    expect(updateBranding).toHaveBeenCalledTimes(1)
    expect(updateBranding.mock.calls[0][0]).not.toHaveProperty('display_name')
  })

  it('lets the admin edit and send the display name once a platform admin allows it', async () => {
    setup({ ...base, can_rename: true })
    const input = screen.getByLabelText('Display Name')
    expect(input).toBeEnabled()
    await userEvent.clear(input)
    await userEvent.type(input, 'Acme QA')
    await userEvent.click(screen.getByRole('button', { name: 'Save Branding' }))
    expect(updateBranding.mock.calls[0][0]).toMatchObject({ display_name: 'Acme QA' })
  })
})
