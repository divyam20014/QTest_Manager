import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AIDashboard, Approval, DefectAnalysisRun, ReportSchedule, StatusReport } from '@/api/aiCopilot'
import type { Defect } from '@/api/defects'
import { notificationHref } from '@/lib/notifications'
import { ToastProvider } from '@/lib/toast'
import { DefectAnalysisCard } from '@/routes/defects/detail/DefectAnalysisCard'

import { AIHub } from './AIHub'

let permissions: string[] = []
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { user_id: 'u1', permissions } }) }))
vi.mock('@/api/ai', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/ai')>()),
  listAgents: () => Promise.resolve([]),
  getExecution: () => Promise.resolve({ id: 'e9', status: 'completed', result: report }),
}))
vi.mock('@/api/aiDrafts', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiDrafts')>()),
  listReviews: () => Promise.resolve([]),
}))
vi.mock('@/api/projects', () => ({
  // Like the server, refuse a page above 100 (GET /projects caps page_size at 100).
  listProjects: (params?: { page_size?: number }) =>
    (params?.page_size ?? 0) > 100
      ? Promise.reject(new Error('page_size above the server limit'))
      : Promise.resolve({ items: [{ id: 'p1', name: 'Apex Motor Claims' }], total: 1 }),
}))
vi.mock('@/api/testAssets', () => ({ listReleases: () => Promise.resolve([]) }))
vi.mock('@/api/users', () => ({ listUsers: () => Promise.resolve([]) }))

const api = vi.hoisted(() => ({
  analyzeDefect: vi.fn(),
  listApprovals: vi.fn(),
  proposeApproval: vi.fn(),
  approveApproval: vi.fn(),
  rejectApproval: vi.fn(),
  withdrawApproval: vi.fn(),
  startStatusReport: vi.fn(),
  listReportSchedules: vi.fn(),
  updateReportSchedule: vi.fn(),
  getAIDashboard: vi.fn(),
}))
vi.mock('@/api/aiCopilot', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiCopilot')>()),
  ...Object.fromEntries(
    Object.keys(api).map((name) => [name, (...args: unknown[]) => api[name as keyof typeof api](...args)]),
  ),
}))

const report: StatusReport & { warnings: string[] } = vi.hoisted(() => ({
  scope: { project_id: 'p1', project_name: 'Apex Motor Claims', release_id: null, release_name: null },
  figures: [
    { key: 'test_cases', label: 'Test cases', value: '12', source: 'Project readiness' },
    { key: 'pass_rate', label: 'Pass rate', value: '75%', source: 'Project readiness' },
  ],
  generated_at: '2026-12-28T10:00:00Z',
  report: { summary: 'Testing is three quarters through.', risks: ['Open defects remain.'], actions: ['Triage them.'] },
  warnings: [],
}))

const approval: Approval = {
  id: 'a1',
  project_id: 'p1',
  project_name: 'Apex Motor Claims',
  execution_id: 'e1',
  action: 'defect.update_fields',
  target_type: 'defect',
  target_id: 'd1',
  target_title: 'Renewal payment fails',
  target_display_id: 'DEF-7',
  target_version: 3,
  changes: [{ field: 'severity', old: 'High', new: 'Critical' }],
  status: 'pending',
  requested_by: 'u2',
  requested_by_name: 'Hal Helper',
  created_at: '2026-12-28T10:00:00Z',
  expires_at: '2026-12-29T10:00:00Z',
  decided_by: null,
  decided_by_name: null,
  decided_at: null,
  note: null,
  can_decide: true,
  can_withdraw: false,
}

const schedule: ReportSchedule = {
  id: 's1',
  project_id: 'p1',
  project_name: 'Apex Motor Claims',
  release_id: null,
  release_name: null,
  name: 'Weekly status',
  cadence: 'weekly',
  recipients: [{ id: 'u3', name: 'Mia Manager' }],
  enabled: true,
  created_by: 'u1',
  created_by_name: 'Admin A',
  created_at: '2026-12-28T10:00:00Z',
  last_run_at: null,
  last_execution_id: null,
}

const dashboard: AIDashboard = {
  days: 30,
  scope: 'organization',
  runs_by_status: { completed: 8, failed: 1 },
  runs_by_agent: [{ agent: 'defect_intelligence', name: 'AI Defect Intelligence', runs: 6 }],
  median_seconds: 74.4,
  drafts_pending: 5,
  drafts_kept: 3,
  drafts_discarded: 1,
  keep_rate: 0.75,
  approvals_by_status: { pending: 2, applied: 4 },
}

const analysis: DefectAnalysisRun = {
  executionId: 'e1',
  result: {
    defect_version: 3,
    current: { severity: 'High', priority: 'Medium', root_cause: null },
    completeness: [{ field: 'description', level: 'required', message: 'Describe the problem in a sentence or two.' }],
    complete: false,
    duplicates: [
      { id: 'd2', display_id: 'DEF-2', title: 'Renewal payment fails again', status: 'Closed', similarity: 88, closed: true },
    ],
    related: { test_cases: [], requirements: [] },
    regression_set: [{ id: 't1', display_id: 'TC-1', title: 'Pay renewal', status: 'approved', reason: 'Linked to this defect' }],
    suggestion: {
      severity: { value: 'Critical', reason: 'Every renewal fails.', quote: 'payment fails' },
      priority: { value: 'High', reason: 'Blocks renewals.', quote: '' },
      root_cause: null,
      next_steps: 'Check the checkout log.',
    },
    suggested_changes: [
      { field: 'severity', old: 'High', new: 'Critical' },
      { field: 'priority', old: 'Medium', new: 'High' },
    ],
    warnings: ['The AI suggested a cause outside your list, so it is not shown.'],
  },
}

