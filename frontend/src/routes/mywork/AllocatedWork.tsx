import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import type { MyRunCase } from '@/api/myWork'
import { acceptAllocatedItem, claimAllocatedItem, declineAllocatedItem } from '@/api/repositoryAllocation'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/empty-state'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { dueRelative } from '@/lib/dueDate'
import { useToast } from '@/lib/toast'

import type { useClaimableQuery } from './useClaimable'

function refreshWork(queryClient: ReturnType<typeof useQueryClient>) {
  for (const key of ['my-work', 'my-claimable', 'repo-allocations', 'repo-allocation', 'repo-workload']) {
    void queryClient.invalidateQueries({ queryKey: [key] })
  }
}

/** ADR-176: the tester confirms (Accept) or gives back (Decline, with a reason) an allocated test case
 * they have not started. */
export function AllocatedActions({ item }: { item: MyRunCase }) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const [declining, setDeclining] = useState(false)
  const [reason, setReason] = useState('')
  const accept = useMutation({
    mutationFn: () => acceptAllocatedItem(item.id),
    onSuccess: () => {
      refreshWork(queryClient)
      show('success', 'Accepted')
    },
    onError: (err) => show('error', err instanceof ApiError ? err.message : 'Could not accept'),
  })
  const decline = useMutation({
    mutationFn: () => declineAllocatedItem(item.id, reason.trim()),
    onSuccess: () => {
      refreshWork(queryClient)
      setDeclining(false)
      setReason('')
      show('success', 'Given back to the manager')
    },
  })
  if (!item.can_decline && item.accepted) return null
  const error = decline.error instanceof ApiError ? decline.error.message : null
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2 pl-3 text-xs">
      {item.accepted ? (
        <span className="text-[var(--muted-foreground)]">Accepted</span>
      ) : (
        <Button
          size="sm"
          variant="outline"
          className="max-md:min-h-11"
          aria-label={`Accept ${item.title}`}
          disabled={accept.isPending}
          onClick={() => accept.mutate()}
        >
          Accept
        </Button>
      )}
      {item.can_decline && (
        <Button size="sm" variant="ghost" className="max-md:min-h-11" aria-label={`Decline ${item.title}`} onClick={() => setDeclining(true)}>
          Decline
        </Button>
      )}
      {declining && (
        <Dialog open onClose={() => setDeclining(false)} title="Decline this test case">
          <form
            className="flex flex-col gap-3 text-sm"
            onSubmit={(e) => {
              e.preventDefault()
              decline.mutate()
            }}
          >
            <p className="text-[var(--muted-foreground)]">
              {item.title} goes back to your manager unassigned. Say why, so they can give it to someone else.
            </p>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="decline-reason">Reason</Label>
              <Textarea id="decline-reason" required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
            </div>
            {error && (
              <p role="alert" className="text-xs text-[var(--destructive)]">
                {error}
              </p>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" size="sm" onClick={() => setDeclining(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={decline.isPending || reason.trim().length < 3}>
                {decline.isPending ? 'Declining…' : 'Decline'}
              </Button>
            </DialogFooter>
          </form>
        </Dialog>
      )}
    </div>
  )
}

export function ClaimPanel({ query }: { query: ReturnType<typeof useClaimableQuery> }) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const claim = useMutation({
    mutationFn: (runCaseId: string) => claimAllocatedItem(runCaseId),
    onSuccess: () => {
      refreshWork(queryClient)
      show('success', 'It is yours: find it under Run cases')
    },
    onError: (err) => show('error', err instanceof ApiError ? err.message : 'Could not claim it'),
  })
  const rows = query.data ?? []
  if (rows.length === 0) {
    return <EmptyState title="Nothing to claim" description="Test cases your managers open for claiming appear here." />
  }
  return (
    <ul className="flex flex-col gap-2" aria-label="Test cases you can claim">
      {rows.map((r) => (
        <li
          key={r.run_case_id}
          className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-[var(--radius-control)] border border-[var(--border)] px-3 py-2 text-sm max-md:min-h-11"
        >
          <span className="flex min-w-0 flex-col">
            <span className="truncate font-medium">
              {r.repo_display_id && <span className="mr-2 font-mono text-xs text-[var(--muted-foreground)]">{r.repo_display_id}</span>}
              {r.title}
            </span>
            <span className="truncate text-xs text-[var(--muted-foreground)]">
              {r.project_name} · {r.allocation_name} · {r.priority} priority
              {r.due_date && ` · ${dueRelative(r.due_date)}`}
              {r.claim_cap !== null && ` · you hold ${r.held} of ${r.claim_cap}`}
            </span>
          </span>
          <Button
            size="sm"
            className="max-md:min-h-11"
            aria-label={`Claim ${r.title}`}
            disabled={claim.isPending}
            onClick={() => claim.mutate(r.run_case_id)}
          >
            Claim
          </Button>
        </li>
      ))}
    </ul>
  )
}
