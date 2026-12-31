import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus } from 'lucide-react'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { listProjects } from '@/api/projects'
import {
  assignAllocation,
  cancelAllocation,
  cancelAllocationGroup,
  getAllocation,
  getAllocationGroup,
  getAllocationHistory,
  listAllocations,
  listEligibleTesters,
  reassignAllocation,
  updateAllocation,
  type AllocationDetail,
  type AllocationItem,
  type AllocationSummary,
  type AssignmentPlan,
  type Strategy,
} from '@/api/repositoryAllocation'
import type { RepoPriority } from '@/api/repository'
import { testRunPath } from '@/lib/entityRoutes'
import { FilterBar } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { DialogFooter, Drawer } from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { DatePicker } from '@/components/ui/date-picker'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { useDebouncedValue } from '@/lib/useDebouncedValue'
import { useToast } from '@/lib/toast'
import { formatDay, formatWhen } from '@/lib/formatWhen'

import { AllocationWizard } from './AllocationWizard'

const STATUS_TONE: Record<string, BadgeTone> = {
  passed: 'positive',
  failed: 'critical',
  blocked: 'warning',
  in_progress: 'info',
  pending: 'neutral',
  ignored: 'neutral',
}
const date = (d: string | null) => (d ? formatDay(d) : '—')

function ProgressBar({ a }: { a: AllocationSummary }) {
  const p = a.progress
  const done = p.passed + p.failed + p.ignored
  const pct = p.total ? Math.round((done / p.total) * 100) : 0
  return (
    <div className="min-w-32">
      <div
        role="progressbar"
        aria-label={`${a.name} progress`}
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        className="h-2 w-full overflow-hidden rounded-[var(--radius-control)] bg-[var(--muted)]"
      >
        <div className="qth-grow h-full bg-[var(--brand)]" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
        {done}/{p.total} done
        {p.failed ? ` · ${p.failed} failed` : ''}
        {p.overdue ? ` · ${p.overdue} overdue` : ''}
      </p>
    </div>
  )
}

