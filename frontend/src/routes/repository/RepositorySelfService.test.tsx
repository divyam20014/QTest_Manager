// ADR-176: testers accept, decline and claim allocated work; allocation templates; the wizard's
// claim and template options.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { MyRunCase } from '@/api/myWork'
import type { AllocationTemplate, ClaimableItem } from '@/api/repositoryAllocation'
import { ToastProvider } from '@/lib/toast'
import { AllocatedActions, ClaimPanel } from '@/routes/mywork/AllocatedWork'
import type { useClaimableQuery } from '@/routes/mywork/useClaimable'

import { AllocationWizard } from './AllocationWizard'
import { TemplatesDialog } from './TemplatesDialog'

vi.setConfig({ testTimeout: 20_000 })

const api = vi.hoisted(() => ({
  acceptAllocatedItem: vi.fn(),
  declineAllocatedItem: vi.fn(),
  claimAllocatedItem: vi.fn(),
  listAllocationTemplates: vi.fn(),
  createAllocationTemplate: vi.fn(),
  deleteAllocationTemplate: vi.fn(),
  runAllocationTemplate: vi.fn(),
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

const template = (over: Partial<AllocationTemplate> = {}): AllocationTemplate => ({
  id: 't1',
  name: 'Weekly regression',
  description: 'Team A',
  body: {
    project_id: 'p1',
    priority: 'High',
    suites: [{ suite_id: 's1' }],
    test_case_ids: [],
    assignment: { strategy: 'round_robin', assignee_ids: ['u2'], manual: {} },
    skip_unavailable: false,
  },
  created_by: 'u1',
  created_by_name: 'Ana',
  created_at: '2026-12-01T00:00:00Z',
  ...over,
})

describe('TemplatesDialog', () => {
  beforeEach(() => {
    api.listAllocationTemplates.mockResolvedValue([template()])
    api.listProjects.mockResolvedValue({ items: [{ id: 'p1', name: 'Apex Motor', status: 'active' }], total: 1 })
  })

  it('runs a template again with a new name and dates', async () => {
    const user = userEvent.setup()
    const created = vi.fn()
    api.runAllocationTemplate.mockResolvedValue({ id: 'a9', group_id: null, group_size: 1, progress: { total: 3 } })
    renderUi(<TemplatesDialog canEdit onClose={() => {}} onCreated={created} />)
    expect(await screen.findByText('Weekly regression')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Use Weekly regression' }))
    const dialog = await screen.findByRole('dialog', { name: /Use “Weekly regression”/ })
    const submit = within(dialog).getByRole('button', { name: 'Allocate' })
    expect(submit).toBeDisabled() // needs a name
    await user.type(within(dialog).getByLabelText('Allocation name'), 'Week 49')
    await user.type(within(dialog).getByLabelText('Due date'), '2026-12-20')
    await user.click(submit)
    await waitFor(() => expect(created).toHaveBeenCalled())
    expect(api.runAllocationTemplate).toHaveBeenCalledWith('t1', {
      name: 'Week 49',
      project_id: 'p1',
      start_date: null,
      due_date: '2026-12-20',
    })
  })

  it('offers to leave out duplicates and tries again', async () => {
    const user = userEvent.setup()
    api.runAllocationTemplate.mockRejectedValueOnce(
      new ApiError("1 assignment(s) would duplicate open work: Tara already has TC_000001 open in 'Week 48'.", 'conflict', 409),
    )
    api.runAllocationTemplate.mockResolvedValueOnce({ id: 'a9', group_id: null, group_size: 1, progress: { total: 2 } })
    renderUi(<TemplatesDialog canEdit onClose={() => {}} onCreated={() => {}} />)
    await user.click(await screen.findByRole('button', { name: 'Use Weekly regression' }))
    const dialog = await screen.findByRole('dialog', { name: /Use “Weekly regression”/ })
    await user.type(within(dialog).getByLabelText('Allocation name'), 'Week 49')
    await user.click(within(dialog).getByRole('button', { name: 'Allocate' }))
    await user.click(await within(dialog).findByRole('checkbox', { name: /Leave out what a tester already has open/ }))
    await user.click(within(dialog).getByRole('button', { name: 'Allocate' }))
    await waitFor(() => expect(api.runAllocationTemplate).toHaveBeenCalledTimes(2))
    expect(api.runAllocationTemplate.mock.calls[1][1]).toMatchObject({ duplicates: 'skip' })
  })

  it('deletes a template after asking, and hides the controls from a viewer', async () => {
    const user = userEvent.setup()
    api.deleteAllocationTemplate.mockResolvedValue({ deleted: true })
    const { unmount } = renderUi(<TemplatesDialog canEdit onClose={() => {}} onCreated={() => {}} />)
    await user.click(await screen.findByRole('button', { name: 'Delete Weekly regression' }))
    expect(api.deleteAllocationTemplate).not.toHaveBeenCalled()
    await user.click(within(await screen.findByRole('dialog', { name: 'Delete this template?' })).getByRole('button', { name: 'Delete template' }))
    await waitFor(() => expect(api.deleteAllocationTemplate).toHaveBeenCalledWith('t1'))
    unmount()
    renderUi(<TemplatesDialog canEdit={false} onClose={() => {}} onCreated={() => {}} />)
    expect(await screen.findByText('Weekly regression')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Use / })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Delete / })).toBeNull()
  })
})

describe('AllocationWizard: claiming and templates', () => {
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

  it('opens test cases for claiming with a cap and saves the setup as a template', async () => {
    const user = userEvent.setup()
    api.createAllocation.mockResolvedValue({ id: 'a1', group_id: null, group_size: 1, progress: { total: 1 } })
    api.createAllocationTemplate.mockResolvedValue({})
    const created = vi.fn()
    renderUi(<AllocationWizard onClose={() => {}} onCreated={created} />)
    await user.click(await screen.findByRole('checkbox', { name: /Smoke pack/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await pick(user, 'Project', 'Apex Motor')
    await user.type(screen.getByLabelText(/Allocation name/), 'Open pool')
    await user.type(screen.getByLabelText('Due date'), '2026-12-20')
    await user.click(screen.getByRole('checkbox', { name: /claim unassigned test cases themselves/ }))
    await user.type(screen.getByLabelText(/Most open test cases one tester may hold/), '5')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    expect(await screen.findByText(/left without a tester, open for testers to claim/)).toBeInTheDocument()
    await user.type(screen.getByLabelText(/Save this setup as a template/), 'Open pool setup')
    await user.click(screen.getByRole('button', { name: 'Allocate' }))
    await waitFor(() => expect(created).toHaveBeenCalled())
    expect(api.createAllocation.mock.calls[0][0]).toMatchObject({ allow_claim: true, claim_cap: 5 })
    const saved = api.createAllocationTemplate.mock.calls[0][0]
    expect(saved.name).toBe('Open pool setup')
    expect(saved.body).toMatchObject({ project_id: 'p1', allow_claim: true, claim_cap: 5, suites: [{ suite_id: 's1' }] })
    expect(saved.body).not.toHaveProperty('name')
    expect(saved.body).not.toHaveProperty('due_date')
  })
})
