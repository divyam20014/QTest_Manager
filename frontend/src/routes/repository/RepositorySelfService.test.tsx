// ADR-176: testers accept, decline and claim allocated work; the wizard's
// claim and template options are gone.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { MyRunCase } from '@/api/myWork'
import type { ClaimableItem } from '@/api/repositoryAllocation'
import { ToastProvider } from '@/lib/toast'
import { AllocatedActions, ClaimPanel } from '@/routes/mywork/AllocatedWork'
import type { useClaimableQuery } from '@/routes/mywork/useClaimable'

import { AllocationWizard } from './AllocationWizard'

vi.setConfig({ testTimeout: 20_000 })

const api = vi.hoisted(() => ({
  acceptAllocatedItem: vi.fn(),
  declineAllocatedItem: vi.fn(),
  claimAllocatedItem: vi.fn(),
  listSuites: vi.fn(),
  getSuite: vi.fn(),
  previewAllocation: vi.fn(),
  createAllocation: vi.fn(),
  listEligibleTesters: vi.fn(),
  listRepoCases: vi.fn(),
  listProjects: vi.fn(),
}))

vi.mock('@/api/repositoryAllocation', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/api/repositoryAllocation')>()
  const names = Object.keys(api).filter((n) => n !== 'listRepoCases' && n !== 'listProjects')
  return { ...real, ...Object.fromEntries(names.map((n) => [n, (...a: unknown[]) => api[n as keyof typeof api](...a)])) }
})
vi.mock('@/api/repository', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/repository')>()),
  listRepoCases: (...a: unknown[]) => api.listRepoCases(...a),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjects: (...a: unknown[]) => api.listProjects(...a),
}))
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({
    user: { user_id: 'u1', role: 'custom', permissions: ['allocation.view', 'allocation.create', 'allocation.assign'] },
  }),
}))

function renderUi(ui: React.ReactElement) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <ToastProvider>{ui}</ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

async function pick(user: ReturnType<typeof userEvent.setup>, name: string | RegExp, option: string) {
  await user.click(screen.getByRole('combobox', { name }))
  await user.click(await screen.findByRole('option', { name: option }))
}

const runCase = (over: Partial<MyRunCase> = {}): MyRunCase => ({
  id: 'rc1',
  run_id: 'r1',
  run_name: 'Release 4',
  run_paused: false,
  project_id: 'p1',
  project_name: 'Apex Motor',
  test_case_id: 'pc1',
  test_case_display_id: 'TC_000101',
  title: 'Decline an expired card',
  status: 'pending',
  blocked_reason: null,
  started_at: null,
  due_date: null,
  overdue: false,
  allocation_id: 'a1',
  allocation_name: 'Release 4 regression',
  can_decline: true,
  accepted: false,
  ...over,
})

beforeEach(() => {
  vi.clearAllMocks()
})

describe('AllocatedActions', () => {
  it('accepts an allocated test case', async () => {
    const user = userEvent.setup()
    api.acceptAllocatedItem.mockResolvedValue({})
    renderUi(<AllocatedActions item={runCase()} />)
    await user.click(screen.getByRole('button', { name: 'Accept Decline an expired card' }))
    await waitFor(() => expect(api.acceptAllocatedItem).toHaveBeenCalledWith('rc1'))
  })

  it('shows Accepted once confirmed, and still allows declining until it is started', () => {
    renderUi(<AllocatedActions item={runCase({ accepted: true })} />)
    expect(screen.getByText('Accepted')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Accept / })).toBeNull()
    expect(screen.getByRole('button', { name: /^Decline / })).toBeInTheDocument()
  })

  it('offers nothing once the test case is started and accepted', () => {
    renderUi(<AllocatedActions item={runCase({ accepted: true, can_decline: false })} />)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.queryByText('Accepted')).toBeNull()
  })

  it('declines with a reason, and shows why a refusal happened', async () => {
    const user = userEvent.setup()
    api.declineAllocatedItem.mockRejectedValueOnce(new ApiError('You have already started this test case; ask your manager to move it to someone else', 'conflict', 409))
    api.declineAllocatedItem.mockResolvedValueOnce({})
    renderUi(<AllocatedActions item={runCase()} />)
    await user.click(screen.getByRole('button', { name: 'Decline Decline an expired card' }))
    const dialog = await screen.findByRole('dialog', { name: 'Decline this test case' })
    const submit = within(dialog).getByRole('button', { name: 'Decline' })
    expect(submit).toBeDisabled() // a reason is needed
    await user.type(within(dialog).getByLabelText('Reason'), 'On leave that week')
    await user.click(submit)
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('already started')
    await user.click(within(dialog).getByRole('button', { name: 'Decline' }))
    await waitFor(() => expect(api.declineAllocatedItem).toHaveBeenLastCalledWith('rc1', 'On leave that week'))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Decline this test case' })).toBeNull())
  })
})