/** Allocations of repository test cases to projects: progress, who holds what, and changes. */
export function AllocationsTab() {
  const { user } = useAuth()
  const canCreate = hasPermission(user, 'allocation.create')
  const [wizard, setWizard] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [openGroupId, setOpenGroupId] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [projectId, setProjectId] = useState('')
  const debounced = useDebouncedValue(search)
  const list = useQuery({
    queryKey: ['repo-allocations', debounced, status, projectId],
    queryFn: () => listAllocations({ search: debounced, status, project_id: projectId }),
  })
  const projects = useQuery({ queryKey: ['alloc-projects'], queryFn: () => listProjects({ page_size: 100 }) })
  const rows = list.data?.items ?? []

  const columns: ResponsiveColumn<AllocationSummary>[] = [
    {
      key: 'name',
      header: 'Allocation',
      card: 'title',
      cell: (r) => (
        <>
          <button type="button" className="text-left font-medium leading-6 text-[var(--brand)] hover:underline" onClick={() => setOpenId(r.id)}>
            {r.name}
          </button>
          <div className="text-xs text-[var(--muted-foreground)]">
            {r.project_name} · {r.priority} priority
            {r.group_id && (
              <>
                {' · '}
                <button type="button" className="text-[var(--brand)] hover:underline" onClick={() => setOpenGroupId(r.group_id)}>
                  Part of a group
                </button>
              </>
            )}
          </div>
        </>
      ),
      cardCell: (r) => (
        <button type="button" className="min-h-11 rounded-[var(--radius-control)] text-left text-base font-medium hover:underline" onClick={() => setOpenId(r.id)}>
          {r.name}
        </button>
      ),
    },
    { key: 'status', header: 'Status', card: 'badge', cell: (r) => <Badge tone={r.status === 'active' ? 'info' : 'neutral'}>{r.status}</Badge> },
    { key: 'progress', header: 'Progress', cell: (r) => <ProgressBar a={r} /> },
    { key: 'testers', header: 'Testers', cell: (r) => (r.testers.length ? r.testers.join(', ') : 'Nobody yet') },
    { key: 'due', header: 'Due', cell: (r) => date(r.due_date) },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-end gap-2">
        <div className="min-w-0 flex-1">
      <FilterBar
        activeCount={(status ? 1 : 0) + (projectId ? 1 : 0)}
        onClear={() => {
          setStatus('')
          setProjectId('')
        }}
        desktopClear={false}
        primary={
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="alloc-search" className="md:sr-only">Search</Label>
            <Input id="alloc-search" className="w-64 max-md:w-full" placeholder="Allocation name" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
        }
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="alloc-f-project" className="md:sr-only">Project</Label>
          <Select id="alloc-f-project" className="w-48" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
            <option value="">All projects</option>
            {(projects.data?.items ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="alloc-f-status" className="md:sr-only">Status</Label>
          <Select id="alloc-f-status" className="w-40" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option>
            <option value="active">Active</option>
            <option value="completed">Completed</option>
            <option value="cancelled">Cancelled</option>
          </Select>
        </div>
      </FilterBar>
        </div>
        <div className="flex flex-wrap gap-2">
        <div className="flex flex-wrap gap-2">
          {canCreate && (
            <Button size="sm" className="max-md:min-h-11" onClick={() => setWizard(true)}>
              <Plus aria-hidden="true" className="size-4" /> New allocation
            </Button>
          )}
        </div>
      </div>
      </div>
      <ResponsiveTable
        fill
        label="Allocations"
        rows={rows}
        rowKey={(r) => r.id}
        columns={columns}
        stateCellClassName="px-4"
        state={
          list.isLoading ? (
            <LoadingBlock label="Loading…" />
          ) : list.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
              Could not load the allocations.
            </p>
          ) : rows.length === 0 ? (
            <EmptyState
              variant={search || status || projectId ? 'filtered' : 'empty'}
              title={search || status || projectId ? 'No allocations match' : 'Nothing has been allocated yet'}
              description={canCreate ? 'Use New allocation to give test cases to a project.' : undefined}
            />
          ) : undefined
        }
      />
      {wizard && (
        <AllocationWizard
          onClose={() => setWizard(false)}
          onCreated={(a) => {
            setWizard(false)
            if (a.group_id && a.group_size > 1) setOpenGroupId(a.group_id)
            else setOpenId(a.id)
          }}
        />
      )}
      {openId && <AllocationDialog id={openId} onClose={() => setOpenId(null)} />}
      {openGroupId && (
        <GroupDialog
          id={openGroupId}
          onClose={() => setOpenGroupId(null)}
          onOpenMember={(memberId) => {
            setOpenGroupId(null)
            setOpenId(memberId)
          }}
        />
      )}
    </div>
  )
}

/** One set given in full to several testers: every tester's own allocation with its progress. */
function GroupDialog({ id, onClose, onOpenMember }: { id: string; onClose: () => void; onOpenMember: (id: string) => void }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show } = useToast()
  const canEdit = hasPermission(user, 'allocation.create')
  const [cancelling, setCancelling] = useState(false)
  const group = useQuery({ queryKey: ['repo-allocation-group', id], queryFn: () => getAllocationGroup(id) })
  const cancel = useMutation({
    mutationFn: () => cancelAllocationGroup(id),
    onSuccess: () => {
      for (const key of ['repo-allocation-group', 'repo-allocation', 'repo-allocations', 'repo-workload', 'alloc-testers']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      setCancelling(false)
      show('success', 'Every allocation in the group was cancelled')
    },
    onError: (err) => {
      setCancelling(false)
      show('error', err instanceof ApiError ? err.message : 'Could not cancel the group')
    },
  })
  const g = group.data
  if (!g) {
    return (
      <Drawer open onClose={onClose} title="Allocation group" className="max-w-3xl">
        {group.isError ? (
          <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
            Could not load this group.
          </p>
        ) : (
          <LoadingBlock label="Loading…" />
        )}
      </Drawer>
    )
  }
  const finished = g.progress.passed + g.progress.failed + g.progress.ignored
  return (
    <Drawer open onClose={onClose} title={g.name} className="max-w-3xl">
      <div className="flex flex-col gap-4 overflow-y-auto text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={g.status === 'active' ? 'info' : 'neutral'}>{g.status}</Badge>
          <span>{g.project_name}</span>
          <span className="text-[var(--muted-foreground)]">
            {g.case_count} test case{g.case_count === 1 ? '' : 's'} given in full to {g.members.length} testers · {finished}/
            {g.progress.total} done in all
          </span>
        </div>
        <ResponsiveTable
          label="Testers in this group"
          rows={g.members}
          rowKey={(m) => m.id}
          columns={[
            { key: 'tester', header: 'Tester', card: 'title', cell: (m) => m.testers.join(', ') || 'Nobody' },
            { key: 'progress', header: 'Progress', cardFull: true, cell: (m) => <ProgressBar a={m} /> },
            { key: 'status', header: 'Status', card: 'badge', cell: (m) => <Badge tone={m.status === 'active' ? 'info' : 'neutral'}>{m.status}</Badge> },
          ]}
          rowActions={(m) => (
            <Button variant="ghost" size="sm" className="max-md:min-h-11" aria-label={`Open ${m.name}`} onClick={() => onOpenMember(m.id)}>
              Open
            </Button>
          )}
        />
        {canEdit && g.status === 'active' && (
          <div>
            <Button variant="outline" size="sm" className="max-md:min-h-11" onClick={() => setCancelling(true)}>
              Cancel the whole group
            </Button>
          </div>
        )}
      </div>
      <ConfirmDialog
        open={cancelling}
        title="Cancel every allocation in this group?"
        description="Test cases nobody has started are marked N/A in their runs. Work already started or finished stays as it is."
        confirmLabel="Cancel the group"
        destructive
        pending={cancel.isPending}
        onConfirm={() => cancel.mutate()}
        onClose={() => setCancelling(false)}
      />
    </Drawer>
  )
}

type Changing = { kind: 'assign' | 'reassign'; ids: string[] } | null

function AllocationDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show } = useToast()
  const canAssign = hasPermission(user, 'allocation.assign')
  const canReassign = hasPermission(user, 'allocation.reassign')
  const canEdit = hasPermission(user, 'allocation.create')
  const detail = useQuery({ queryKey: ['repo-allocation', id], queryFn: () => getAllocation(id) })
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [changing, setChanging] = useState<Changing>(null)
  const [editing, setEditing] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [history, setHistory] = useState(false)

  const refresh = () => {
    for (const key of ['repo-allocation', 'repo-allocations', 'repo-workload', 'alloc-testers']) {
      void queryClient.invalidateQueries({ queryKey: [key] })
    }
  }
  const cancel = useMutation({
    mutationFn: () => cancelAllocation(id),
    onSuccess: () => {
      refresh()
      setCancelling(false)
      show('success', 'Allocation cancelled')
    },
    onError: (err) => {
      setCancelling(false)
      show('error', err instanceof ApiError ? err.message : 'Could not cancel')
    },
  })

  const a = detail.data
  if (detail.isLoading) {
    return (
      <Drawer open onClose={onClose} title="Allocation" className="max-w-3xl">
        <LoadingBlock label="Loading…" />
      </Drawer>
    )
  }
  if (!a) {
    return (
      <Drawer open onClose={onClose} title="Allocation" className="max-w-3xl">
        <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
          Could not load this allocation.
        </p>
      </Drawer>
    )
  }
  const active = a.status === 'active'
  const items = a.items
  const unassigned = items.filter((i) => !i.assignee_id && ['pending', 'in_progress', 'blocked'].includes(i.status))
  const chosen = items.filter((i) => selected.has(i.id))
  const toggle = (itemId: string) =>
    setSelected((cur) => {
      const next = new Set(cur)
      if (next.has(itemId)) next.delete(itemId)
      else next.add(itemId)
      return next
    })

  return (
    // 3.8b: assigning and editing are panels inside this one drawer, not dialogs stacked on it.
    // The drawer's name follows the panel so the screen reader hears where it is.
    <Drawer
      open
      onClose={onClose}
      title={changing ? (changing.kind === 'reassign' ? 'Reassign test cases' : 'Assign test cases') : editing ? 'Edit allocation' : a.name}
      className="max-w-3xl"
    >
      {changing ? (
        <ChangePanel
          a={a}
          changing={changing}
          onClose={() => setChanging(null)}
          onDone={() => {
            setChanging(null)
            setSelected(new Set())
            refresh()
          }}
        />
      ) : editing ? (
        <EditPanel
          a={a}
          onClose={() => setEditing(false)}
          onDone={() => {
            setEditing(false)
            refresh()
          }}
        />
      ) : (
      <>
      <div className="flex flex-col gap-4 overflow-y-auto text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={active ? 'info' : 'neutral'}>{a.status}</Badge>
          {a.allow_claim && (
            <Badge tone="info">Testers can claim{a.claim_cap ? ` (up to ${a.claim_cap} each)` : ''}</Badge>
          )}
          <span>{a.project_name}</span>
          <span className="text-[var(--muted-foreground)]">
            {a.priority} priority · {date(a.start_date)} to {date(a.due_date)}
          </span>
          <Link className="text-[var(--brand)] hover:underline" to={testRunPath(a.project_id, a.test_run_id)}>
            Open the test run
          </Link>
        </div>
        <ProgressBar a={a} />
        {a.note && <p className="text-[var(--muted-foreground)]">{a.note}</p>}

        <div className="flex flex-wrap gap-2">
          {active && canAssign && unassigned.length > 0 && (
            <Button size="sm" className="max-md:min-h-11" onClick={() => setChanging({ kind: 'assign', ids: chosen.length ? chosen.map((i) => i.id) : [] })}>
              Assign {chosen.length ? `${chosen.length} selected` : `${unassigned.length} unassigned`}
            </Button>
          )}
          {active && canReassign && (
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setChanging({ kind: 'reassign', ids: chosen.map((i) => i.id) })}
            >
              Reassign{chosen.length ? ` ${chosen.length} selected` : '…'}
            </Button>
          )}
          {active && canEdit && (
            <Button variant="outline" size="sm" className="max-md:min-h-11" onClick={() => setEditing(true)}>
              Edit
            </Button>
          )}
          {active && canEdit && (
            <Button variant="outline" size="sm" className="max-md:min-h-11" onClick={() => setCancelling(true)}>
              Cancel allocation
            </Button>
          )}
          <Button variant="ghost" size="sm" className="max-md:min-h-11" onClick={() => setHistory((v) => !v)}>
            {history ? 'Hide assignment history' : 'Assignment history'}
          </Button>
        </div>
        {a.warnings.map((w) => (
          <p key={w} className="text-xs text-[var(--status-warning)]">
            {w}
          </p>
        ))}
        {a.excluded.length > 0 && (
          <p className="text-xs text-[var(--muted-foreground)]">
            Left out: {a.excluded.map((p) => `${p.display_id} (${p.message})`).join('; ')}
          </p>
        )}

        <ResponsiveTable
          label="Allocated test cases"
          rows={items}
          rowKey={(i) => i.id}
          columns={ITEM_COLUMNS}
          selection={
            active && (canAssign || canReassign)
              ? {
                  selected,
                  onToggle: toggle,
                  onToggleAll: () =>
                    setSelected(items.every((i) => selected.has(i.id)) ? new Set() : new Set(items.map((i) => i.id))),
                  label: (i) => `Select ${i.title ?? i.repo_display_id}`,
                }
              : undefined
          }
        />
        {history && <HistoryList id={id} />}
      </div>
      <DialogFooter>
        <Button variant="outline" size="sm" onClick={onClose}>
          Close
        </Button>
      </DialogFooter>

      </>
      )}
      <ConfirmDialog
        open={cancelling}
        title="Cancel this allocation?"
        description="Test cases nobody has started are marked N/A in the run. Work already started or finished stays as it is."
        confirmLabel="Cancel allocation"
        destructive
        pending={cancel.isPending}
        onConfirm={() => cancel.mutate()}
        onClose={() => setCancelling(false)}
      />
    </Drawer>
  )
}

