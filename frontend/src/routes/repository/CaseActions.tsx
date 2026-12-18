import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import {
  approveRepoCase,
  archiveRepoCase,
  deprecateRepoCase,
  getWorkflow,
  rejectRepoCase,
  restoreRepoCase,
  submitRepoCase,
  withdrawRepoCase,
  type RepoCase,
} from '@/api/repository'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'

const STATUS_TONE: Record<string, BadgeTone> = {
  draft: 'neutral',
  ready_for_review: 'warning',
  approved: 'positive',
  deprecated: 'critical',
}

type Doing = 'submit' | 'approve' | 'reject' | 'withdraw' | 'deprecate' | 'archive' | 'restore'

/** The review state of a case and the actions its status allows. The server decides whether an
 * action is permitted (role of the step, not your own submission); the buttons only follow what
 * it reports and what the user's permissions are. */
export function CaseActions({ c, onChanged }: { c: RepoCase; onChanged: () => void }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')
  const [confirm, setConfirm] = useState<'deprecate' | 'archive' | null>(null)

  const workflow = useQuery({ queryKey: ['repo-workflow'], queryFn: getWorkflow, retry: false })
  const mode = workflow.data?.mode ?? 'single'
  const canEdit = hasPermission(user, 'repository.edit')
  const canApprove = hasPermission(user, 'repository.approve')
  const canPublish = hasPermission(user, 'repository.publish')
  const approval = c.current_approval
  const archived = c.archived_at !== null

  const run = useMutation({
    mutationFn: ({ what, text }: { what: Doing; text?: string }) => {
      switch (what) {
        case 'submit':
          return submitRepoCase(c.id)
        case 'approve':
          return approveRepoCase(c.id)
        case 'reject':
          return rejectRepoCase(c.id, text ?? '')
        case 'withdraw':
          return withdrawRepoCase(c.id)
        case 'deprecate':
          return deprecateRepoCase(c.id)
        case 'archive':
          return archiveRepoCase(c.id)
        default:
          return restoreRepoCase(c.id)
      }
    },
    onSuccess: (_data, { what }) => {
      for (const key of ['repo-cases', 'repo-hierarchy', 'repo-case', 'repo-approvals']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
      const done: Record<Doing, string> = {
        submit: mode === 'none' ? 'Published' : 'Submitted for review',
        approve: 'Approved',
        reject: 'Sent back with your reason',
        withdraw: 'Review withdrawn',
        deprecate: 'Deprecated',
        archive: 'Archived',
        restore: 'Restored',
      }
      showToast('success', done[what])
      setRejecting(false)
      setReason('')
      setConfirm(null)
      onChanged()
    },
    onError: (err) => {
      setConfirm(null)
      showToast('error', err instanceof ApiError ? err.message : 'That did not work')
    },
  })

  const buttons: React.ReactNode[] = []
  const add = (label: string, what: Doing, variant: 'default' | 'outline' = 'outline') =>
    buttons.push(
      <Button
        key={what}
        type="button"
        size="sm"
        variant={variant}
        className="max-md:min-h-11"
        disabled={run.isPending}
        onClick={() => {
          if (what === 'reject') setRejecting(true)
          else if (what === 'deprecate' || what === 'archive') setConfirm(what)
          else run.mutate({ what })
        }}
      >
        {label}
      </Button>,
    )

  if (archived) {
    if (canEdit) add('Restore', 'restore')
  } else {
    if (c.status === 'draft' && canEdit && (mode !== 'none' || canPublish))
      add(mode === 'none' ? 'Publish' : 'Submit for review', 'submit', 'default')
    if (c.status === 'ready_for_review') {
      if (approval?.can_decide && canApprove) {
        add('Approve', 'approve', 'default')
        add('Reject…', 'reject')
      }
      if (canEdit) add('Withdraw', 'withdraw')
    }
    if (c.status === 'approved' && canPublish) add('Deprecate', 'deprecate')
    if (canEdit && c.status !== 'ready_for_review') add('Archive', 'archive')
  }

  const banner = (() => {
    if (!approval) return null
    if (approval.status === 'pending')
      return `Under review: step ${approval.current_step} of ${approval.total_steps}${
        approval.waiting_for ? ` (${approval.waiting_for})` : ''
      } for version ${approval.version_number}, submitted by ${approval.submitted_by_name ?? 'someone'}.`
    if (approval.status === 'rejected') {
      const d = approval.decisions.find((x) => x.decision === 'rejected')
      return `Sent back at "${d?.step_name}" by ${d?.decided_by_name ?? 'a reviewer'}: ${d?.reason ?? ''}`
    }
    return null
  })()

  return (
    <div className="flex flex-col gap-2 rounded-[var(--radius-control)] border border-[var(--border)] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={STATUS_TONE[c.status] ?? 'neutral'}>{c.status.replace(/_/g, ' ')}</Badge>
        {archived && <Badge>archived</Badge>}
        <span className="text-xs text-[var(--muted-foreground)]">Version {c.version_number}</span>
        <div className="ml-auto flex flex-wrap gap-2">{buttons}</div>
      </div>
      {banner && (
        <p
          className={
            approval?.status === 'rejected'
              ? 'text-sm text-[var(--status-serious)]'
              : 'text-sm text-[var(--muted-foreground)]'
          }
        >
          {banner}
        </p>
      )}
      {c.status === 'ready_for_review' && approval && !approval.can_decide && canApprove && (
        <p className="text-xs text-[var(--muted-foreground)]">
          You cannot decide this one: it is not your step, or you submitted it.
        </p>
      )}

      <Dialog open={rejecting} onClose={() => setRejecting(false)} title="Send back for changes">
        <form
          className="flex flex-col gap-4 text-sm"
          onSubmit={(e) => {
            e.preventDefault()
            run.mutate({ what: 'reject', text: reason })
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="reject-reason">Reason (the author will see it)</Label>
            <Textarea
              id="reject-reason"
              autoFocus
              required
              minLength={3}
              maxLength={2000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" size="sm" onClick={() => setRejecting(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={run.isPending || reason.trim().length < 3}>
              {run.isPending ? 'Sending…' : 'Send back'}
            </Button>
          </DialogFooter>
        </form>
      </Dialog>

      <ConfirmDialog
        open={confirm !== null}
        title={confirm === 'deprecate' ? 'Deprecate this test case?' : 'Archive this test case?'}
        description={
          confirm === 'deprecate'
            ? 'A deprecated case can no longer change. It stays visible and can be archived.'
            : 'It leaves the normal list and the counts. You can restore it later.'
        }
        confirmLabel={confirm === 'deprecate' ? 'Deprecate' : 'Archive'}
        pending={run.isPending}
        onConfirm={() => confirm && run.mutate({ what: confirm })}
        onClose={() => setConfirm(null)}
      />
    </div>
  )
}
