// ADR-170: the repository overview.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { RepositoryAnalytics } from '@/api/repositoryAllocation'

import { OverviewTab } from './OverviewTab'

const api = vi.hoisted(() => ({ getRepositoryAnalytics: vi.fn() }))
vi.mock('@/api/repositoryAllocation', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/repositoryAllocation')>()),
  getRepositoryAnalytics: (...a: unknown[]) => api.getRepositoryAnalytics(...a),
}))

const repository: RepositoryAnalytics['repository'] = {
  total: 12,
  archived: 1,
  by_status: { draft: 2, ready_for_review: 3, approved: 6, deprecated: 1 },
  pending_approvals: 3,
  domains: [
    { domain_id: 'd1', name: 'Motor', count: 8 },
    { domain_id: null, name: 'Unclassified', count: 4 },
  ],
  health: { score: 75, no_steps: 2, no_expected_result: 1, stale: 0, stale_days: 180, unclassified: 4, deprecated: 1 },
  reuse: {
    allocated_cases: 3,
    never_allocated: 3,
    reuse_rate: 50,
    top: [{ test_case_id: 'c1', display_id: 'RTC-1', title: 'Decline an expired card', allocations: 2, projects: 2 }],
  },
}

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <OverviewTab />
    </QueryClientProvider>,
  )
}

describe('OverviewTab', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows repository figures and, with allocation access, the allocated work', async () => {
    api.getRepositoryAnalytics.mockResolvedValue({
      repository,
      allocation: {
        allocations: { active: 2, completed: 0, cancelled: 0 },
        cases: 10,
        progress: { pending: 4, in_progress: 1, passed: 3, failed: 1, blocked: 1, ignored: 0 },
        executed: 5,
        execution_percent: 50,
        pass_rate: 75,
        overdue: 2,
        unassigned: 1,
        requirement_coverage: { covered: 4, total: 10, percent: 40 },
        projects: [{ project: 'Apex Motor', cases: 10, executed: 5, passed: 3 }],
      },
    } satisfies RepositoryAnalytics)
    renderTab()
    expect(await screen.findByText('Pending approvals')).toBeInTheDocument()
    expect(screen.getAllByText('75%', { selector: 'p' })).toHaveLength(2) // health score and pass rate
    expect(screen.getByRole('list', { name: 'Test cases by domain' })).toHaveTextContent('Motor')
    expect(screen.getByText('Decline an expired card')).toBeInTheDocument()
    expect(screen.getByText('Allocated work')).toBeInTheDocument()
    expect(screen.getByText('1 unassigned')).toBeInTheDocument()
    expect(screen.getByText('Apex Motor (5 done)')).toBeInTheDocument()
  })

  it('leaves out the allocated work without allocation access', async () => {
    api.getRepositoryAnalytics.mockResolvedValue({ repository, allocation: null })
    renderTab()
    expect(await screen.findByText('Pending approvals')).toBeInTheDocument()
    expect(screen.queryByText('Allocated work')).not.toBeInTheDocument()
  })

  it('says so when the repository is empty or the load fails', async () => {
    api.getRepositoryAnalytics.mockResolvedValue({
      repository: { ...repository, total: 0 },
      allocation: null,
    })
    const first = renderTab()
    expect(await screen.findByText('The repository is empty')).toBeInTheDocument()
    first.unmount()
    api.getRepositoryAnalytics.mockRejectedValue(new Error('boom'))
    renderTab()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the overview.')
  })
})
