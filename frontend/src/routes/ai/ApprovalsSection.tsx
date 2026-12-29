import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import {
  APPROVAL_STATUS_LABEL,
  type Approval,
  type ApprovalStatus,
  SUGGESTIBLE_LABEL,
  approveApproval,
  listApprovals,
  rejectApproval,
  withdrawApproval,
} from '@/api/aiCopilot'
import { ApiError } from '@/api/client'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { defectPath } from '@/lib/entityRoutes'
import { useToast } from '@/lib/toast'

// ADR-233: changes an AI analysis suggested for existing defects. Each approval is bound to
// the defect as it was when the analysis read it; it expires, and any edit to the defect
// makes it out of date.

const STATUS_TONE: Record<ApprovalStatus, 'info' | 'positive' | 'neutral' | 'warning' | 'critical'> = {
  pending: 'info',
  applied: 'positive',
  rejected: 'neutral',
  withdrawn: 'neutral',
  expired: 'warning',
  stale: 'warning',
}

const ROOT_CAUSE_TEXT: Record<string, string> = {
  requirements_gap: 'Requirements gap',
  code_defect: 'Code defect',
  design_flaw: 'Design flaw',
  test_data_issue: 'Test data issue',
  environment_issue: 'Environment issue',
  third_party_integration: 'Third-party integration',
  other: 'Other',
}

function shown(field: string, value: string | null): string {
  if (value === null) return 'Not set'
  return field === 'root_cause' ? (ROOT_CAUSE_TEXT[value] ?? value) : value
}

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function ApprovalsSection() {
  const [status, setStatus] = useState<'pending' | 'all'>('pending')
  const query = useQuery({ queryKey: ['ai-approvals', status], queryFn: () => listApprovals({ status }) })
  const items = query.data ?? []

  return (
    <section aria-labelledby="ai-approvals-heading" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h3 id="ai-approvals-heading" className="text-sm font-semibold">
            Suggested changes to defects
          </h3>
          <p className="max-w-3xl text-xs text-[var(--muted-foreground)]">
            Severity, priority and root cause changes proposed from an AI analysis. Someone who can edit the defect
            applies or rejects them. They expire after a day, and go out of date if the defect is edited first.
          </p>
        </div>
        <div className="w-52">
          <Select aria-label="Which changes" value={status} onChange={(e) => setStatus(e.target.value as 'pending' | 'all')}>
            <option value="pending">Waiting</option>
            <option value="all">All</option>
          </Select>
        </div>
      </div>
      {query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : query.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : items.length === 0 ? (
        <EmptyState
          title={status === 'pending' ? 'No changes waiting' : 'No suggested changes yet'}
          description="Analyse a defect with AI from its page to get suggestions."
          variant="empty"
        />
      ) : (
        <ul className="flex flex-col gap-2" data-testid="ai-approvals-list">
          {items.map((a) => (
            <ApprovalItem key={a.id} approval={a} />
          ))}
        </ul>
      )}
    </section>
  )
}

function ApprovalItem({ approval }: { approval: Approval }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [note, setNote] = useState('')
  const decide = useMutation({
    mutationFn: (action: 'approve' | 'reject' | 'withdraw') =>
      action === 'approve'
        ? approveApproval(approval.id, note)
        : action === 'reject'
          ? rejectApproval(approval.id, note)
          : withdrawApproval(approval.id),
    onSuccess: (result) => {
      showToast('success', `Change ${APPROVAL_STATUS_LABEL[result.status].toLowerCase()}`)
      void queryClient.invalidateQueries({ queryKey: ['ai-approvals'] })
      void queryClient.invalidateQueries({ queryKey: ['defects'] })
    },
    onError: (err) => {
      showToast('error', err instanceof ApiError ? err.message : 'Could not record the decision')
      void queryClient.invalidateQueries({ queryKey: ['ai-approvals'] })
    },
  })
  const label = `${approval.target_display_id ? `${approval.target_display_id} · ` : ''}${approval.target_title}`

  return (
    <li className="flex flex-col gap-2 rounded-[var(--radius-card)] border border-[var(--border)] p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={STATUS_TONE[approval.status]}>{APPROVAL_STATUS_LABEL[approval.status]}</Badge>
        <Link to={defectPath(approval.project_id, approval.target_id)} className="font-medium text-[var(--link)] hover:underline">
          {label}
        </Link>
        <span className="text-xs text-[var(--muted-foreground)]">{approval.project_name}</span>
      </div>
      <ul className="flex flex-col gap-0.5 text-xs">
        {approval.changes.map((c) => (
          <li key={c.field}>
            <span className="font-medium">{SUGGESTIBLE_LABEL[c.field]}:</span> {shown(c.field, c.old)} →{' '}
            <span className="font-medium">{shown(c.field, c.new)}</span>
          </li>
        ))}
      </ul>
      <p className="text-xs text-[var(--muted-foreground)]">
        Proposed by {approval.requested_by_name}, {when(approval.created_at)}
        {approval.status === 'pending'
          ? ` · expires ${when(approval.expires_at)}`
          : approval.decided_by_name
            ? ` · ${APPROVAL_STATUS_LABEL[approval.status].toLowerCase()} by ${approval.decided_by_name}`
            : ''}
        {approval.note ? ` · “${approval.note}”` : ''}
      </p>
      {(approval.can_decide || approval.can_withdraw) && (
        <div className="flex flex-wrap items-center gap-2">
          {approval.can_decide && (
            <>
              <Input
                aria-label={`Note for ${label}`}
                placeholder="Note (optional)"
                value={note}
                maxLength={1000}
                onChange={(e) => setNote(e.target.value)}
                className="h-8 max-w-xs"
              />
              <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate('approve')}>
                Apply
              </Button>
              <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => decide.mutate('reject')}>
                Reject
              </Button>
            </>
          )}
          {approval.can_withdraw && (
            <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate('withdraw')}>
              Withdraw
            </Button>
          )}
        </div>
      )}
    </li>
  )
}
