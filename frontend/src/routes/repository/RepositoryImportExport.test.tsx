// ADR-166: the repository import wizard, import and export history, and exporting.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { RepoImportPreview } from '@/api/repositoryIo'
import { ToastProvider } from '@/lib/toast'

import { ImportExportTab } from './ImportExportTab'
import { RepositoryImportWizard } from './RepositoryImportWizard'
import { useRepositoryExport } from './useRepositoryExport'

// These flows type into forms and open several dialogs; under a busy machine the 5 s default is too tight.
vi.setConfig({ testTimeout: 20_000 })

const api = vi.hoisted(() => ({
  previewRepoImport: vi.fn(),
  fetchRepoPreviewRows: vi.fn(),
  commitRepoImport: vi.fn(),
  getRepoImportJob: vi.fn(),
  listRepoImportHistory: vi.fn(),
  listRepoExportHistory: vi.fn(),
  requestRepoExport: vi.fn(),
  getRepoExport: vi.fn(),
  getHierarchy: vi.fn(),
}))
const downloads = vi.hoisted(() => ({ downloadFile: vi.fn() }))

vi.mock('@/api/repositoryIo', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/api/repositoryIo')>()
  return {
    ...real,
    previewRepoImport: (...a: unknown[]) => api.previewRepoImport(...a),
    fetchRepoPreviewRows: (...a: unknown[]) => api.fetchRepoPreviewRows(...a),
    commitRepoImport: (...a: unknown[]) => api.commitRepoImport(...a),
    getRepoImportJob: (...a: unknown[]) => api.getRepoImportJob(...a),
    listRepoImportHistory: (...a: unknown[]) => api.listRepoImportHistory(...a),
    listRepoExportHistory: (...a: unknown[]) => api.listRepoExportHistory(...a),
    requestRepoExport: (...a: unknown[]) => api.requestRepoExport(...a),
    getRepoExport: (...a: unknown[]) => api.getRepoExport(...a),
  }
})
vi.mock('@/api/repository', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/repository')>()),
  getHierarchy: (...a: unknown[]) => api.getHierarchy(...a),
}))
vi.mock('@/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/client')>()),
  downloadFile: (...a: unknown[]) => downloads.downloadFile(...a),
}))

let permissions: string[] = []
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'custom', permissions } }),
}))

const preview = (over: Partial<RepoImportPreview> = {}): RepoImportPreview => ({
  token: 'tok1',
  expires_at: '2026-12-01T00:00:00Z',
  filename: 'cases.csv',
  file_type: 'csv',
  totals: { rows: 3, valid: 2, warnings: 1, errors: 0, importable: 3 },
  update_candidates: 0,
  duplicates: 0,
  async_commit: false,
  file_warnings: [],
  unknown_columns: [],
  ignored_columns: [],
  mapping: [
    { header: 'Title', field: 'title', field_label: 'Title', match: 'exact', treatment: 'field' },
    { header: 'Priority', field: 'priority', field_label: 'Priority', match: 'exact', treatment: 'field' },
    { header: 'Steps', field: 'steps', field_label: 'Test Steps', match: 'exact', treatment: 'field' },
  ],
  sheets: [],
  missing_columns: [],
  available_fields: [
    { key: 'title', label: 'Title' },
    { key: 'priority', label: 'Priority' },
    { key: 'steps', label: 'Test Steps' },
    { key: 'domain', label: 'Domain' },
  ],
  positions_to_create: ['Insurance', 'Insurance > Motor'],
  preview_columns: [
    { key: 'action', label: 'Action' },
    { key: 'title', label: 'Title' },
  ],
  rows: [
    {
      row_number: 2,
      status: 'warning',
      errors: [],
      warnings: [{ column: null, message: 'Draft only for now: still needed before review: module.' }],
      data: { action: 'Create', title: 'First case here' },
    },
  ],
  rows_shown: 1,
  issues: [],
  issues_truncated: false,
  ...over,
})

