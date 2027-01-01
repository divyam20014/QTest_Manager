import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { DEFAULT_WORKSPACE_CONFIG } from '@/lib/workspaceConfig'

import { MobileTabBar } from './MobileNav'

const me: MeResponse = { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role: 'tester', permissions: [] }
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: me }) }))
vi.mock('@/api/defects', () => ({ getDefectStatusCounts: () => Promise.resolve({ counts: {}, total: 0 }) }))
vi.mock('@/api/myWork', () => ({
  getMyWorkSummary: () => Promise.resolve({ run_cases_total: 1, tasks_total: 2, reviews_total: 0 }),
}))
vi.mock('@/api/notifications', () => ({ getUnreadCount: () => Promise.resolve({ count: 0 }) }))

let config = DEFAULT_WORKSPACE_CONFIG
vi.mock('@/lib/workspaceConfig', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/workspaceConfig')>()),
  useWorkspaceConfig: () => ({ config, isLoading: false, isError: false }),
}))

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MobileTabBar moreOpen={false} onMore={() => {}} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('phone tab bar and the workspace defaults', () => {
  it('shows the four tabs and More by default, Test Runs in place of Defects (2.2)', () => {
    config = DEFAULT_WORKSPACE_CONFIG
    setup()
    for (const name of ['Dashboard', /^My Work/, 'Projects', 'Test Runs']) {
      expect(screen.getByRole('link', { name })).toBeInTheDocument()
    }
    expect(screen.queryByRole('link', { name: 'Defects' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Test Cases' })).toBeNull()
    expect(screen.getByRole('button', { name: /More/ })).toBeInTheDocument()
  })

  it('shows what is pending on My Work', async () => {
    config = DEFAULT_WORKSPACE_CONFIG
    setup()
    expect(await screen.findByRole('link', { name: /^My Work\s*, 3 pending$/ })).toBeInTheDocument()
  })

  it('drops a tab whose sidebar entry is hidden and keeps the rest', () => {
    config = { ...DEFAULT_WORKSPACE_CONFIG, sidebar: { order: [], hidden: ['test-runs'] } }
    setup()
    expect(screen.queryByRole('link', { name: 'Test Runs' })).toBeNull()
    expect(screen.getByRole('link', { name: 'Dashboard' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Projects' })).toBeInTheDocument()
    // Four columns are left (three tabs and More): a quarter each, less the edges and three gaps.
    expect(screen.getByTestId('tab-indicator').getAttribute('style')).toContain('calc(25% - 0.4375rem)')
  })
})
