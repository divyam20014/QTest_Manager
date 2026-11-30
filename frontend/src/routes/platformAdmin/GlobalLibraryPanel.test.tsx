// ADR-163: the Platform Admin global library panel.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { GlobalCaseDetail, GlobalCaseSummary, Plan } from '@/api/platformAdmin'
import { ToastProvider } from '@/lib/toast'

import { GlobalLibraryPanel } from './GlobalLibraryPanel'

// These flows type into forms and open several dialogs; under a busy machine the 5 s default is too tight.
vi.setConfig({ testTimeout: 20_000 })

const listGlobalCases = vi.fn()
const getGlobalCase = vi.fn()
const createGlobalCase = vi.fn()
const updateGlobalCase = vi.fn()
const publishGlobalCase = vi.fn()
const retireGlobalCase = vi.fn()
const restoreGlobalCase = vi.fn()
const listPlans = vi.fn()
const updatePlan = vi.fn()

vi.mock('@/api/platformAdmin', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/platformAdmin')>()),
  listGlobalCases: (...a: unknown[]) => listGlobalCases(...a),
  getGlobalCase: (...a: unknown[]) => getGlobalCase(...a),
  createGlobalCase: (...a: unknown[]) => createGlobalCase(...a),
  updateGlobalCase: (...a: unknown[]) => updateGlobalCase(...a),
  publishGlobalCase: (...a: unknown[]) => publishGlobalCase(...a),
  retireGlobalCase: (...a: unknown[]) => retireGlobalCase(...a),
  restoreGlobalCase: (...a: unknown[]) => restoreGlobalCase(...a),
  listPlans: (...a: unknown[]) => listPlans(...a),
  updatePlan: (...a: unknown[]) => updatePlan(...a),
}))

const row = (over: Partial<GlobalCaseSummary>): GlobalCaseSummary => ({
  id: 'c1',
  display_id: 'GTC_000001',
  status: 'draft',
  domain: 'Banking',
  product: 'Cards',
  sub_product: null,
  module: 'Payments',
  submodule: null,
  title: 'Decline an expired card',
  priority: 'High',
  test_type: 'Functional',
  severity: null,
  automation_status: 'Manual',
  version_number: 1,
  step_count: 2,
  updated_at: '2026-11-30T00:00:00Z',
  ...over,
})

const plan = (over: Partial<Plan>): Plan => ({
  id: 'p1',
  code: 'trial',
  name: 'Trial',
  seat_limit: null,
  storage_limit_mb: null,
  ai_monthly_request_limit: null,
  is_active: true,
  global_library_enabled: false,
  ...over,
})

const detail = (over: Partial<GlobalCaseDetail>): GlobalCaseDetail => ({
  id: 'c2',
  display_id: 'GTC_000002',
  status: 'published',
  domain: 'Banking',
  product: 'Cards',
  sub_product: null,
  module: null,
  submodule: null,
  current_version: {
    id: 'v1',
    version_number: 1,
    status: 'published',
    title: 'Published title here',
    description: '',
    priority: 'High',
    test_type: null,
    severity: null,
    automation_status: 'Manual',
    environment: null,
    requirement_ref: null,
    scenario_id: null,
    scenario_description: null,
    prerequisite: null,
    test_data: null,
    postconditions: null,
    expected_result: null,
    steps: [{ step_number: 1, action: 'Do it', expected: 'It works', test_data: null }],
    created_at: '2026-11-30T00:00:00Z',
    published_at: '2026-11-30T00:00:00Z',
  },
  draft_version: null,
  versions: [],
  created_at: '2026-11-30T00:00:00Z',
  updated_at: '2026-11-30T00:00:00Z',
  ...over,
})

function renderPanel() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <GlobalLibraryPanel />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  listPlans.mockResolvedValue([plan({}), plan({ id: 'p2', code: 'pro', name: 'Pro', global_library_enabled: true })])
})

