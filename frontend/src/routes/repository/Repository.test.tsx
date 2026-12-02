// ADR-164: the repository screens (My Repository, Global Library, structure tree).
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { Hierarchy, RepoCase, RepoCaseSummary } from '@/api/repository'
import { ToastProvider } from '@/lib/toast'

import { GlobalLibraryTab } from './GlobalLibraryTab'
import { MyRepositoryTab } from './MyRepositoryTab'
import { RepositoryPage } from './RepositoryPage'

// These flows type into forms and open several dialogs; under a busy machine the 5 s default is too tight.
vi.setConfig({ testTimeout: 20_000 })

const api = {
  getHierarchy: vi.fn(),
  listRepoCases: vi.fn(),
  getRepoCase: vi.fn(),
  createRepoCase: vi.fn(),
  updateRepoCase: vi.fn(),
  bulkRepoCases: vi.fn(),
  createDomain: vi.fn(),
  deleteDomain: vi.fn(),
  copyFromGlobal: vi.fn(),
  listGlobalLibrary: vi.fn(),
  getGlobalFacets: vi.fn(),
  getGlobalLibraryCase: vi.fn(),
}
vi.mock('@/api/repository', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/repository')>()),
  getHierarchy: (...a: unknown[]) => api.getHierarchy(...a),
  listRepoCases: (...a: unknown[]) => api.listRepoCases(...a),
  getRepoCase: (...a: unknown[]) => api.getRepoCase(...a),
  createRepoCase: (...a: unknown[]) => api.createRepoCase(...a),
  updateRepoCase: (...a: unknown[]) => api.updateRepoCase(...a),
  bulkRepoCases: (...a: unknown[]) => api.bulkRepoCases(...a),
  createDomain: (...a: unknown[]) => api.createDomain(...a),
  deleteDomain: (...a: unknown[]) => api.deleteDomain(...a),
  copyFromGlobal: (...a: unknown[]) => api.copyFromGlobal(...a),
  listGlobalLibrary: (...a: unknown[]) => api.listGlobalLibrary(...a),
  getGlobalFacets: (...a: unknown[]) => api.getGlobalFacets(...a),
  getGlobalLibraryCase: (...a: unknown[]) => api.getGlobalLibraryCase(...a),
}))

let permissions: string[] = []
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'custom', permissions } }),
}))

const ALL = [
  'repository.view',
  'repository.create',
  'repository.edit',
  'repository.global.view',
  'repository.global.copy',
]

const hierarchy: Hierarchy = {
  domains: [{ id: 'd1', name: 'Banking', description: null, case_count: 2 }],
  products: [
    { id: 'p1', domain_id: 'd1', parent_id: null, name: 'Cards', description: null, case_count: 2 },
  ],
  modules: [
    { id: 'm1', product_id: 'p1', parent_id: null, name: 'Payments', description: null, case_count: 1 },
  ],
  unclassified_count: 0,
}