const ITEM_COLUMNS: ResponsiveColumn<AllocationItem>[] = [
  {
    key: 'case',
    header: 'Test case',
    card: 'title',
    cell: (i) => (
      <>
        <span className="font-mono">{i.repo_display_id}</span> {i.title}
        {i.suite_name && <div className="text-xs text-[var(--muted-foreground)]">from {i.suite_name} v{i.suite_version}</div>}
      </>
    ),
  },
  {
    key: 'version',
    header: 'Version',
    cell: (i) => (
      <>
        v{i.repo_case_version}
        {i.repo_current_version !== null && i.repo_current_version > i.repo_case_version && (
          <div className="text-xs text-[var(--status-warning)]">v{i.repo_current_version} available</div>
        )}
      </>
    ),
  },
  { key: 'tester', header: 'Tester', cell: (i) => i.assignee_name ?? 'Nobody' },
  {
    key: 'status',
    header: 'Status',
    card: 'badge',
    cell: (i) => (
      <>
        <Badge tone={STATUS_TONE[i.status] ?? 'neutral'}>{i.status.replace(/_/g, ' ')}</Badge>
        {i.overdue && <Badge tone="critical" className="ml-1">overdue</Badge>}
      </>
    ),
  },
  { key: 'due', header: 'Due', cell: (i) => date(i.due_date) },
]

