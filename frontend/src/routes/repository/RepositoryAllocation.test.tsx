// ADR-167 / ADR-168: suites, the allocation wizard, allocations and the workload view.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { AllocationDetail, AllocationSummary, SuiteDetail } from '@/api/repositoryAllocation'
import { ToastProvider } from '@/lib/toast'

import { AllocationWizard } from './AllocationWizard'
import { AllocationsTab } from './AllocationsTab'
import { SuitesTab } from './SuitesTab'
import { WorkloadTab } from './WorkloadTab'

// These flows type into forms and open several dialogs; under a busy machine the 5 s default is too tight.
vi.setConfig({ testTimeout: 20_000 })

const api = vi.hoisted(() => ({
  listSuites: vi.fn(),
  listCollections: vi.fn(),
  getSuite: vi.fn(),
  createSuite: vi.fn(),
  updateSuite: vi.fn(),
  setSuiteCases: vi.fn(),
  listSuiteVersions: vi.fn(),
  compareSuiteVersions: vi.fn(),
  restoreSuiteVersion: vi.fn(),
  archiveSuite: vi.fn(),
  restoreSuite: vi.fn(),
  listAllocations: vi.fn(),
  getAllocation: vi.fn(),
  previewAllocation: vi.fn(),
  createAllocation: vi.fn(),
  updateAllocation: vi.fn(),
  cancelAllocation: vi.fn(),
  getAllocationGroup: vi.fn(),
  cancelAllocationGroup: vi.fn(),
  assignAllocation: vi.fn(),
  reassignAllocation: vi.fn(),
  getAllocationHistory: vi.fn(),
  listEligibleTesters: vi.fn(),
  getWorkload: vi.fn(),
  listRepoCases: vi.fn(),
  getHierarchy: vi.fn(),
  listProjects: vi.fn(),
}))

vi.mock('@/api/repositoryAllocation', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/api/repositoryAllocation')>()
  const names = Object.keys(api).filter((n) => n !== 'listRepoCases' && n !== 'getHierarchy' && n !== 'listProjects')
  return { ...real, ...Object.fromEntries(names.map((n) => [n, (...a: unknown[]) => api[n as keyof typeof api](...a)])) }
})
vi.mock('@/api/repository', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/repository')>()),
  listRepoCases: (...a: unknown[]) => api.listRepoCases(...a),
  getHierarchy: (...a: unknown[]) => api.getHierarchy(...a),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjects: (...a: unknown[]) => api.listProjects(...a),
}))

let permissions: string[] = []
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'custom', permissions } }),
}))

const ALL = [
  'repository.view',
  'repository.suite.manage',
  'allocation.view',
  'allocation.create',
  'allocation.assign',
  'allocation.reassign',
]

const suiteSummary = {
  id: 's1',
  name: 'Smoke pack',
  description: 'Run before a release',
  collection: 'Packs',
  current_version: 2,
  case_count: 2,
  allocatable_count: 1,
  archived_at: null,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
}
const suiteDetail = (over: Partial<SuiteDetail> = {}): SuiteDetail => ({
  ...suiteSummary,
  version_number: 2,
  is_current: true,
  cases: [
    { position: 1, test_case_id: 'c1', display_id: 'TC_000001', title: 'Decline an expired card', priority: 'High', status: 'approved', problem: null, allocatable: true },
    { position: 2, test_case_id: 'c2', display_id: 'TC_000002', title: 'Approve a small loan', priority: 'Low', status: 'draft', problem: 'Not approved yet (draft)', allocatable: false },
  ],
  ...over,
})

