import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { Settings } from './Settings'

const me = { user_id: 'u', tenant_id: 't', email: 'a@example.com', name: 'A', role: 'admin', permissions: [] } as MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
}))
vi.mock('@/api/settings', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/settings')>()),
  getSettings: () =>
    Promise.resolve({
      default_currency_code: 'USD',
      default_timezone: 'UTC',
      ai_enabled: false,
      ai_provider: 'none',
      ai_api_key_configured: false,
      ip_allowlist: [],
      primary_domain: null,
      testers_see_assigned_cases_only: false,
      reports_hidden_from_testers: false,
    }),
  getBranding: () =>
    Promise.resolve({ display_name: 'Acme', primary_color: null, has_logo: false, logo_content_type: null }),
}))

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter>
          <Settings />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const open = (name: string) => userEvent.click(screen.getByRole('tab', { name }))

beforeEach(() => vi.spyOn(console, 'error').mockImplementation(() => undefined))

describe('Settings tabs (ADR-191)', () => {
  // 3.10: the tab names stay, and each tab opens with one plain sentence saying what it is for.
  it.each([
    ['General', /organization.s name, currency, time zone and look/i],
    ['Fields', /the choices in dropdowns, what statuses are called and extra fields/i],
    ['Rules', /what testers see and the rules for test runs, defects and capacity/i],
    ['Integrations', /let other tools reach Q-Vera and switch on optional helpers/i],
    ['Plan & data', /your plan, exporting your data and scheduled reports/i],
  ])('the %s tab says what it is for', async (name, intro) => {
    setup()
    await open(name)
    expect(await screen.findByText(intro)).toBeInTheDocument()
  })

  it('has five tabs, each about one thing', () => {
    setup()
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'General',
      'Fields',
      'Rules',
      'Integrations',
      'Plan & data',
    ])
  })

  it('shows Organization Settings and Branding together under General', async () => {
    setup()
    expect(screen.getByText('Organization Settings')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: /Branding/ })).toBeInTheDocument()
  })

  it('splits the Fields tab into three titled groups', async () => {
    setup()
    await open('Fields')
    for (const group of ['Value lists', 'Status labels', 'Custom fields']) {
      expect(screen.getByRole('heading', { name: group })).toBeInTheDocument()
    }
    expect(screen.getByText('Defect Severities')).toBeInTheDocument()
    expect(screen.getByText('Test Case Custom Fields')).toBeInTheDocument()
  })

  it('puts behaviour rules together, away from plan and export', async () => {
    setup()
    await open('Rules')
    expect(await screen.findByRole('heading', { name: 'Tester Visibility' })).toBeInTheDocument()
    expect(screen.queryByText('Subscription')).not.toBeInTheDocument()
    await open('Plan & data')
    expect(screen.queryByRole('heading', { name: 'Tester Visibility' })).not.toBeInTheDocument()
  })
})