function HistoryList({ id }: { id: string }) {
  const history = useQuery({ queryKey: ['repo-allocation-history', id], queryFn: () => getAllocationHistory(id) })
  return (
    <ol className="flex max-h-56 flex-col gap-1 overflow-y-auto text-xs" aria-label="Assignment history">
      {(history.data ?? []).map((h, n) => (
        <li key={n}>
          {formatWhen(h.assigned_at)}: <span className="font-mono">{h.repo_display_id}</span> to {h.assignee_name} by{' '}
          {h.assigned_by_name}
          {h.ended_at ? ` (until ${formatWhen(h.ended_at)}, ${h.end_reason})` : ''}
          {h.reason ? ` · ${h.reason}` : ''}
        </li>
      ))}
      {history.data?.length === 0 && <li className="text-[var(--muted-foreground)]">Nobody has been assigned yet.</li>}
    </ol>
  )
}

function ChangePanel({
  a,
  changing,
  onClose,
  onDone,
}: {
  a: AllocationDetail
  changing: NonNullable<Changing>
  onClose: () => void
  onDone: () => void
}) {
  const { show } = useToast()
  const testers = useQuery({ queryKey: ['alloc-testers', a.project_id], queryFn: () => listEligibleTesters(a.project_id) })
  const [strategy, setStrategy] = useState<Strategy>('round_robin')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [fromUser, setFromUser] = useState('')
  const [reason, setReason] = useState('')
  const reassign = changing.kind === 'reassign'
  const holders = [...new Map(a.items.filter((i) => i.assignee_id).map((i) => [i.assignee_id as string, i.assignee_name as string])).entries()]

  const plan = (): AssignmentPlan => ({
    strategy,
    assignee_ids: strategy === 'none' ? [] : [...picked],
    manual: {},
  })
  const run = useMutation({
    mutationFn: () =>
      reassign
        ? reassignAllocation(a.id, {
            ...(changing.ids.length ? { item_ids: changing.ids } : { from_user_id: fromUser }),
            assignment: plan(),
            reason: reason || undefined,
          })
        : assignAllocation(a.id, { ...(changing.ids.length ? { item_ids: changing.ids } : {}), assignment: plan() }),
    onSuccess: (result) => {
      show(
        'success',
        `${result.changed} test case${result.changed === 1 ? '' : 's'} ${reassign ? 'moved' : 'assigned'}` +
          (result.skipped.length ? `; ${result.skipped.length} skipped` : ''),
      )
      onDone()
    },
  })
  const error = run.error instanceof ApiError ? run.error.message : null
  const ready = (strategy === 'none' ? reassign : picked.size > 0) && (!reassign || changing.ids.length > 0 || fromUser !== '')

  return (
    <div>
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          run.mutate()
        }}
      >
        {reassign && changing.ids.length === 0 && (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="re-from">Take the open test cases of</Label>
            <Select id="re-from" value={fromUser} onChange={(e) => setFromUser(e.target.value)}>
              <option value="">Choose a tester…</option>
              {holders.map(([uid, name]) => (
                <option key={uid} value={uid}>
                  {name}
                </option>
              ))}
            </Select>
          </div>
        )}
        {reassign && changing.ids.length > 0 && <p>{changing.ids.length} selected test case(s) will move.</p>}
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="re-strategy">Give them to</Label>
          <Select id="re-strategy" value={strategy} onChange={(e) => setStrategy(e.target.value as Strategy)}>
            <option value="round_robin">The chosen testers, in turn</option>
            <option value="least_loaded">The chosen tester with the least open work</option>
            {reassign && <option value="none">Nobody (take them back)</option>}
          </Select>
        </div>
        {strategy !== 'none' && (
          <fieldset className="flex flex-col gap-1">
            <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">Testers</legend>
            {(testers.data ?? []).map((t) => (
              <label key={t.user_id} className="flex min-h-11 items-center gap-2 md:min-h-6">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--brand)]"
                  checked={picked.has(t.user_id)}
                  onChange={(e) =>
                    setPicked((cur) => {
                      const next = new Set(cur)
                      if (e.target.checked) next.add(t.user_id)
                      else next.delete(t.user_id)
                      return next
                    })
                  }
                />
                {t.name}
                <span className="text-xs text-[var(--muted-foreground)]">{t.open_cases} open</span>
              </label>
            ))}
          </fieldset>
        )}
        {reassign && (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="re-reason">Reason (kept in the history)</Label>
            <Input id="re-reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
        )}
        {error && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={!ready || run.isPending}>
            {run.isPending ? 'Saving…' : reassign ? 'Reassign' : 'Assign'}
          </Button>
        </DialogFooter>
      </form>
    </div>
  )
}

