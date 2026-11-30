// ADR-165: review actions, the approvals inbox, version history and the approval settings.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { Approval, RepoCase } from '@/api/repository'
import { ToastProvider } from '@/lib/toast'

import { ApprovalsTab } from './ApprovalsTab'
import { CaseActions } from './CaseActions'
import { CaseHistoryDialog } from './CaseHistoryDialog'
import { SettingsTab } from './SettingsTab'

// These flows type into forms and open several dialogs; under a busy machine the 5 s default is too tight.
vi.setConfig({ testTimeout: 20_000 })

const api = vi.hoisted(() => ({
  getWorkflow: vi.fn(),
  getApproverRoles: vi.fn(),
  setWorkflow: vi.fn(),
  submitRepoCase: vi.fn(),
  approveRepoCase: vi.fn(),
  rejectRepoCase: vi.fn(),
  withdrawRepoCase: vi.fn(),
  deprecateRepoCase: vi.fn(),
  archiveRepoCase: vi.fn(),
  restoreRepoCase: vi.fn(),
  getApprovalInbox: vi.fn(),
  getHierarchy: vi.fn(),
  listRepoVersions: vi.fn(),
  listRepoApprovals: vi.fn(),
  compareRepoVersions: vi.fn(),
  getRepoHistory: vi.fn(),
}))
vi.mock('@/api/repository', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/api/repository')>()
  const wrapped = Object.fromEntries(
    Object.entries(api).map(([name, fn]) => [name, (...a: unknown[]) => fn(...a)]),
  )
  return { ...real, ...wrapped }
})

let permissions: string[] = []
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'custom', permissions } }),
}))

const approval = (over: Partial<Approval> = {}): Approval => ({
  id: 'a1',
  test_case_id: 'c1',
  version_number: 1,
  status: 'pending',
  submitted_by: 'u9',
  submitted_by_name: 'Ana',
  submitted_at: '2026-11-30T00:00:00Z',
  completed_at: null,
  current_step: 1,
  total_steps: 2,
  waiting_for: 'QA review',
  steps: [],
  decisions: [],
  can_decide: true,
  ...over,
})

const kase = (over: Partial<RepoCase> = {}): RepoCase =>
  ({
    id: 'c1',
    display_id: 'TC_000001',
    title: 'Decline an expired card',
    priority: 'High',
    status: 'draft',
    archived_at: null,
    version_number: 1,
    row_version: 1,
    current_approval: null,
    ...over,
  }) as RepoCase

function renderUi(ui: React.ReactElement) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <ToastProvider>{ui}</ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  permissions = ['repository.view', 'repository.edit', 'repository.approve', 'repository.publish']
  api.getWorkflow.mockResolvedValue({ mode: 'single', steps: [], updated_at: null })
})