const summary = (over = {}) => ({
  async: false as const,
  created: 3,
  updated: 0,
  skipped: 0,
  failed: 0,
  total_rows: 3,
  positions_created: 2,
  mode: 'all_or_nothing' as const,
  errors: [],
  history_id: 'h1',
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

const csvFile = () => new File(['Title,Priority,Steps\n'], 'cases.csv', { type: 'text/csv' })

async function toPreview(user: ReturnType<typeof userEvent.setup>) {
  await user.upload(screen.getByLabelText('Test case file (Excel or CSV)'), csvFile())
  await user.click(screen.getByRole('button', { name: 'Check the file' }))
  await screen.findByText('2. Check the file')
}

beforeEach(() => {
  vi.clearAllMocks()
  permissions = ['repository.view', 'repository.edit', 'repository.import', 'repository.export']
  api.fetchRepoPreviewRows.mockResolvedValue({ total: 1, offset: 0, rows: preview().rows })
  api.listRepoImportHistory.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
  api.listRepoExportHistory.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 10 })
  api.getHierarchy.mockResolvedValue({ domains: [], products: [], modules: [], unclassified_count: 0 })
})

describe('RepositoryImportWizard', () => {
  it('checks the file first, shows what would happen, then imports', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValue(preview())
    api.commitRepoImport.mockResolvedValue(summary())
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)

    const check = screen.getByRole('button', { name: 'Check the file' })
    expect(check).toBeDisabled() // no file yet
    await toPreview(user)
    expect(api.previewRepoImport.mock.calls[0][0]).toBeInstanceOf(File)
    expect(screen.getByText('3 can be imported')).toBeInTheDocument()
    expect(screen.getByText(/2 domain, product or modules will be created/)).toBeInTheDocument()
    expect(await screen.findByText(/Draft only for now/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Import' }))
    await waitFor(() =>
      expect(api.commitRepoImport).toHaveBeenCalledWith({
        token: 'tok1',
        mode: 'all_or_nothing',
        update_existing: false,
        skip_duplicates: false,
      }),
    )
    expect(await screen.findByText(/3 created, 0 updated/)).toBeInTheDocument()
  })

  it('refuses a file that is not csv or xlsx before sending anything', async () => {
    const user = userEvent.setup({ applyAccept: false })
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await user.upload(screen.getByLabelText('Test case file (Excel or CSV)'), new File(['x'], 'cases.pdf'))
    expect(screen.getByRole('alert')).toHaveTextContent('Excel (.xlsx) or CSV')
    expect(screen.getByRole('button', { name: 'Check the file' })).toBeDisabled()
    expect(api.previewRepoImport).not.toHaveBeenCalled()
  })

  it('maps an unrecognised column by hand and checks again', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValueOnce(
      preview({
        mapping: [
          { header: 'Test name', field: null, field_label: null, match: null, treatment: 'extra' },
          { header: 'Priority', field: 'priority', field_label: 'Priority', match: 'exact', treatment: 'field' },
        ],
        unknown_columns: ['Test name'],
        totals: { rows: 1, valid: 0, warnings: 1, errors: 0, importable: 1 },
      }),
    )
    api.previewRepoImport.mockResolvedValueOnce(preview())
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)

    const apply = screen.getByRole('button', { name: 'Apply column mapping' })
    expect(apply).toBeDisabled()
    await user.click(screen.getByRole('combobox', { name: 'Field for column Test name' }))
    await user.click(await screen.findByRole('option', { name: 'Title' }))
    await user.click(apply)
    await waitFor(() => expect(api.previewRepoImport).toHaveBeenCalledTimes(2))
    expect(api.previewRepoImport.mock.calls[1][1]).toEqual({ 'Test name': 'title' })
  })

  it('says an unmatched column is added to the description and lets it be left out', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValueOnce(
      preview({
        mapping: [
          { header: 'Title', field: 'title', field_label: 'Title', match: 'exact', treatment: 'field' },
          { header: 'Colour', field: null, field_label: null, match: null, treatment: 'extra' },
        ],
        unknown_columns: ['Colour'],
      }),
    )
    api.previewRepoImport.mockResolvedValueOnce(preview())
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    expect(screen.getByText(/1 matched no field and is added to the description/)).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Field for column Colour' })).toHaveTextContent('Add to the description')

    await user.click(screen.getByRole('combobox', { name: 'Field for column Colour' }))
    await user.click(await screen.findByRole('option', { name: 'Do not import' }))
    await user.click(screen.getByRole('button', { name: 'Apply column mapping' }))
    await waitFor(() => expect(api.previewRepoImport).toHaveBeenCalledTimes(2))
    expect(api.previewRepoImport.mock.calls[1][1]).toEqual({ Colour: '__skip__' })
  })

  it('says which required columns are missing and does not allow the import', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValueOnce(
      preview({ missing_columns: ['Domain', 'Scenario Description'] }),
    )
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    expect(screen.getByRole('alert')).toHaveTextContent('The file lacks the required columns: Domain, Scenario Description')
    expect(screen.getByRole('button', { name: 'Import' })).toBeDisabled()
  })

  it('marks a column matched by a similar name', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValueOnce(
      preview({
        mapping: [
          { header: 'Expcted Result', field: 'expected_result', field_label: 'Expected Result', match: 'similar', treatment: 'field' },
        ],
      }),
    )
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    expect(screen.getByText('similar name')).toBeInTheDocument()
  })

  it('lists the sheets of a workbook, the sheet of each row and the sheets that were not read', async () => {
    const user = userEvent.setup()
    const sheetRow = {
      row_number: 4,
      sheet: 'Login',
      status: 'warning' as const,
      errors: [],
      warnings: [{ column: null, message: 'Draft only for now: still needed before review: module.' }],
      data: { action: 'Create', title: 'Login with a valid user' },
    }
    api.fetchRepoPreviewRows.mockResolvedValue({ total: 1, offset: 0, rows: [sheetRow] })
    api.previewRepoImport.mockResolvedValueOnce(
      preview({
        file_type: 'xlsx',
        filename: 'plan.xlsx',
        sheets: [
          { name: 'Login', status: 'used', reason: null, rows: 2, header_row: 3 },
          { name: 'Payments', status: 'used', reason: null, rows: 5, header_row: 1 },
          { name: 'Summary', status: 'skipped', reason: 'no test case columns were recognised', rows: 1, header_row: 1 },
        ],
        rows: [sheetRow],
      }),
    )
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    expect(screen.getByText('Sheets: 2 read, 1 not read')).toBeInTheDocument()
    expect(screen.getByText(/5 test case rows \(header on row 1\)/)).toBeInTheDocument()
    expect(screen.getByText(/not read, no test case columns were recognised/)).toBeInTheDocument()
    const row = screen.getByRole('row', { name: /Login with a valid user/ })
    expect(row).toHaveTextContent('Login')
    expect(row).toHaveTextContent('4')
  })

  it('cannot import everything-or-nothing when rows have errors, and offers to skip them', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValue(
      preview({ totals: { rows: 3, valid: 2, warnings: 0, errors: 1, importable: 2 } }),
    )
    api.commitRepoImport.mockResolvedValue(
      summary({
        created: 2,
        errors: [{ row_number: 4, column: 'Priority', message: "'Nope' is not an allowed Priority.", kind: 'error' }],
      }),
    )
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    expect(screen.getByRole('radio', { name: /everything or nothing/ })).toBeDisabled()
    expect(screen.getByRole('radio', { name: /valid rows and report the rest/ })).toBeChecked()
    await user.click(screen.getByRole('button', { name: 'Import' }))
    await waitFor(() => expect(api.commitRepoImport.mock.calls[0][0].mode).toBe('skip_invalid'))
    expect(await screen.findByText(/Row 4: 'Nope' is not an allowed Priority/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Download the error report (CSV)' }))
    await waitFor(() =>
      expect(downloads.downloadFile).toHaveBeenCalledWith('/repository/import/history/h1/errors.csv', 'import-errors.csv'),
    )
  })

  it('asks for confirmation to update existing test cases and can skip duplicates', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValue(preview({ update_candidates: 2, duplicates: 1 }))
    api.commitRepoImport.mockResolvedValue(summary({ created: 0, updated: 2 }))
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    const update = screen.getByRole('checkbox', { name: /Update the 2 test cases that already exist/ })
    expect(update).not.toBeChecked() // never on by itself
    await user.click(update)
    await user.click(screen.getByRole('checkbox', { name: /Skip the 1 row that look like duplicates/ }))
    await user.click(screen.getByRole('button', { name: 'Import' }))
    await waitFor(() =>
      expect(api.commitRepoImport).toHaveBeenCalledWith({
        token: 'tok1',
        mode: 'all_or_nothing',
        update_existing: true,
        skip_duplicates: true,
      }),
    )
  })

  it('does not offer updating without the edit permission', async () => {
    permissions = ['repository.view', 'repository.import']
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValue(preview({ update_candidates: 2 }))
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    expect(screen.getByRole('checkbox', { name: /Update the 2 test cases/ })).toBeDisabled()
  })

  it('follows a large import running in the background', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockResolvedValue(preview({ async_commit: true }))
    api.commitRepoImport.mockResolvedValue({ async: true, job_id: 'j1', history_id: 'h9', status: 'queued' })
    api.getRepoImportJob.mockResolvedValue({
      id: 'j1',
      status: 'succeeded',
      error: null,
      result: { ...summary({ created: 3, history_id: 'h9' }), async: true },
    })
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await toPreview(user)
    expect(screen.getByText(/runs in the background/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Import' }))
    expect(await screen.findByText(/3 created, 0 updated/)).toBeInTheDocument()
    expect(api.getRepoImportJob).toHaveBeenCalledWith('j1')
  })

  it('shows the server message when the file cannot be read', async () => {
    const user = userEvent.setup()
    api.previewRepoImport.mockRejectedValue(
      new ApiError('The file has no data rows', 'validation_error', 422),
    )
    renderUi(<RepositoryImportWizard open onClose={() => {}} />)
    await user.upload(screen.getByLabelText('Test case file (Excel or CSV)'), csvFile())
    await user.click(screen.getByRole('button', { name: 'Check the file' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The file has no data rows')
  })
})

describe('ImportExportTab', () => {
  it('lists the import history with a link to the error report', async () => {
    const user = userEvent.setup()
    api.listRepoImportHistory.mockResolvedValue({
      items: [
        {
          id: 'h1',
          filename: 'cases.csv',
          file_type: 'csv',
          status: 'succeeded',
          mode: 'skip_invalid',
          update_existing: true,
          skip_duplicates: false,
          total_rows: 10,
          created: 6,
          updated: 2,
          skipped: 1,
          errors: 1,
          error: null,
          has_report: true,
          user_name: 'Ana',
          created_at: '2026-11-30T10:00:00Z',
          finished_at: '2026-11-30T10:00:05Z',
        },
      ],
      total: 1,
      page: 1,
      page_size: 10,
    })
    renderUi(<ImportExportTab />)
    expect((await screen.findAllByText('cases.csv')).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/6 created, 2 updated, 1 skipped, 1 with errors/).length).toBeGreaterThan(0)
    await user.click(screen.getAllByRole('button', { name: 'Error report' })[0])
    await waitFor(() =>
      expect(downloads.downloadFile).toHaveBeenCalledWith('/repository/import/history/h1/errors.csv', 'import-errors.csv'),
    )
  })

  it('downloads a template', async () => {
    const user = userEvent.setup()
    renderUi(<ImportExportTab />)
    await user.click(await screen.findByRole('button', { name: 'Template (Excel)' }))
    await waitFor(() =>
      expect(downloads.downloadFile).toHaveBeenCalledWith(
        '/repository/import-template.xlsx',
        'repository_case_import_template.xlsx',
      ),
    )
  })

  it('exports with the chosen filters and downloads the file', async () => {
    const user = userEvent.setup()
    api.requestRepoExport.mockResolvedValue({
      id: 'e1',
      format: 'xlsx',
      scope: 'filtered',
      filters: {},
      row_count: 4,
      status: 'succeeded',
      error: null,
      filename: 'repo.xlsx',
      size_bytes: 10,
      downloadable: true,
      user_name: 'Ana',
      created_at: '2026-11-30T10:00:00Z',
      finished_at: '2026-11-30T10:00:01Z',
    })
    renderUi(<ImportExportTab />)
    await user.click(await screen.findByRole('combobox', { name: 'Priority' }))
    await user.click(await screen.findByRole('option', { name: 'High' }))
    await user.click(screen.getByRole('button', { name: 'Export' }))
    await waitFor(() =>
      expect(api.requestRepoExport).toHaveBeenCalledWith({ format: 'xlsx', filters: { priority: 'High' } }),
    )
    await waitFor(() =>
      expect(downloads.downloadFile).toHaveBeenCalledWith('/repository/export/e1/download', 'repo.xlsx'),
    )
  })

  it('shows only what the user may do', async () => {
    permissions = ['repository.view', 'repository.export']
    renderUi(<ImportExportTab />)
    expect(await screen.findByRole('heading', { name: 'Export' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Import' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Import test cases' })).toBeNull()
    expect(api.listRepoImportHistory).not.toHaveBeenCalled()
  })

  it('lists exports and offers a download only while the file is kept', async () => {
    api.listRepoExportHistory.mockResolvedValue({
      items: [
        { id: 'e1', format: 'csv', scope: 'selected', filters: {}, row_count: 2, status: 'succeeded', error: null, filename: 'a.csv', size_bytes: 1, downloadable: true, user_name: 'Ana', created_at: '2026-11-30T10:00:00Z', finished_at: null },
        { id: 'e0', format: 'csv', scope: 'filtered', filters: {}, row_count: 9, status: 'succeeded', error: null, filename: 'b.csv', size_bytes: 1, downloadable: false, user_name: 'Bo', created_at: '2026-11-20T10:00:00Z', finished_at: null },
      ],
      total: 2,
      page: 1,
      page_size: 10,
    })
    renderUi(<ImportExportTab />)
    expect((await screen.findAllByText(/2 test cases \(CSV\)/)).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('button', { name: 'Download' })).toHaveLength(1)
    expect(screen.getAllByText('Expired').length).toBeGreaterThan(0)
  })
})

describe('useRepositoryExport', () => {
  function Harness({ onDone }: { onDone: (title: string) => void }) {
    const exporter = useRepositoryExport(1)
    return (
      <button type="button" onClick={() => exporter.mutate({ format: 'csv' }, { onSuccess: (i) => onDone(i.id) })}>
        go
      </button>
    )
  }
  const item = (status: string) => ({
    id: 'e5',
    format: 'csv',
    scope: 'filtered',
    filters: {},
    row_count: 8,
    status,
    error: null,
    filename: 'big.csv',
    size_bytes: 1,
    downloadable: status === 'succeeded',
    user_name: 'Ana',
    created_at: '2026-11-30T10:00:00Z',
    finished_at: null,
  })

  it('waits for a queued export and then downloads it', async () => {
    const user = userEvent.setup()
    api.requestRepoExport.mockResolvedValue(item('queued'))
    api.getRepoExport.mockResolvedValueOnce(item('running')).mockResolvedValueOnce(item('succeeded'))
    const done = vi.fn()
    renderUi(<Harness onDone={done} />)
    await act(async () => {
      await user.click(screen.getByRole('button', { name: 'go' }))
    })
    await waitFor(() => expect(done).toHaveBeenCalledWith('e5'))
    expect(api.getRepoExport).toHaveBeenCalledTimes(2)
    expect(downloads.downloadFile).toHaveBeenCalledWith('/repository/export/e5/download', 'big.csv')
    expect(within(document.body).getByText(/large export/i)).toBeInTheDocument()
  })

  it('reports a failed export instead of downloading', async () => {
    const user = userEvent.setup()
    api.requestRepoExport.mockResolvedValue({ ...item('failed'), error: 'Disk full' })
    renderUi(<Harness onDone={() => {}} />)
    await user.click(screen.getByRole('button', { name: 'go' }))
    expect(await screen.findByText('Disk full')).toBeInTheDocument()
    expect(downloads.downloadFile).not.toHaveBeenCalled()
  })
})