const summary = (over: Partial<RepoCaseSummary>): RepoCaseSummary => ({
  id: 'c1',
  display_id: 'TC_000001',
  title: 'Decline an expired card',
  priority: 'High',
  status: 'draft',
  test_type: null,
  severity: null,
  automation_status: 'Manual',
  domain: { id: 'd1', name: 'Banking' },
  product: { id: 'p1', name: 'Cards' },
  module: { id: 'm1', name: 'Payments' },
  source_global_case_id: null,
  source_global_version: null,
  version_number: 1,
  row_version: 1,
  created_at: '2026-11-30T00:00:00Z',
  archived_at: null,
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

/** The app's Select is a combobox: open it, then choose the option. */
async function pick(user: ReturnType<typeof userEvent.setup>, name: string | RegExp, option: string) {
  await user.click(screen.getByRole('combobox', { name }))
  await user.click(await screen.findByRole('option', { name: option }))
}

beforeEach(() => {
  vi.clearAllMocks()
  permissions = ALL
  api.getHierarchy.mockResolvedValue(hierarchy)
  api.listRepoCases.mockResolvedValue({
    items: [
      summary({}),
      summary({ id: 'c2', display_id: 'TC_000002', title: 'Approve a small loan', source_global_case_id: 'g1', source_global_version: 3 }),
    ],
    total: 2,
    page: 1,
    page_size: 25,
  })
})

describe('MyRepositoryTab', () => {
  it('shows the structure with counts and the cases with their location and source', async () => {
    renderUi(<MyRepositoryTab />)
    expect(await screen.findByText('Decline an expired card')).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Repository structure' })
    expect(within(nav).getByText('Banking')).toBeInTheDocument()
    expect(within(nav).getByText('Cards')).toBeInTheDocument()
    expect(within(nav).getByText('Payments')).toBeInTheDocument()
    expect(screen.getAllByText('Banking › Cards › Payments').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Library v3').length).toBeGreaterThan(0)
  })

  it('narrows the list to the chosen structure node', async () => {
    const user = userEvent.setup()
    renderUi(<MyRepositoryTab />)
    await screen.findByText('Decline an expired card')
    const nav = screen.getByRole('navigation', { name: 'Repository structure' })
    await user.click(within(nav).getByText('Cards'))
    await waitFor(() =>
      expect(api.listRepoCases).toHaveBeenLastCalledWith(expect.objectContaining({ product_id: 'p1' })),
    )
  })

  it('applies a bulk priority change to the selected cases only', async () => {
    const user = userEvent.setup()
    api.bulkRepoCases.mockResolvedValue({ succeeded: 1, failed: 0, items: [] })
    renderUi(<MyRepositoryTab />)
    await screen.findByText('Decline an expired card')
    await user.click(screen.getAllByRole('checkbox', { name: 'Select Decline an expired card' })[0])
    const bar = screen.getByRole('region', { name: 'Bulk actions' })
    expect(within(bar).getByText('1 selected')).toBeInTheDocument()
    await user.click(within(bar).getByRole('combobox', { name: 'Set priority for selected' }))
    await user.click(await screen.findByRole('option', { name: 'Critical' }))
    await waitFor(() =>
      expect(api.bulkRepoCases).toHaveBeenCalledWith({
        action: 'update',
        test_case_ids: ['c1'],
        priority: 'Critical',
      }),
    )
  })

  it('asks before deleting and then deletes the selected cases', async () => {
    const user = userEvent.setup()
    api.bulkRepoCases.mockResolvedValue({ succeeded: 1, failed: 0, items: [] })
    renderUi(<MyRepositoryTab />)
    await screen.findByText('Decline an expired card')
    await user.click(screen.getAllByRole('checkbox', { name: 'Select Decline an expired card' })[0])
    await user.click(within(screen.getByRole('region', { name: 'Bulk actions' })).getByRole('button', { name: 'Delete' }))
    expect(api.bulkRepoCases).not.toHaveBeenCalled()
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    await waitFor(() =>
      expect(api.bulkRepoCases).toHaveBeenCalledWith({ action: 'delete', test_case_ids: ['c1'] }),
    )
  })

  it('creates a test case in the chosen location', async () => {
    const user = userEvent.setup()
    api.createRepoCase.mockResolvedValue({} as RepoCase)
    renderUi(<MyRepositoryTab />)
    await screen.findByText('Decline an expired card')
    await user.click(screen.getByRole('button', { name: /New test case/ }))
    await pick(user, 'Domain', 'Banking')
    await pick(user, 'Product', 'Cards')
    await user.type(screen.getByLabelText('Title'), 'Reject a blocked card')
    await user.type(screen.getByLabelText('Action'), 'Pay with a blocked card')
    await user.type(screen.getAllByLabelText('Expected result').at(-1) as HTMLElement, 'Declined')
    await user.click(screen.getByRole('button', { name: 'Create test case' }))
    await waitFor(() => expect(api.createRepoCase).toHaveBeenCalledTimes(1))
    expect(api.createRepoCase.mock.calls[0][0]).toMatchObject({
      title: 'Reject a blocked card',
      priority: 'Medium',
      repo_domain_id: 'd1',
      repo_product_id: 'p1',
      repo_module_id: null,
      steps: [{ action: 'Pay with a blocked card', expected: 'Declined', test_data: null }],
    })
  })

  it('shows the server message when a case cannot be saved', async () => {
    const user = userEvent.setup()
    api.createRepoCase.mockRejectedValue(new ApiError('The product does not match the selected domain', 'validation_error', 422))
    renderUi(<MyRepositoryTab />)
    await screen.findByText('Decline an expired card')
    await user.click(screen.getByRole('button', { name: /New test case/ }))
    await user.type(screen.getByLabelText('Title'), 'Reject a blocked card')
    await user.type(screen.getByLabelText('Action'), 'Pay')
    await user.type(screen.getAllByLabelText('Expected result').at(-1) as HTMLElement, 'No')
    await user.click(screen.getByRole('button', { name: 'Create test case' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('does not match')
  })

  it('hides every change control from someone who may only view', async () => {
    permissions = ['repository.view']
    renderUi(<MyRepositoryTab />)
    await screen.findByText('Decline an expired card')
    expect(screen.queryByRole('button', { name: /New test case/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Domain/ })).toBeNull()
    expect(screen.queryByRole('checkbox', { name: /Select/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Rename Banking/ })).toBeNull()
  })

  it('adds a domain from the structure panel and refuses to delete without asking', async () => {
    const user = userEvent.setup()
    api.createDomain.mockResolvedValue({})
    api.deleteDomain.mockResolvedValue({ deleted: true })
    renderUi(<MyRepositoryTab />)
    await screen.findByText('Decline an expired card')
    await user.click(screen.getByRole('button', { name: /Domain/ }))
    await user.type(screen.getByLabelText('Name'), 'Insurance')
    await user.click(screen.getByRole('button', { name: 'Add' }))
    await waitFor(() => expect(api.createDomain).toHaveBeenCalledWith({ name: 'Insurance' }))

    await user.click(screen.getByRole('button', { name: 'Delete Banking' }))
    expect(api.deleteDomain).not.toHaveBeenCalled()
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(api.deleteDomain).toHaveBeenCalledWith('d1', true))
  })
})

describe('GlobalLibraryTab', () => {
  const libraryRow = {
    id: 'g1',
    display_id: 'GTC_000001',
    status: 'published',
    domain: 'Insurance',
    product: 'Motor',
    sub_product: null,
    module: 'Claims',
    submodule: null,
    title: 'File a total loss claim',
    priority: 'High',
    test_type: null,
    severity: null,
    automation_status: 'Manual',
    version_number: 2,
    step_count: 3,
    updated_at: '2026-11-30T00:00:00Z',
  }

  beforeEach(() => {
    api.listGlobalLibrary.mockResolvedValue({ items: [libraryRow], total: 1, page: 1, page_size: 25 })
    api.getGlobalFacets.mockResolvedValue({
      domains: [{ name: 'Insurance', count: 1 }],
      products: [{ domain: 'Insurance', name: 'Motor', count: 1 }],
      modules: [],
      priorities: [],
      test_types: [],
    })
  })

  it('copies the selected library cases into the repository', async () => {
    const user = userEvent.setup()
    api.copyFromGlobal.mockResolvedValue({ copied: 1, skipped: 0, items: [] })
    renderUi(<GlobalLibraryTab />)
    expect(await screen.findByText('File a total loss claim')).toBeInTheDocument()
    await user.click(screen.getAllByRole('checkbox', { name: 'Select File a total loss claim' })[0])
    await user.click(screen.getByRole('button', { name: /Copy to my repository/ }))
    await waitFor(() => expect(api.copyFromGlobal).toHaveBeenCalledWith({ global_case_ids: ['g1'] }))
    expect(await screen.findByText(/Copied 1/)).toBeInTheDocument()
  })

  it('opens a case read-only with its steps', async () => {
    const user = userEvent.setup()
    api.getGlobalLibraryCase.mockResolvedValue({
      ...libraryRow,
      current_version: {
        version_number: 2,
        title: 'File a total loss claim',
        description: 'Claim flow',
        priority: 'High',
        test_type: null,
        severity: null,
        automation_status: 'Manual',
        environment: null,
        requirement_ref: null,
        prerequisite: 'A policy exists',
        test_data: null,
        postconditions: null,
        expected_result: 'Claim registered',
        steps: [{ step_number: 1, action: 'Open the form', expected: 'Form opens', test_data: null }],
        published_at: null,
      },
    })
    renderUi(<GlobalLibraryTab />)
    await user.click(await screen.findByRole('button', { name: 'File a total loss claim' }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText('Open the form')).toBeInTheDocument()
    expect(within(dialog).getByText('A policy exists')).toBeInTheDocument()
    expect(within(dialog).queryByRole('textbox')).toBeNull() // nothing to edit
  })

  it('explains when the plan does not include the library', async () => {
    api.listGlobalLibrary.mockRejectedValue(new ApiError('plan', 'forbidden', 403))
    renderUi(<GlobalLibraryTab />)
    expect(await screen.findByText(/not part of your plan/)).toBeInTheDocument()
    expect(api.getGlobalFacets).not.toHaveBeenCalled()
  })

  it('offers no copy controls without the copy permission', async () => {
    permissions = ['repository.view', 'repository.global.view']
    renderUi(<GlobalLibraryTab />)
    await screen.findByText('File a total loss claim')
    expect(screen.queryByRole('checkbox', { name: /Select/ })).toBeNull()
  })
})

describe('RepositoryPage', () => {
  it('shows only the tabs the user may open, and no access for neither', async () => {
    permissions = ['repository.global.view']
    api.listGlobalLibrary.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 })
    api.getGlobalFacets.mockResolvedValue({ domains: [], products: [], modules: [], priorities: [], test_types: [] })
    const { unmount } = renderUi(<RepositoryPage />)
    expect(await screen.findByRole('tab', { name: 'Global Library' })).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'My Repository' })).toBeNull()
    unmount()

    permissions = []
    renderUi(<RepositoryPage />)
    expect(screen.queryByRole('tab')).toBeNull()
  })
})