describe('CaseActions', () => {
  it('offers Submit for review on a draft and submits it', async () => {
    const user = userEvent.setup()
    api.submitRepoCase.mockResolvedValue(kase())
    const onChanged = vi.fn()
    renderUi(<CaseActions c={kase()} onChanged={onChanged} />)
    await user.click(await screen.findByRole('button', { name: 'Submit for review' }))
    await waitFor(() => expect(api.submitRepoCase).toHaveBeenCalledWith('c1'))
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
  })

  it('says Publish instead when the organization needs no approval', async () => {
    api.getWorkflow.mockResolvedValue({ mode: 'none', steps: [], updated_at: null })
    renderUi(<CaseActions c={kase()} onChanged={() => {}} />)
    expect(await screen.findByRole('button', { name: 'Publish' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Submit for review' })).toBeNull()
  })

  it('shows Approve and Reject only when the server says this person may decide', async () => {
    const pending = kase({ status: 'ready_for_review', current_approval: approval() })
    const { unmount } = renderUi(<CaseActions c={pending} onChanged={() => {}} />)
    expect(await screen.findByRole('button', { name: 'Approve' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reject…' })).toBeInTheDocument()
    expect(screen.getByText(/step 1 of 2 \(QA review\)/i)).toBeInTheDocument()
    unmount()

    renderUi(
      <CaseActions
        c={kase({ status: 'ready_for_review', current_approval: approval({ can_decide: false }) })}
        onChanged={() => {}}
      />,
    )
    await screen.findByText(/You cannot decide this one/)
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Withdraw' })).toBeInTheDocument()
  })

  it('will not send a case back without a reason', async () => {
    const user = userEvent.setup()
    api.rejectRepoCase.mockResolvedValue(kase())
    renderUi(
      <CaseActions c={kase({ status: 'ready_for_review', current_approval: approval() })} onChanged={() => {}} />,
    )
    await user.click(await screen.findByRole('button', { name: 'Reject…' }))
    const dialog = await screen.findByRole('dialog')
    const send = within(dialog).getByRole('button', { name: 'Send back' })
    expect(send).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/Reason/), 'Steps are ambiguous')
    await user.click(send)
    await waitFor(() => expect(api.rejectRepoCase).toHaveBeenCalledWith('c1', 'Steps are ambiguous'))
  })

  it('shows the reason a case was sent back', async () => {
    const sentBack = approval({
      status: 'rejected',
      can_decide: false,
      decisions: [
        {
          step_order: 1,
          step_name: 'QA review',
          decision: 'rejected',
          decided_by: 'u2',
          decided_by_name: 'Bo',
          reason: 'Missing preconditions',
          decided_at: '2026-11-30T00:00:00Z',
        },
      ],
    })
    renderUi(<CaseActions c={kase({ current_approval: sentBack })} onChanged={() => {}} />)
    expect(await screen.findByText(/Sent back at "QA review" by Bo: Missing preconditions/)).toBeInTheDocument()
  })

  it('asks before deprecating and offers Restore for an archived case', async () => {
    const user = userEvent.setup()
    api.deprecateRepoCase.mockResolvedValue(kase())
    const { unmount } = renderUi(<CaseActions c={kase({ status: 'approved' })} onChanged={() => {}} />)
    await user.click(await screen.findByRole('button', { name: 'Deprecate' }))
    expect(api.deprecateRepoCase).not.toHaveBeenCalled()
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Deprecate' }))
    await waitFor(() => expect(api.deprecateRepoCase).toHaveBeenCalledWith('c1'))
    unmount()

    renderUi(<CaseActions c={kase({ archived_at: '2026-11-30T00:00:00Z' })} onChanged={() => {}} />)
    expect(await screen.findByRole('button', { name: 'Restore' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Submit for review' })).toBeNull()
  })

  it('offers nothing to change to someone who may only view', async () => {
    permissions = ['repository.view']
    renderUi(<CaseActions c={kase()} onChanged={() => {}} />)
    await screen.findByText('draft')
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('shows the server message when an action is refused', async () => {
    const user = userEvent.setup()
    api.submitRepoCase.mockRejectedValue(new ApiError('Required fields missing: preconditions', 'validation_error', 422))
    renderUi(<CaseActions c={kase()} onChanged={() => {}} />)
    await user.click(await screen.findByRole('button', { name: 'Submit for review' }))
    expect(await screen.findByText(/Required fields missing/)).toBeInTheDocument()
  })
})

describe('ApprovalsTab', () => {
  const item = {
    approval: approval(),
    test_case_id: 'c1',
    display_id: 'TC_000001',
    title: 'Decline an expired card',
    priority: 'High',
  }
  beforeEach(() => {
    api.getHierarchy.mockResolvedValue({ domains: [], products: [], modules: [], unclassified_count: 0 })
  })

  it('lists the reviews waiting for me and can widen to all pending', async () => {
    const user = userEvent.setup()
    api.getApprovalInbox.mockResolvedValue({ items: [item], total: 1 })
    renderUi(<ApprovalsTab />)
    expect(await screen.findByText('Decline an expired card')).toBeInTheDocument()
    expect(screen.getAllByText(/Step 1\/2 · QA review/).length).toBeGreaterThan(0)
    expect(api.getApprovalInbox).toHaveBeenLastCalledWith(true)
    await user.click(screen.getByRole('button', { name: 'All pending' }))
    await waitFor(() => expect(api.getApprovalInbox).toHaveBeenLastCalledWith(false))
  })

  it('explains an empty inbox', async () => {
    api.getApprovalInbox.mockResolvedValue({ items: [], total: 0 })
    renderUi(<ApprovalsTab />)
    expect(await screen.findByText('Nothing is waiting for you')).toBeInTheDocument()
  })
})

describe('CaseHistoryDialog', () => {
  const version = (n: number, approved: boolean) => ({
    version_number: n,
    title: 'Decline an expired card',
    description: '',
    preconditions: null,
    test_data: null,
    expected_result: null,
    postconditions: null,
    approved_by: null,
    approved_at: approved ? '2026-11-30T00:00:00Z' : null,
    created_at: '2026-11-30T00:00:00Z',
    steps: [{ step_number: 1, action: 'a', expected: 'b', test_data: null }],
  })

  it('compares two versions and shows the reviews with their reasons', async () => {
    permissions = ['repository.view', 'repository.audit.view']
    api.listRepoVersions.mockResolvedValue([version(1, true), version(2, false)])
    api.listRepoApprovals.mockResolvedValue([
      approval({
        status: 'rejected',
        decisions: [
          {
            step_order: 1,
            step_name: 'QA review',
            decision: 'rejected',
            decided_by: 'u2',
            decided_by_name: 'Bo',
            reason: 'Too vague',
            decided_at: '2026-11-30T00:00:00Z',
          },
        ],
      }),
    ])
    api.compareRepoVersions.mockResolvedValue({
      from_version: 1,
      to_version: 2,
      title_changed: false,
      old_title: 'x',
      new_title: 'x',
      description_changed: false,
      old_description: '',
      new_description: '',
      steps: [{ step_number: 1, change: 'unchanged', old_action: 'a', old_expected: 'b', new_action: 'a', new_expected: 'b' }],
      field_changes: [{ field: 'expected_result', label: 'Expected result', old: 'Declined', new: 'Declined with a reason' }],
    })
    api.getRepoHistory.mockResolvedValue([
      { id: 'h1', action: 'repository.testcase.rejected', user_name: 'Bo', event_metadata: { reason: 'Too vague' }, created_at: '2026-11-30T00:00:00Z' },
    ])
    renderUi(<CaseHistoryDialog id="c1" onClose={() => {}} />)

    const diff = await screen.findByLabelText('Version comparison')
    expect(within(diff).getByText('Expected result')).toBeInTheDocument()
    expect(within(diff).getByText('Declined with a reason')).toBeInTheDocument()
    expect(api.compareRepoVersions).toHaveBeenCalledWith('c1', 1, 2)
    expect(await screen.findByText(/Reason: Too vague/)).toBeInTheDocument()
    expect(await screen.findByText('Sent back')).toBeInTheDocument()
  })

  it('hides the activity log from someone without the audit permission', async () => {
    permissions = ['repository.view']
    api.listRepoVersions.mockResolvedValue([version(1, true)])
    api.listRepoApprovals.mockResolvedValue([])
    renderUi(<CaseHistoryDialog id="c1" onClose={() => {}} />)
    expect(await screen.findByText('Never submitted for review.')).toBeInTheDocument()
    expect(screen.queryByText('Activity')).toBeNull()
    expect(api.getRepoHistory).not.toHaveBeenCalled()
  })
})

describe('SettingsTab', () => {
  beforeEach(() => {
    api.getApproverRoles.mockResolvedValue([
      { id: 'r1', name: 'QA Lead', is_system: true },
      { id: 'r2', name: 'Compliance', is_system: false },
    ])
  })

  it('saves multi-level steps with their roles', async () => {
    const user = userEvent.setup()
    api.setWorkflow.mockResolvedValue({ mode: 'multi', steps: [], updated_at: null })
    renderUi(<SettingsTab />)
    await user.click(await screen.findByRole('radio', { name: /Multi-level approval/ }))
    const save = screen.getByRole('button', { name: 'Save settings' })
    expect(save).toBeDisabled() // two empty steps
    await user.type(screen.getByLabelText('Step 1 name'), 'QA review')
    await user.type(screen.getByLabelText('Step 2 name'), 'Sign-off')
    for (const [label, role] of [
      ['step-role-0', 'QA Lead'],
      ['step-role-1', 'Compliance'],
    ]) {
      const combo = document.getElementById(label) as HTMLElement
      await user.click(within(combo.parentElement as HTMLElement).getByRole('combobox'))
      await user.click(await screen.findByRole('option', { name: role }))
    }
    await waitFor(() => expect(save).toBeEnabled())
    await user.click(save)
    await waitFor(() =>
      expect(api.setWorkflow).toHaveBeenCalledWith({
        mode: 'multi',
        steps: [
          { name: 'QA review', role_id: 'r1' },
          { name: 'Sign-off', role_id: 'r2' },
        ],
      }),
    )
  })

  it('sends no steps for "no approval" and shows the server message on refusal', async () => {
    const user = userEvent.setup()
    api.setWorkflow.mockRejectedValue(new ApiError('Multi-level approval needs 2 to 5 steps', 'validation_error', 422))
    renderUi(<SettingsTab />)
    await user.click(await screen.findByRole('radio', { name: /No approval/ }))
    expect(screen.queryByText('Steps')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(api.setWorkflow).toHaveBeenCalledWith({ mode: 'none', steps: [] }))
    expect(await screen.findByRole('alert')).toHaveTextContent('needs 2 to 5 steps')
  })
})