function providers(children: ReactNode, path = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  permissions = ['ai.agent.run', 'record.contribute']
  for (const fn of Object.values(api)) fn.mockReset()
  api.listApprovals.mockResolvedValue([])
  api.getAIDashboard.mockResolvedValue(dashboard)
  api.listReportSchedules.mockResolvedValue([schedule])
})

describe('defect analysis card', () => {
  const defect = { id: 'd1', project_id: 'p1', row_version: 3 } as Defect

  it('shows the findings and lets an editor apply the selected changes', async () => {
    api.analyzeDefect.mockResolvedValue(analysis)
    api.proposeApproval.mockResolvedValue({ ...approval, status: 'applied' })
    providers(<DefectAnalysisCard defect={defect} canEdit />)

    await userEvent.click(screen.getByRole('button', { name: 'Analyse with AI' }))
    expect(await screen.findByText('Describe the problem in a sentence or two.')).toBeInTheDocument()
    expect(screen.getByText('Closed: possible regression')).toBeInTheDocument()
    expect(screen.getByText('(Linked to this defect)')).toBeInTheDocument()
    expect(screen.getByText('“payment fails”')).toBeInTheDocument()
    expect(screen.getByText(/outside your list/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('checkbox', { name: /Priority: Medium → High/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Apply selected' }))
    await waitFor(() =>
      expect(api.proposeApproval).toHaveBeenCalledWith({ execution_id: 'e1', fields: ['severity'], apply_now: true }),
    )
  })

  it('sends for approval when the person cannot edit, and says when the defect changed', async () => {
    api.analyzeDefect.mockResolvedValue(analysis)
    api.proposeApproval.mockResolvedValue(approval)
    const view = providers(<DefectAnalysisCard defect={defect} canEdit={false} />)
    await userEvent.click(screen.getByRole('button', { name: 'Analyse with AI' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Send for approval' }))
    await waitFor(() =>
      expect(api.proposeApproval).toHaveBeenCalledWith({
        execution_id: 'e1',
        fields: ['severity', 'priority'],
        apply_now: false,
      }),
    )
    view.unmount()

    api.analyzeDefect.mockResolvedValue({ ...analysis, result: { ...analysis.result, defect_version: 2 } })
    providers(<DefectAnalysisCard defect={defect} canEdit />)
    await userEvent.click(screen.getByRole('button', { name: 'Analyse with AI' }))
    expect(await screen.findByText(/changed after this analysis/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Apply selected' })).not.toBeInTheDocument()
  })
})

describe('AI hub', () => {
  it('lists suggested changes in Reviews and applies one with a note', async () => {
    api.listApprovals.mockResolvedValue([approval])
    api.approveApproval.mockResolvedValue({ ...approval, status: 'applied' })
    providers(<AIHub />, '/ai?tab=reviews')
    const list = await screen.findByTestId('ai-approvals-list')
    expect(within(list).getByText('DEF-7 · Renewal payment fails')).toBeInTheDocument()
    expect(within(list).getByText('Critical')).toBeInTheDocument()
    await userEvent.type(within(list).getByRole('textbox', { name: /Note for/ }), 'Agreed')
    await userEvent.click(within(list).getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(api.approveApproval).toHaveBeenCalledWith('a1', 'Agreed'))
  })

  it('writes a status report and marks the AI text apart from the figures', async () => {
    api.startStatusReport.mockResolvedValue(report)
    providers(<AIHub />, '/ai?tab=reports')
    await userEvent.click(await screen.findByRole('combobox', { name: /^Project/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Apex Motor Claims' }))
    await userEvent.click(screen.getByRole('button', { name: 'Write report' }))
    const figures = await screen.findByTestId('ai-status-figures')
    expect(within(figures).getByText('75%')).toBeInTheDocument()
    expect(screen.getByText(/not written by the AI/)).toBeInTheDocument()
    expect(screen.getByText('Testing is three quarters through.')).toBeInTheDocument()
    expect(api.startStatusReport.mock.calls[0][0]).toEqual({ project_id: 'p1', release_id: null })
    // No report.schedule_manage: no schedules section.
    expect(screen.queryByText('Scheduled reports')).not.toBeInTheDocument()
  })

  it('opens a report from a notification link and manages schedules', async () => {
    permissions = ['ai.agent.run', 'report.schedule_manage']
    api.updateReportSchedule.mockResolvedValue({ ...schedule, enabled: false })
    providers(<AIHub />, '/ai?tab=reports&report=e9')
    expect(await screen.findByText('Status report: Apex Motor Claims')).toBeInTheDocument()
    const schedules = await screen.findByTestId('ai-report-schedule-list')
    expect(within(schedules).getByText(/to Mia Manager/)).toBeInTheDocument()
    await userEvent.click(within(schedules).getByRole('button', { name: 'Pause' }))
    await waitFor(() => expect(api.updateReportSchedule).toHaveBeenCalledWith('s1', { enabled: false }))
  })

  it('shows the AI dashboard figures on the Agents tab', async () => {
    providers(<AIHub />, '/ai')
    const strip = await screen.findByTestId('ai-dashboard')
    expect(within(strip).getByText('9')).toBeInTheDocument()
    expect(within(strip).getByText('1 did not finish')).toBeInTheDocument()
    expect(within(strip).getByText('74s')).toBeInTheDocument()
    expect(within(strip).getByText('75% of decided drafts kept')).toBeInTheDocument()
    expect(screen.getByText('Your organization, last 30 days')).toBeInTheDocument()
  })
})

it('sends a report notification to the AI Reports tab', () => {
  expect(notificationHref({ entity_type: 'ai_execution', entity_id: 'e9' })).toBe('/ai?tab=reports&report=e9')
})