function EditPanel({ a, onClose, onDone }: { a: AllocationDetail; onClose: () => void; onDone: () => void }) {
  const { show } = useToast()
  const [name, setName] = useState(a.name)
  const [priority, setPriority] = useState<RepoPriority>(a.priority)
  const [start, setStart] = useState(a.start_date ?? '')
  const [due, setDue] = useState(a.due_date ?? '')
  const [allowClaim, setAllowClaim] = useState(a.allow_claim)
  const [claimCap, setClaimCap] = useState(a.claim_cap ? String(a.claim_cap) : '')
  const save = useMutation({
    mutationFn: () =>
      updateAllocation(a.id, {
        name,
        priority,
        start_date: start || null,
        due_date: due || null,
        allow_claim: allowClaim,
        claim_cap: allowClaim && claimCap !== '' ? Number(claimCap) : null,
      }),
    onSuccess: () => {
      show('success', 'Saved')
      onDone()
    },
  })
  const error = save.error instanceof ApiError ? save.error.message : null
  return (
    <div>
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="ed-name">Name</Label>
          <Input id="ed-name" required minLength={3} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="ed-priority">Priority</Label>
          <Select id="ed-priority" value={priority} onChange={(e) => setPriority(e.target.value as RepoPriority)}>
            {(['Low', 'Medium', 'High', 'Critical'] as const).map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </Select>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ed-start">Start date</Label>
            <DatePicker id="ed-start" value={start} onChange={(e) => setStart(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ed-due">Due date</Label>
            <DatePicker id="ed-due" value={due} onChange={(e) => setDue(e.target.value)} />
          </div>
        </div>
        <p className="text-xs text-[var(--muted-foreground)]">A new due date applies to the test cases not yet executed.</p>
        <label className="flex min-h-11 items-center gap-2 md:min-h-6">
          <input type="checkbox" className="size-4 accent-[var(--brand)]" checked={allowClaim} onChange={(e) => setAllowClaim(e.target.checked)} />
          Let testers claim unassigned test cases
        </label>
        {allowClaim && (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ed-claim-cap">Most open test cases one tester may hold (optional)</Label>
            <Input id="ed-claim-cap" type="number" min={1} max={1000} className="w-32" value={claimCap} onChange={(e) => setClaimCap(e.target.value)} />
          </div>
        )}
        {error && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={save.isPending}>
            {save.isPending ? 'Saving…' : 'Save'}
          </Button>
        </DialogFooter>
      </form>
    </div>
  )
}
