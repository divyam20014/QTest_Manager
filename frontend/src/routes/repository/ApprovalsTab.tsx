import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { getApprovalInbox, getHierarchy, type InboxItem } from '@/api/repository'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { SegmentedToggle } from '@/components/ui/segmented'
import { formatDay } from '@/lib/formatWhen'

import { RepoCaseDialog } from './RepoCaseDialog'

/** Reviews waiting for a decision. "Waiting for me" keeps the ones the server says the signed-in
 * user may decide now (the step's role, and not their own submission). */
export function ApprovalsTab() {
  const [mine, setMine] = useState(true)
  const [openId, setOpenId] = useState<string | null>(null)
  const inbox = useQuery({
    queryKey: ['repo-approvals', 'inbox', mine],
    queryFn: () => getApprovalInbox(mine),
  })
  const hierarchy = useQuery({ queryKey: ['repo-hierarchy'], queryFn: getHierarchy })
  const rows = inbox.data?.items ?? []

  const columns: ResponsiveColumn<InboxItem>[] = [
    {
      key: 'title',
      header: 'Test case',
      card: 'title',
      cell: (r) => (
        <>
          <button
            type="button"
            className="text-left font-medium leading-6 text-[var(--brand)] hover:underline"
            onClick={() => setOpenId(r.test_case_id)}
          >
            {r.title}
          </button>
          <div className="font-mono text-xs text-[var(--muted-foreground)]">{r.display_id}</div>
        </>
      ),
      cardCell: (r) => (
        <button type="button" className="min-h-11 rounded-[var(--radius-control)] text-left text-base font-medium hover:underline" onClick={() => setOpenId(r.test_case_id)}>
          {r.title}
        </button>
      ),
    },
    { key: 'version', header: 'Version', cell: (r) => `v${r.approval.version_number}` },
    {
      key: 'step',
      header: 'Waiting for',
      card: 'badge',
      cell: (r) => (
        <Badge tone="warning">
          Step {r.approval.current_step}/{r.approval.total_steps}
          {r.approval.waiting_for ? ` · ${r.approval.waiting_for}` : ''}
        </Badge>
      ),
    },
    {
      key: 'by',
      header: 'Submitted by',
      cell: (r) => `${r.approval.submitted_by_name ?? 'someone'}, ${formatDay(r.approval.submitted_at)}`,
    },
    {
      key: 'open',
      header: '',
      cell: (r) => (
        <Button variant="outline" size="sm" className="max-md:min-h-11" onClick={() => setOpenId(r.test_case_id)}>
          {r.approval.can_decide ? 'Review' : 'View'}
        </Button>
      ),
      card: 'none',
    },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-[var(--muted-foreground)]">
          Open a test case to read it, then approve it or send it back with a reason.
        </p>
        <SegmentedToggle
          label="Which reviews"
          value={mine ? 'mine' : 'all'}
          onChange={(v) => setMine(v === 'mine')}
          options={[
            { value: 'mine', label: 'Waiting for me' },
            { value: 'all', label: 'All pending' },
          ]}
        />
      </div>
      <ResponsiveTable
        label="Reviews waiting for a decision"
        rows={rows}
        rowKey={(r) => r.approval.id}
        columns={columns}
        stateCellClassName="px-4"
        fill
        state={
          inbox.isLoading ? (
            <LoadingBlock label="Loading…" />
          ) : inbox.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
              Could not load the reviews.
            </p>
          ) : rows.length === 0 ? (
            <EmptyState
              title={mine ? 'Nothing is waiting for you' : 'No reviews are pending'}
              description={mine ? 'Reviews you can decide will appear here.' : undefined}
            />
          ) : undefined
        }
      />
      {openId && hierarchy.data && (
        <RepoCaseDialog id={openId} hierarchy={hierarchy.data} canEdit={false} onClose={() => setOpenId(null)} />
      )}
    </div>
  )
}
