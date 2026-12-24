// 3.10: the Report builder opens on ready-made reports; the field-by-field builder is behind "Advanced".
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'
import { ReportBuilder } from './ReportBuilder'

const preview = vi.fn()
vi.mock('@/api/reportBuilder', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/reportBuilder')>()),
  fetchReportSources: async () => [
    {
      key: 'defects',
      label: 'Defects',
      fields: [
        { key: 'id', label: 'ID', type: 'id', operators: ['eq'], sortable: false, groupable: false, options: [] },
        { key: 'severity', label: 'Severity', type: 'enum', operators: ['eq'], sortable: true, groupable: true, options: ['High'] },
      ],
    },
  ],
  listSavedReports: async () => [],
  previewReport: (...a: unknown[]) => preview(...a),
}))
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'admin', permissions: [] } }),
}))

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter>
          <ReportBuilder />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  preview.mockReset()
  preview.mockResolvedValue({
    columns: [{ key: 'severity', label: 'Severity', type: 'enum' }, { key: 'count', label: 'Count', type: 'number' }],
    rows: [{ severity: 'High', count: 3 }],
    total: 1,
    page: 1,
    page_size: 25,
  })
})

describe('Report builder presets (3.10)', () => {
  it('leads with ready-made reports and keeps the field-by-field builder closed', async () => {
    renderPage()
    expect(await screen.findByRole('button', { name: /Defects by severity/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Run summary/ })).toBeInTheDocument()
    const advanced = screen.getByRole('button', { name: /Advanced: build your own/ })
    expect(advanced).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByLabelText('Group by (count)', { selector: 'select, [role=combobox]' })).not.toBeVisible()
  })

  it('runs a ready-made report in one click', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByRole('button', { name: /Defects by severity/ }))
    await waitFor(() => expect(preview).toHaveBeenCalled())
    expect(preview.mock.calls[0][0]).toMatchObject({ source: 'defects', group_by: ['severity'], filters: [] })
    expect(await screen.findByText('High')).toBeInTheDocument()
  })

  it('opens the builder on request', async () => {
    const user = userEvent.setup()
    renderPage()
    const advanced = await screen.findByRole('button', { name: /Advanced: build your own/ })
    await user.click(advanced)
    expect(advanced).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByLabelText('Group by (count)', { selector: 'select, [role=combobox]' })).toBeVisible()
  })
})