const progress = { total: 4, pending: 2, in_progress: 0, passed: 1, failed: 1, blocked: 0, ignored: 0, unassigned: 1, overdue: 1 }
const allocationSummary = (over: Partial<AllocationSummary> = {}): AllocationSummary => ({
  id: 'a1',
  project_id: 'p1',
  project_name: 'Apex Motor',
  name: 'Release 4 regression',
  status: 'active',
  priority: 'High',
  start_date: null,
  due_date: '2026-12-20',
  test_run_id: 'r1',
  created_by_name: 'Ana',
  created_at: '2026-12-01T00:00:00Z',
  progress,
  testers: ['Tara', 'Tom'],
  group_id: null,
  allow_claim: false,
  claim_cap: null,
  completed_at: null,
  ...over,
})
const item = (over = {}) => ({
  id: 'i1',
  repo_case_id: 'c1',
  repo_display_id: 'TC_000001',
  title: 'Decline an expired card',
  repo_case_version: 1,
  repo_current_version: 1,
  suite_name: 'Smoke pack',
  suite_version: 2,
  project_case_id: 'pc1',
  run_case_id: 'rc1',
  status: 'pending',
  assignee_id: 'u2',
  assignee_name: 'Tara',
  due_date: '2026-12-20',
  overdue: false,
  assignments: 1,
  ...over,
})
const allocationDetail = (over: Partial<AllocationDetail> = {}): AllocationDetail => ({
  ...allocationSummary(),
  note: null,
  items: [
    item(),
    item({ id: 'i2', repo_case_id: 'c2', repo_display_id: 'TC_000002', title: 'Approve a small loan', assignee_id: null, assignee_name: null, repo_current_version: 2 }),
  ],
  excluded: [],
  copies_created: 0,
  copies_refreshed: 0,
  warnings: [],
  group_size: 1,
  ...over,
})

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

beforeEach(() => {
  vi.clearAllMocks()
  permissions = ALL
  api.listSuites.mockResolvedValue({ items: [suiteSummary], total: 1, page: 1, page_size: 50 })
  api.listCollections.mockResolvedValue([{ name: 'Packs', suite_count: 1 }, { name: null, suite_count: 2 }])
  api.getSuite.mockResolvedValue(suiteDetail())
  api.listSuiteVersions.mockResolvedValue([
    { version_number: 2, case_count: 2, note: 'Added loans', created_by_name: 'Ana', created_at: '2026-12-01T00:00:00Z' },
    { version_number: 1, case_count: 1, note: 'Created', created_by_name: 'Ana', created_at: '2026-11-30T00:00:00Z' },
  ])
  api.listRepoCases.mockResolvedValue({
    items: [
      { id: 'c1', display_id: 'TC_000001', title: 'Decline an expired card', status: 'approved' },
      { id: 'c3', display_id: 'TC_000003', title: 'Raise the card limit', status: 'approved' },
    ],
    total: 2,
    page: 1,
    page_size: 20,
  })
  api.getHierarchy.mockResolvedValue({
    // d2/pr2/m2 are a second, unrelated branch: picking a module there alongside the whole
    // d1 domain exercises two independent scopes, since m1 (under d1/pr1) would be locked
    // the moment d1 itself is chosen (ScopePicker's "a chosen parent covers its children").
    domains: [
      { id: 'd1', name: 'Banking', description: null, case_count: 5 },
      { id: 'd2', name: 'Retail', description: null, case_count: 4 },
    ],
    products: [
      { id: 'pr1', domain_id: 'd1', parent_id: null, name: 'Cards', description: null, case_count: 3 },
      { id: 'pr2', domain_id: 'd2', parent_id: null, name: 'Orders', description: null, case_count: 2 },
    ],
    modules: [
      { id: 'm1', product_id: 'pr1', parent_id: null, name: 'Payments', description: null, case_count: 2 },
      { id: 'm2', product_id: 'pr2', parent_id: null, name: 'Refunds', description: null, case_count: 1 },
    ],
    unclassified_count: 0,
  })
  api.listProjects.mockResolvedValue({ items: [{ id: 'p1', name: 'Apex Motor', status: 'active' }], total: 1 })
  api.listEligibleTesters.mockResolvedValue([
    { user_id: 'u2', name: 'Tara', email: 't@x.com', open_cases: 3, overdue: 1 },
    { user_id: 'u3', name: 'Tom', email: 'm@x.com', open_cases: 0, overdue: 0 },
  ])
})