describe('GlobalLibraryPanel', () => {
  it('lists cases with their position and status', async () => {
    listGlobalCases.mockResolvedValue({
      items: [row({}), row({ id: 'c3', display_id: 'GTC_000003', status: 'retired', title: 'Old retired case' })],
      total: 2,
      page: 1,
      page_size: 25,
    })
    renderPanel()
    expect(await screen.findByText('Decline an expired card')).toBeInTheDocument()
    expect(screen.getAllByText('Banking › Cards › Payments').length).toBeGreaterThan(0)
    expect(screen.getAllByText('draft').length).toBeGreaterThan(0)
    expect(screen.getAllByText('retired').length).toBeGreaterThan(0)
  })

  it('offers Publish only for a draft and publishes after confirmation', async () => {
    const user = userEvent.setup()
    listGlobalCases.mockResolvedValue({ items: [row({})], total: 1, page: 1, page_size: 25 })
    publishGlobalCase.mockResolvedValue(detail({}))
    renderPanel()

    await user.click(await screen.findByRole('button', { name: 'Publish' }))
    expect(publishGlobalCase).not.toHaveBeenCalled() // asks first
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/cannot be changed afterwards/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Publish' }))
    await waitFor(() => expect(publishGlobalCase).toHaveBeenCalledWith('c1'))
  })

  it('shows Retire for a published case and Restore for a retired one', async () => {
    listGlobalCases.mockResolvedValue({
      items: [
        row({ status: 'published' }),
        row({ id: 'c3', display_id: 'GTC_000003', status: 'retired', title: 'Old retired case' }),
      ],
      total: 2,
      page: 1,
      page_size: 25,
    })
    renderPanel()
    await screen.findByText('Decline an expired card')
    expect(screen.getAllByRole('button', { name: 'Retire' }).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('button', { name: 'Restore' }).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: 'Publish' })).toBeNull()
  })

  it('creates a case from the form', async () => {
    const user = userEvent.setup()
    listGlobalCases.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 })
    createGlobalCase.mockResolvedValue(detail({ status: 'draft' }))
    renderPanel()

    expect(await screen.findByText(/library is empty/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /New library case/ }))
    await user.type(screen.getByLabelText('Domain'), 'Insurance')
    await user.type(screen.getByLabelText('Title'), 'File a total loss claim')
    await user.type(screen.getByLabelText('Action'), 'Open the claim form')
    await user.type(screen.getAllByLabelText('Expected result').at(-1) as HTMLElement, 'Form opens')
    await user.click(screen.getByRole('button', { name: 'Save draft' }))

    await waitFor(() => expect(createGlobalCase).toHaveBeenCalledTimes(1))
    const sent = createGlobalCase.mock.calls[0][0]
    expect(sent).toMatchObject({
      domain: 'Insurance',
      title: 'File a total loss claim',
      product: null,
      priority: 'Medium',
      steps: [{ action: 'Open the claim form', expected: 'Form opens', test_data: null }],
    })
  })

  it('editing a published case warns that a new version is prepared', async () => {
    const user = userEvent.setup()
    listGlobalCases.mockResolvedValue({
      items: [row({ id: 'c2', display_id: 'GTC_000002', status: 'published' })],
      total: 1,
      page: 1,
      page_size: 25,
    })
    getGlobalCase.mockResolvedValue(detail({}))
    updateGlobalCase.mockResolvedValue(detail({}))
    renderPanel()

    await user.click(await screen.findByRole('button', { name: 'Edit' }))
    expect(await screen.findByText(/prepares version 2 as a draft/)).toBeInTheDocument()
    expect(screen.getByLabelText('Title')).toHaveValue('Published title here')
    await user.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(updateGlobalCase).toHaveBeenCalledTimes(1))
    expect(updateGlobalCase.mock.calls[0][0]).toBe('c2')
  })

  it('switches the library on for a plan', async () => {
    const user = userEvent.setup()
    listGlobalCases.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 })
    updatePlan.mockResolvedValue(plan({ global_library_enabled: true }))
    renderPanel()

    const trial = await screen.findByRole('checkbox', { name: /Trial/ })
    expect(trial).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: /Pro/ })).toBeChecked()
    await user.click(trial)
    await waitFor(() =>
      expect(updatePlan).toHaveBeenCalledWith('trial', { global_library_enabled: true }),
    )
  })
})