describe('ClaimPanel', () => {
  const claimable = (over: Partial<ClaimableItem> = {}): ClaimableItem => ({
    run_case_id: 'rc9',
    allocation_id: 'a2',
    allocation_name: 'Open pool',
    project_id: 'p1',
    project_name: 'Apex Motor',
    priority: 'High',
    due_date: null,
    repo_display_id: 'TC_000009',
    title: 'Raise the card limit',
    held: 1,
    claim_cap: 2,
    ...over,
  })
  const query = (data: ClaimableItem[]) => ({ data }) as unknown as ReturnType<typeof useClaimableQuery>

  it('lists what can be claimed with the cap, and claims one', async () => {
    const user = userEvent.setup()
    api.claimAllocatedItem.mockResolvedValue({})
    renderUi(<ClaimPanel query={query([claimable()])} />)
    expect(screen.getByText(/you hold 1 of 2/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Claim Raise the card limit' }))
    await waitFor(() => expect(api.claimAllocatedItem).toHaveBeenCalledWith('rc9'))
  })

  it('says so when there is nothing to claim', () => {
    renderUi(<ClaimPanel query={query([])} />)
    expect(screen.getByText('Nothing to claim')).toBeInTheDocument()
  })
})

describe('AllocationWizard: no claiming or templates', () => {
  beforeEach(() => {
    api.listSuites.mockResolvedValue({
      items: [{ id: 's1', name: 'Smoke pack', description: null, collection: null, current_version: 1, case_count: 1, allocatable_count: 1, archived_at: null, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z' }],
      total: 1, page: 1, page_size: 50,
    })
    api.getSuite.mockResolvedValue({ cases: [] })
    api.listRepoCases.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
    api.listProjects.mockResolvedValue({ items: [{ id: 'p1', name: 'Apex Motor', status: 'active' }], total: 1 })
    api.listEligibleTesters.mockResolvedValue([])
    api.previewAllocation.mockResolvedValue({
      case_count: 1, excluded: [], copies_to_create: 1, copies_to_refresh: 0, copies_reused: 0, modules_to_create: 0,
      testers: [], unassigned: 1, warnings: [], allocations: 1,
    })
  })

  it('does not offer claiming or saving a template while allocating', async () => {
    const user = userEvent.setup()
    api.createAllocation.mockResolvedValue({ id: 'a1', group_id: null, group_size: 1, progress: { total: 1 } })
    const created = vi.fn()
    renderUi(<AllocationWizard onClose={() => {}} onCreated={created} />)
    await user.click(await screen.findByRole('checkbox', { name: /Smoke pack/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await pick(user, 'Project', 'Apex Motor')
    await user.type(screen.getByLabelText(/Allocation name/), 'Open pool')
    await user.type(screen.getByLabelText('Due date'), '2026-12-20')
    expect(screen.queryByRole('checkbox', { name: /claim unassigned test cases/ })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    expect(await screen.findByText(/1 will be left without a tester\./)).toBeInTheDocument()
    expect(screen.queryByLabelText(/Save this setup as a template/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Allocate' }))
    await waitFor(() => expect(created).toHaveBeenCalled())
    expect(api.createAllocation.mock.calls[0][0]).not.toHaveProperty('allow_claim')
  })
})