describe('SuitesTab', () => {
  it('lists suites with how many of their cases can be allocated', async () => {
    renderUi(<SuitesTab />)
    expect(await screen.findByRole('button', { name: 'Smoke pack' })).toBeInTheDocument()
    expect(screen.getAllByText('2 (1 can be allocated)').length).toBeGreaterThan(0)
    expect(screen.getAllByText('v2').length).toBeGreaterThan(0)
  })

  it('creates a suite step by step: details, test cases in the chosen order, review', async () => {
    const user = userEvent.setup()
    api.createSuite.mockResolvedValue(suiteDetail())
    renderUi(<SuitesTab />)
    await user.click(await screen.findByRole('button', { name: /New suite/ }))
    // Step 1: the next step needs a name of at least 3 characters.
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
    await user.type(screen.getByLabelText('Name'), 'Regression pack')
    await user.type(screen.getByLabelText('Collection (optional)'), 'Packs')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    // Step 2: add test cases and order them.
    await user.click(await screen.findByRole('button', { name: 'Add Decline an expired card' }))
    await user.click(screen.getByRole('button', { name: 'Add Raise the card limit' }))
    await user.click(screen.getByRole('button', { name: 'Move TC_000003 Raise the card limit up' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    // Step 3: the summary, then the version note.
    const summary = await screen.findByLabelText('Suite summary')
    expect(within(summary).getByText('Regression pack')).toBeInTheDocument()
    expect(within(summary).getByText('2 (2 can be allocated now)')).toBeInTheDocument()
    await user.type(screen.getByLabelText(/Note for the version history/), 'First cut')
    await user.click(screen.getByRole('button', { name: 'Create suite' }))
    await waitFor(() => expect(api.createSuite).toHaveBeenCalledTimes(1))
    expect(api.createSuite.mock.calls[0][0]).toEqual({
      name: 'Regression pack',
      description: null,
      collection: 'Packs',
      test_case_ids: ['c3', 'c1'], // the order chosen on screen
      note: 'First cut',
    })
    // Done: the suite can be allocated straight away.
    expect(await screen.findByText(/was created/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Allocate this suite' })).toBeInTheDocument()
  })

  it('adds every test case shown with one click', async () => {
    const user = userEvent.setup()
    renderUi(<SuitesTab />)
    await user.click(await screen.findByRole('button', { name: /New suite/ }))
    await user.type(screen.getByLabelText('Name'), 'Everything')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(await screen.findByRole('button', { name: 'Add all 2 shown' }))
    expect(screen.getByText('In this suite (2)')).toBeInTheDocument()
    expect(screen.getAllByText('Added').length).toBe(2)
  })

  it('allocates a freshly created suite, opening the allocation on the next step', async () => {
    const user = userEvent.setup()
    api.createSuite.mockResolvedValue(suiteDetail())
    renderUi(<SuitesTab />)
    await user.click(await screen.findByRole('button', { name: /New suite/ }))
    await user.type(screen.getByLabelText('Name'), 'Regression pack')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(await screen.findByRole('button', { name: 'Add Decline an expired card' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    await user.click(screen.getByRole('button', { name: 'Create suite' }))
    await user.click(await screen.findByRole('button', { name: 'Allocate this suite' }))
    // The suite is already chosen: the wizard opens on Where and when.
    expect(await screen.findByRole('combobox', { name: 'Project' })).toBeInTheDocument()
  })

  it('allocates a suite from the list and shows where it was allocated', async () => {
    const user = userEvent.setup()
    api.listAllocations.mockResolvedValue({ items: [allocationSummary()], total: 1, page: 1, page_size: 25 })
    renderUi(<SuitesTab />)
    await user.click(await screen.findByRole('button', { name: 'Smoke pack' }))
    await user.click(await screen.findByRole('button', { name: 'Allocations' }))
    const list = await screen.findByLabelText('Suite allocations')
    expect(within(list).getByText('Release 4 regression')).toBeInTheDocument()
    expect(api.listAllocations).toHaveBeenCalledWith({ suite_id: 's1' })
    await user.click(screen.getByRole('button', { name: 'Allocate' }))
    expect(await screen.findByRole('combobox', { name: 'Project' })).toBeInTheDocument()
  })

  it('saves changed test cases as a new version, naming the version it read', async () => {
    const user = userEvent.setup()
    api.setSuiteCases.mockResolvedValue(suiteDetail({ current_version: 3 }))
    renderUi(<SuitesTab />)
    await user.click(await screen.findByRole('button', { name: 'Smoke pack' }))
    expect(await screen.findByText('Not approved yet (draft)')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove TC_000002 Approve a small loan' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.setSuiteCases).toHaveBeenCalledWith('s1', { test_case_ids: ['c1'], note: null, expected_version: 2 }),
    )
    expect(api.updateSuite).not.toHaveBeenCalled() // the name and description did not change
  })

  it('shows the version history and compares with the current version', async () => {
    const user = userEvent.setup()
    api.compareSuiteVersions.mockResolvedValue({
      from_version: 1,
      to_version: 2,
      added: [{ position: 2, test_case_id: 'c2', display_id: 'TC_000002', title: 'Approve a small loan', priority: null, status: null, problem: null, allocatable: true }],
      removed: [],
      reordered: false,
      unchanged: 1,
    })
    api.restoreSuiteVersion.mockResolvedValue(suiteDetail({ current_version: 3 }))
    renderUi(<SuitesTab />)
    await user.click(await screen.findByRole('button', { name: 'Smoke pack' }))
    await user.click(await screen.findByRole('button', { name: /Version history/ }))
    const diff = await screen.findByLabelText('Suite version comparison')
    expect(within(diff).getByText(/Added: TC_000002/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Restore version 1' }))
    await waitFor(() => expect(api.restoreSuiteVersion).toHaveBeenCalledWith('s1', 1))
  })

  it('offers no change controls without the manage permission', async () => {
    permissions = ['repository.view']
    const user = userEvent.setup()
    renderUi(<SuitesTab />)
    await user.click(await screen.findByRole('button', { name: 'Smoke pack' }))
    expect(await screen.findByRole('button', { name: 'Close' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Archive suite/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Add / })).toBeNull()
  })
})

describe('AllocationWizard', () => {
  async function toPlan(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole('checkbox', { name: /Smoke pack/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await pick(user, 'Project', 'Apex Motor')
    await user.type(screen.getByLabelText(/Allocation name/), 'Release 4 regression')
  }

  it('allocates a whole suite, round-robin, after reviewing', async () => {
    const user = userEvent.setup()
    api.previewAllocation.mockResolvedValue({
      case_count: 3,
      excluded: [],
      copies_to_create: 3,
      copies_to_refresh: 0,
      copies_reused: 0,
      modules_to_create: 1,
      testers: [
        { user_id: 'u2', name: 'Tara', given: 2, open_before: 3, open_after: 5 },
        { user_id: 'u3', name: 'Tom', given: 1, open_before: 0, open_after: 1 },
      ],
      unassigned: 0,
      warnings: [],
      allocations: 1,
    })
    api.createAllocation.mockResolvedValue(allocationDetail())
    const created = vi.fn()
    renderUi(<AllocationWizard onClose={() => {}} onCreated={created} />)

    await toPlan(user)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('radio', { name: /Share equally, in turn/ }))
    await user.click(await screen.findByRole('checkbox', { name: /Tara/ }))
    await user.click(screen.getByRole('checkbox', { name: /Tom/ }))
    await user.click(screen.getByRole('button', { name: 'Review' }))

    const review = await screen.findByLabelText('What will happen')
    expect(within(review).getByText('3 test cases will be allocated to the project.')).toBeInTheDocument()
    expect(within(review).getByText(/3 new copies in the project/)).toBeInTheDocument()
    expect(api.createAllocation).not.toHaveBeenCalled() // nothing saved by the review
    await user.click(screen.getByRole('button', { name: 'Allocate' }))
    await waitFor(() => expect(created).toHaveBeenCalled())
    expect(api.createAllocation.mock.calls[0][0]).toMatchObject({
      project_id: 'p1',
      name: 'Release 4 regression',
      priority: 'Medium',
      suites: [{ suite_id: 's1' }],
      test_case_ids: [],
      assignment: { strategy: 'round_robin', assignee_ids: ['u2', 'u3'], manual: {} },
      skip_unavailable: false,
    })
  })

  it('allocates a whole domain and a module to chosen testers', async () => {
    const user = userEvent.setup()
    api.previewAllocation.mockResolvedValue({
      case_count: 5,
      excluded: [],
      copies_to_create: 5,
      copies_to_refresh: 0,
      copies_reused: 0,
      modules_to_create: 2,
      testers: [{ user_id: 'u2', name: 'Tara', given: 5, open_before: 3, open_after: 8 }],
      unassigned: 0,
      warnings: [],
      allocations: 1,
    })
    api.createAllocation.mockResolvedValue(allocationDetail())
    const created = vi.fn()
    renderUi(<AllocationWizard onClose={() => {}} onCreated={created} />)
    const tree = await screen.findByLabelText('Repository structure')
    expect(within(tree).getByText(/product · 3 test cases/)).toBeInTheDocument()
    await user.click(within(tree).getByRole('checkbox', { name: 'domain Banking' }))
    await user.click(within(tree).getByRole('checkbox', { name: 'module Refunds' }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await pick(user, 'Project', 'Apex Motor')
    await user.type(screen.getByLabelText(/Allocation name/), 'Banking sweep')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('radio', { name: /Share equally, in turn/ }))
    await user.click(await screen.findByRole('checkbox', { name: /Tara/ }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    await screen.findByLabelText('What will happen')
    await user.click(screen.getByRole('button', { name: 'Allocate' }))
    await waitFor(() => expect(created).toHaveBeenCalled())
    expect(api.createAllocation.mock.calls[0][0]).toMatchObject({
      scopes: [
        { level: 'domain', id: 'd1' },
        { level: 'module', id: 'm2' },
      ],
      suites: [],
      test_case_ids: [],
      assignment: { strategy: 'round_robin', assignee_ids: ['u2'] },
    })
  })

  it('gives the whole set to each chosen tester and says so in the review', async () => {
    const user = userEvent.setup()
    api.previewAllocation.mockResolvedValue({
      case_count: 2,
      excluded: [],
      copies_to_create: 1,
      copies_to_refresh: 0,
      copies_reused: 0,
      modules_to_create: 0,
      testers: [
        { user_id: 'u2', name: 'Tara', given: 1, open_before: 3, open_after: 4 },
        { user_id: 'u3', name: 'Tom', given: 1, open_before: 0, open_after: 1 },
      ],
      unassigned: 0,
      warnings: [],
      allocations: 2,
    })
    api.createAllocation.mockResolvedValue(allocationDetail({ group_id: 'g1', group_size: 2 }))
    const created = vi.fn()
    renderUi(<AllocationWizard onClose={() => {}} onCreated={created} />)
    await toPlan(user)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('radio', { name: /Everyone does all of them/ }))
    expect(screen.getByRole('button', { name: 'Review' })).toBeDisabled() // needs testers
    await user.click(await screen.findByRole('checkbox', { name: /Tara/ }))
    await user.click(screen.getByRole('checkbox', { name: /Tom/ }))
    await user.click(screen.getByRole('button', { name: 'Review' }))

    const review = await screen.findByLabelText('What will happen')
    expect(within(review).getByText(/given in full to each of 2 testers/)).toBeInTheDocument()
    expect(within(review).getByText(/2 test runs are created, one per tester/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Allocate' }))
    await waitFor(() => expect(created).toHaveBeenCalled())
    expect(api.createAllocation.mock.calls[0][0]).toMatchObject({
      assignment: { strategy: 'each', assignee_ids: ['u2', 'u3'], manual: {} },
    })
  })

  it('allocates only some cases of a suite', async () => {
    const user = userEvent.setup()
    api.previewAllocation.mockResolvedValue({
      case_count: 1, excluded: [], copies_to_create: 1, copies_to_refresh: 0, copies_reused: 0,
      modules_to_create: 0, testers: [], unassigned: 1, warnings: [],
    })
    renderUi(<AllocationWizard onClose={() => {}} onCreated={() => {}} />)
    await user.click(await screen.findByRole('checkbox', { name: /Smoke pack/ }))
    await user.click(screen.getByRole('button', { name: /Whole suite/ }))
    const second = await screen.findByRole('checkbox', { name: /Approve a small loan/ })
    await user.click(second) // untick one
    expect(screen.getByRole('button', { name: /1 chosen/ })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await pick(user, 'Project', 'Apex Motor')
    await user.type(screen.getByLabelText(/Allocation name/), 'Part of the pack')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    await screen.findByLabelText('What will happen')
    expect(api.previewAllocation.mock.calls[0][0].suites).toEqual([{ suite_id: 's1', test_case_ids: ['c1'] }])
  })

  it('shows what was left out and offers to skip unavailable test cases', async () => {
    const user = userEvent.setup()
    api.previewAllocation.mockRejectedValueOnce(
      new ApiError('1 test case(s) cannot be allocated: TC_000002: Not approved yet (draft).', 'conflict', 409),
    )
    api.previewAllocation.mockResolvedValueOnce({
      case_count: 1,
      excluded: [{ test_case_id: 'c2', display_id: 'TC_000002', message: 'Not approved yet (draft)' }],
      copies_to_create: 1, copies_to_refresh: 0, copies_reused: 0, modules_to_create: 0,
      testers: [], unassigned: 1, warnings: ['Tom would have 41 open test cases (more than 40).'],
    })
    renderUi(<AllocationWizard onClose={() => {}} onCreated={() => {}} />)
    await toPlan(user)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('cannot be allocated')
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.click(await screen.findByRole('checkbox', { name: /Leave out test cases that cannot be allocated/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    expect(await screen.findByText(/Left out:/)).toBeInTheDocument()
    expect(screen.getByText(/TC_000002: Not approved yet \(draft\)/)).toBeInTheDocument()
    expect(screen.getByText(/Tom would have 41 open/)).toBeInTheDocument()
    expect(api.previewAllocation.mock.calls[1][0].skip_unavailable).toBe(true)
  })

  it('offers to leave out what a tester already has open, and asks again', async () => {
    const user = userEvent.setup()
    api.previewAllocation.mockRejectedValueOnce(
      new ApiError("1 assignment(s) would duplicate open work: Tara already has TC_000001 open in 'Sprint one'. Leave those out, or allow the duplicates.", 'conflict', 409),
    )
    api.previewAllocation.mockResolvedValueOnce({
      case_count: 1, excluded: [], copies_to_create: 0, copies_to_refresh: 0, copies_reused: 1, modules_to_create: 0,
      testers: [], unassigned: 1, warnings: ['1 assignment(s) were left out because the tester already has that test case open.'], allocations: 1,
    })
    renderUi(<AllocationWizard onClose={() => {}} onCreated={() => {}} />)
    await toPlan(user)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('would duplicate open work')
    expect(api.previewAllocation.mock.calls[0][0].duplicates).toBe('block')
    await user.click(screen.getByRole('checkbox', { name: /Leave out what a tester already has open/ }))
    await user.click(screen.getByRole('button', { name: 'Review' }))
    expect(await screen.findByText(/were left out because the tester already has that test case open/)).toBeInTheDocument()
    expect(api.previewAllocation.mock.calls[1][0].duplicates).toBe('skip')
  })

  it('cannot go on without a project, a name or any tester for a sharing strategy', async () => {
    const user = userEvent.setup()
    renderUi(<AllocationWizard onClose={() => {}} onCreated={() => {}} />)
    expect(await screen.findByRole('button', { name: 'Next' })).toBeDisabled() // nothing chosen
    await user.click(await screen.findByRole('checkbox', { name: /Smoke pack/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled() // no project or name yet
    await pick(user, 'Project', 'Apex Motor')
    await user.type(screen.getByLabelText(/Allocation name/), 'Ab')
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled() // too short
    await user.type(screen.getByLabelText(/Allocation name/), 'c')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('radio', { name: /Share equally/ }))
    expect(screen.getByRole('button', { name: 'Review' })).toBeDisabled() // no tester ticked
  })

  it('does not offer to assign testers without the assign permission', async () => {
    permissions = ['repository.view', 'allocation.view', 'allocation.create']
    const user = userEvent.setup()
    renderUi(<AllocationWizard onClose={() => {}} onCreated={() => {}} />)
    await user.click(await screen.findByRole('checkbox', { name: /Smoke pack/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await pick(user, 'Project', 'Apex Motor')
    await user.type(screen.getByLabelText(/Allocation name/), 'No testers')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByText(/You can allocate but not assign testers/)).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Share equally/ })).toBeDisabled()
  })
})

describe('AllocationsTab', () => {
  beforeEach(() => {
    api.listAllocations.mockResolvedValue({ items: [allocationSummary()], total: 1, page: 1, page_size: 25 })
    api.getAllocation.mockResolvedValue(allocationDetail())
    api.getAllocationHistory.mockResolvedValue([])
  })

  it('lists allocations with progress, testers and the due date', async () => {
    renderUi(<AllocationsTab />)
    expect(await screen.findByRole('button', { name: 'Release 4 regression' })).toBeInTheDocument()
    expect(screen.getAllByText(/2\/4 done · 1 failed · 1 overdue/).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Tara, Tom').length).toBeGreaterThan(0)
    expect(screen.getAllByRole('progressbar', { name: 'Release 4 regression progress' })[0]).toHaveAttribute('aria-valuenow', '50')
  })

  it('opens an allocation, flags a newer repository version and assigns the unassigned', async () => {
    const user = userEvent.setup()
    api.assignAllocation.mockResolvedValue({ changed: 1, skipped: [], allocation: allocationDetail() })
    renderUi(<AllocationsTab />)
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    const table = await screen.findByRole('table', { name: 'Allocated test cases' })
    expect(within(table).getByText('v2 available')).toBeInTheDocument()
    expect(within(table).getAllByText('Nobody').length).toBe(1)
    await user.click(screen.getByRole('button', { name: 'Assign 1 unassigned' }))
    const dialog = await screen.findByRole('dialog', { name: 'Assign test cases' })
    await user.click(within(dialog).getByRole('checkbox', { name: /Tom/ }))
    await user.click(within(dialog).getByRole('button', { name: 'Assign' }))
    await waitFor(() =>
      expect(api.assignAllocation).toHaveBeenCalledWith('a1', {
        assignment: { strategy: 'round_robin', assignee_ids: ['u3'], manual: {} },
      }),
    )
  })

  it('assigns and edits inside the one drawer, never in a dialog stacked on it (3.8b)', async () => {
    const user = userEvent.setup()
    renderUi(<AllocationsTab />)
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    await screen.findByRole('table', { name: 'Allocated test cases' })
    expect(screen.getAllByRole('dialog')).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Assign 1 unassigned' }))
    const panel = await screen.findByRole('dialog', { name: 'Assign test cases' })
    expect(screen.getAllByRole('dialog')).toHaveLength(1)
    expect(within(panel).queryByRole('table', { name: 'Allocated test cases' })).toBeNull()

    // Cancel goes back to the allocation, in the same drawer.
    await user.click(within(panel).getByRole('button', { name: 'Cancel' }))
    expect(await screen.findByRole('table', { name: 'Allocated test cases' })).toBeInTheDocument()
    expect(screen.getAllByRole('dialog')).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Edit' }))
    expect(await screen.findByRole('dialog', { name: 'Edit allocation' })).toBeInTheDocument()
    expect(screen.getAllByRole('dialog')).toHaveLength(1)
  })

  it('reassigns the selected test cases with a reason', async () => {
    const user = userEvent.setup()
    api.reassignAllocation.mockResolvedValue({ changed: 1, skipped: [], allocation: allocationDetail() })
    renderUi(<AllocationsTab />)
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Select Decline an expired card' }))
    await user.click(screen.getByRole('button', { name: 'Reassign 1 selected' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reassign test cases' })
    await user.click(within(dialog).getByRole('checkbox', { name: /Tom/ }))
    await user.type(within(dialog).getByLabelText(/Reason/), 'Tara is on leave')
    await user.click(within(dialog).getByRole('button', { name: 'Reassign' }))
    await waitFor(() =>
      expect(api.reassignAllocation).toHaveBeenCalledWith('a1', {
        item_ids: ['i1'],
        assignment: { strategy: 'round_robin', assignee_ids: ['u3'], manual: {} },
        reason: 'Tara is on leave',
      }),
    )
  })

  it('marks a completed allocation read-only and can filter for completed ones', async () => {
    const user = userEvent.setup()
    api.listAllocations.mockResolvedValue({
      items: [allocationSummary({ status: 'completed', completed_at: '2026-12-05T00:00:00Z' })],
      total: 1, page: 1, page_size: 25,
    })
    api.getAllocation.mockResolvedValue(allocationDetail({ status: 'completed', completed_at: '2026-12-05T00:00:00Z' }))
    renderUi(<AllocationsTab />)
    await pick(user, 'Status', 'Completed')
    await waitFor(() => expect(api.listAllocations).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'completed' })))
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    await screen.findByRole('table', { name: 'Allocated test cases' })
    expect(screen.queryByRole('button', { name: 'Cancel allocation' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Reassign/ })).toBeNull()
  })

  it('asks before cancelling, and offers no changes to a cancelled allocation', async () => {
    const user = userEvent.setup()
    api.cancelAllocation.mockResolvedValue(allocationDetail({ status: 'cancelled' }))
    const { unmount } = renderUi(<AllocationsTab />)
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    await user.click(await screen.findByRole('button', { name: 'Cancel allocation' }))
    expect(api.cancelAllocation).not.toHaveBeenCalled()
    await user.click(within(await screen.findByRole('dialog', { name: 'Cancel this allocation?' })).getByRole('button', { name: 'Cancel allocation' }))
    await waitFor(() => expect(api.cancelAllocation).toHaveBeenCalledWith('a1'))
    unmount()

    api.getAllocation.mockResolvedValue(allocationDetail({ status: 'cancelled' }))
    renderUi(<AllocationsTab />)
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    await screen.findByRole('table', { name: 'Allocated test cases' })
    expect(screen.queryByRole('button', { name: 'Cancel allocation' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Reassign/ })).toBeNull()
  })

  it('opens a group, shows each tester\'s progress and cancels the whole group after asking', async () => {
    const user = userEvent.setup()
    const member = (id: string, tester: string) =>
      allocationSummary({ id, name: `Login - ${tester}`, group_id: 'g1', testers: [tester] })
    api.listAllocations.mockResolvedValue({ items: [member('a1', 'Tara'), member('a2', 'Tom')], total: 2, page: 1, page_size: 25 })
    api.getAllocationGroup.mockResolvedValue({
      id: 'g1',
      name: 'Login',
      project_id: 'p1',
      project_name: 'Apex Motor',
      created_by_name: 'Ana',
      created_at: '2026-12-01T00:00:00Z',
      status: 'active',
      case_count: 4,
      progress: { ...progress, total: 8 },
      members: [member('a1', 'Tara'), member('a2', 'Tom')],
    })
    api.cancelAllocationGroup.mockResolvedValue({ status: 'cancelled' })
    renderUi(<AllocationsTab />)
    await user.click((await screen.findAllByRole('button', { name: 'Part of a group' }))[0])
    const table = await screen.findByRole('table', { name: 'Testers in this group' })
    expect(within(table).getByText('Tara')).toBeInTheDocument()
    expect(within(table).getByText('Tom')).toBeInTheDocument()
    expect(screen.getByText(/4 test cases given in full to 2 testers/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Cancel the whole group' }))
    expect(api.cancelAllocationGroup).not.toHaveBeenCalled()
    await user.click(within(await screen.findByRole('dialog', { name: 'Cancel every allocation in this group?' })).getByRole('button', { name: 'Cancel the group' }))
    await waitFor(() => expect(api.cancelAllocationGroup).toHaveBeenCalledWith('g1'))
  })

  it('shows the assignment history', async () => {
    const user = userEvent.setup()
    api.getAllocationHistory.mockResolvedValue([
      { item_id: 'i1', repo_display_id: 'TC_000001', title: 'x', assignee_name: 'Tara', assigned_by_name: 'Ana', assigned_at: '2026-12-01T10:00:00Z', ended_at: '2026-12-02T10:00:00Z', end_reason: 'reassigned', reason: 'On leave' },
    ])
    renderUi(<AllocationsTab />)
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    await user.click(await screen.findByRole('button', { name: 'Assignment history' }))
    const list = await screen.findByRole('list', { name: 'Assignment history' })
    expect(list).toHaveTextContent(/TC_000001 to Tara by Ana.*reassigned.*On leave/)
  })

  it('hides the creation and assignment controls from a viewer', async () => {
    permissions = ['repository.view', 'allocation.view']
    const user = userEvent.setup()
    renderUi(<AllocationsTab />)
    expect(screen.queryByRole('button', { name: /New allocation/ })).toBeNull()
    await user.click(await screen.findByRole('button', { name: 'Release 4 regression' }))
    await screen.findByRole('table', { name: 'Allocated test cases' })
    expect(screen.queryByRole('button', { name: /^Assign \d/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Reassign/ })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull()
  })
})

describe('WorkloadTab', () => {
  it('shows the load per tester and marks a heavy one', async () => {
    api.getWorkload.mockResolvedValue({
      warn_over: 40,
      testers: [
        { user_id: 'u2', name: 'Tara', projects: ['Apex Motor'], open_cases: 45, in_progress: 2, overdue: 3, due_this_week: 5, completed_30d: 12, allocations: 2 },
        { user_id: 'u3', name: 'Tom', projects: [], open_cases: 0, in_progress: 0, overdue: 0, due_this_week: 0, completed_30d: 0, allocations: 0 },
      ],
    })
    renderUi(<WorkloadTab />)
    expect((await screen.findAllByText('Tara')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('45 · heavy').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Tom').length).toBeGreaterThan(0)
    expect(api.getWorkload).toHaveBeenCalledWith(undefined)
  })

  it('narrows to one project', async () => {
    const user = userEvent.setup()
    api.getWorkload.mockResolvedValue({ warn_over: 40, testers: [] })
    renderUi(<WorkloadTab />)
    expect(await screen.findByText('No assigned work')).toBeInTheDocument()
    await pick(user, 'Project', 'Apex Motor')
    await waitFor(() => expect(api.getWorkload).toHaveBeenLastCalledWith('p1'))
  })
})
