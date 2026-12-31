import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { DefectDetail } from './DefectDetail'

const getDefect = vi.fn()
const updateDefectStatus = vi.fn()
vi.mock('@/api/defects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/defects')>()),
  getDefect: (...a: unknown[]) => getDefect(...a),
  getDefectColumns: () => Promise.resolve(undefined),
  getDefectHistory: () => Promise.resolve([]),
  getPossibleDuplicates: () => Promise.resolve([]),
  listDefectTestCases: () => Promise.resolve([]),
  listDefectRetests: () => Promise.resolve([]),
  updateDefectStatus: (...a: unknown[]) => updateDefectStatus(...a),
}))
vi.mock('@/api/users', () => ({ listUsers: () => Promise.resolve([]) }))
vi.mock('@/lib/useCanListUsers', () => ({ useCanListUsers: () => false }))
vi.mock('@/components/AttachmentsCard', () => ({ AttachmentsCard: () => null }))
vi.mock('@/components/CommentsCard', () => ({ CommentsCard: () => null }))
vi.mock('@/components/CustomFieldsCard', () => ({ CustomFieldsCard: () => null }))
vi.mock('@/components/HistoryTimeline', () => ({ HistoryTimeline: () => null }))
vi.mock('@/components/RecordPin', () => ({ RecordPin: () => null }))
vi.mock('./DefectFixCard', () => ({ DefectFixCard: () => null }))
vi.mock('@/routes/defects/detail/DefectAnalysisCard', () => ({ DefectAnalysisCard: () => null }))
vi.mock('@/routes/defects/detail/DetailsCard', () => ({ DetailsCard: () => null, StepsCard: () => null }))
vi.mock('@/routes/defects/detail/LinkedCasesTab', () => ({ LinkedCasesTab: () => null }))
vi.mock('@/routes/defects/detail/RetestsTab', () => ({ RetestResultBanner: () => null, RetestsTab: () => null }))
vi.mock('@/routes/defects/detail/Traceability', () => ({
  EvidenceCard: () => null,
  TraceabilityCard: () => null,
}))

const user: MeResponse = {
  user_id: 'u1',
  tenant_id: 't1',
  email: 'a@b.c',
  name: 'A',
  role: 'manager',
  permissions: ['defect.change_status', 'defect.create', 'defect.close', 'defect.edit'],
}
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user }) }))

function defect(status = 'Assigned') {
  return {
    id: 'd1',
    row_version: 3,
    project_id: 'p1',
    project_name: 'Claims',
    title: 'Login button does nothing',
    display_id: 'BUG_000001',
    status,
    status_label: status,
    severity: 'Major',
    priority: 'High',
    resolution: null,
    assigned_to: null,
    reported_by: 'u1',
    reopened_count: 0,
    sla_breached: false,
  }
}

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/defects/d1']}>
          <Routes>
            <Route path="/defects/:defectId" element={<DefectDetail />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  getDefect.mockReset().mockResolvedValue(defect())
  updateDefectStatus.mockReset().mockResolvedValue({ ...defect('In Progress') })
})

describe('Defect detail: status from the menu', () => {
  it('applies a plain move straight away, without a dialog', async () => {
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Change status' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'In Progress' }))
    await waitFor(() => expect(updateDefectStatus).toHaveBeenCalled())
    expect(updateDefectStatus).toHaveBeenCalledWith('d1', expect.objectContaining({ status: 'In Progress', expected_version: 3 }))
    expect(screen.queryByRole('dialog', { name: 'Change status' })).toBeNull()
    expect(await screen.findByText(/BUG_000001 is now/)).toBeInTheDocument()
  })

  it('sends the new version with a second change made before the page has read the defect again', async () => {
    renderPage()
    await screen.findByRole('button', { name: 'Change status' })
    // The refetch after the first change never lands.
    getDefect.mockReturnValue(new Promise(() => undefined))
    updateDefectStatus.mockResolvedValueOnce({ ...defect('In Progress'), row_version: 4 }).mockResolvedValueOnce({ ...defect('Fixed'), row_version: 5 })
    await userEvent.click(screen.getByRole('button', { name: 'Change status' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'In Progress' }))
    await screen.findByText(/BUG_000001 is now In Progress/)
    await userEvent.click(screen.getByRole('button', { name: 'Change status' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Fixed' }))
    await waitFor(() => expect(updateDefectStatus).toHaveBeenCalledTimes(2))
    expect(updateDefectStatus).toHaveBeenLastCalledWith('d1', expect.objectContaining({ status: 'Fixed', expected_version: 4 }))
  })

  it('still opens the dialog when a resolution has to be chosen', async () => {
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Change status' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Rejected' }))
    expect(await screen.findByRole('dialog', { name: 'Change status' })).toBeInTheDocument()
    expect(updateDefectStatus).not.toHaveBeenCalled()
  })

  it('reports a refused move and leaves the defect as it was', async () => {
    updateDefectStatus.mockRejectedValue(new Error('boom'))
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Change status' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'In Progress' }))
    expect(await screen.findByText(/Could not change the status/)).toBeInTheDocument()
  })
})
