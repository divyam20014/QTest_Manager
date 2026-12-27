import { ChevronDown, ChevronRight } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'

import { hasPermission } from '@/api/auth'
import { getProject, listProjectMembers } from '@/api/projects'
import { getProjectTaskTree, listTasks, listTaskStatuses, type Task } from '@/api/tasks'
import { TaskStatusBadge } from '@/components/TaskStatusBadge'
import { useColumnPrefs, type TableColumnDef } from '@/components/table/tablePrefs'
import { ColumnVisibilityMenu } from '@/components/table/ColumnVisibilityMenu'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Pagination } from '@/components/ui/pagination'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { PageHeader } from '@/components/ui/PageHeader'
import { SegmentedToggle } from '@/components/ui/segmented'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { MAX_BULK_SELECTION } from '@/lib/bulkActions'
import { useToast } from '@/lib/toast'
import { orderTree, subTaskProgress, visibleRows } from '@/lib/taskTree'
import { useDebouncedValue } from '@/lib/useDebouncedValue'
import { useUrlFilters } from '@/lib/useUrlFilters'
import { NewRequirementDialog } from '@/routes/requirements/NewRequirementDialog'
import { TaskBulkBar } from '@/routes/tasks/TaskBulkBar'
import { TaskDialog } from '@/routes/tasks/TaskDialog'
import { TasksBoard } from '@/routes/tasks/TasksBoard'
import { Backlog } from '@/routes/tasks/Backlog'
import { listMilestones, listSprints } from '@/api/planning'
import { RequirementsView } from '@/routes/tasks/RequirementsView'
import { Sprints } from '@/routes/tasks/Sprints'
import { formatHours, waitingLabel } from '@/lib/planning'

const PAGE_SIZE = 25

const TASK_COLUMNS: TableColumnDef[] = [
  { key: 'id', label: 'ID' },
  { key: 'title', label: 'Title', alwaysVisible: true },
  { key: 'status', label: 'Status' },
  { key: 'priority', label: 'Priority' },
  { key: 'type', label: 'Type', defaultHidden: true },
  { key: 'estimate', label: 'Estimate', defaultHidden: true },
  { key: 'assignee', label: 'Assignee' },
  { key: 'due', label: 'Due' },
  { key: 'progress', label: 'Sub-tasks' },
  { key: 'links', label: 'Linked items' },
]

const FILTER_DEFAULTS = { q: '', status: '', assignee: '', milestone: '', sprint: '', view: 'tree', page: '1', task: '', action: '' }

/** The project's Tasks tab (ADR-127): the hierarchy of tasks and sub-tasks, or a filtered flat list. */
export function TasksList() {
  const { projectId = '' } = useParams<{ projectId: string }>()
  const { user } = useAuth()
  const canManage = hasPermission(user, 'task.manage')
  const canTransition = hasPermission(user, 'task.transition')
  const canCreateRequirement = hasPermission(user, 'requirement.manage')
  const [newRequirement, setNewRequirement] = useState(false)
  const columnPrefs = useColumnPrefs('tasks-list', TASK_COLUMNS)
  const urlFilters = useUrlFilters(FILTER_DEFAULTS)
  const v = urlFilters.values
  const page = Number(v.page) || 1
  // The layout last used inside Tasks, so leaving for the Backlog and coming back keeps it (3.6).
  const lastLayout = useRef<'tree' | 'flat' | 'board'>('tree')
  if (v.view === 'flat' || v.view === 'board') lastLayout.current = v.view
  else if (v.view === 'tree') lastLayout.current = 'tree'
  // The top bar's "+ New > Requirement" links here with ?action=new-requirement (ADR-128).
  const { setFilter } = urlFilters
  useEffect(() => {
    if (v.action === 'new-requirement') {
      if (canCreateRequirement) setNewRequirement(true)
      setFilter('action', '')
    }
  }, [v.action, canCreateRequirement, setFilter])
  const [searchText, setSearchText] = useState(v.q)
  const debouncedSearch = useDebouncedValue(searchText.trim(), 300)
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())

  // Dialog state: editing the task named in the URL (so a link can open it), or creating.
  const [creating, setCreating] = useState<{ parentId: string | null } | null>(null)
  // The top bar's "+ New > Task" links here with ?action=new-task (2.2).
  useEffect(() => {
    if (v.action === 'new-task') {
      if (canManage) setCreating({ parentId: null })
      setFilter('action', '')
    }
  }, [v.action, canManage, setFilter])
  const editingId = v.task || null

  const projectQuery = useQuery({
    queryKey: ['projects', projectId],
    queryFn: () => getProject(projectId),
    enabled: !!projectId,
  })
  const canPlan = hasPermission(user, 'planning.manage') && !projectQuery.data?.archived_at
  const statusesQuery = useQuery({ queryKey: ['task-statuses'], queryFn: listTaskStatuses })
  const membersQuery = useQuery({
    queryKey: ['project-members', projectId],
    queryFn: () => listProjectMembers(projectId),
    enabled: !!projectId && canManage,
  })

  const board = v.view === 'board'
  // The backlog has its own order and shows every open task, so the filters do not apply to it.
  const backlog = v.view === 'backlog'
  // The sprints view uses `sprint` to say which sprint is open; elsewhere it filters by it.
  const sprintsView = v.view === 'sprints'
  // The backlog and sprints views list their own tasks, so the filters do not apply to them.
  const requirementsView = v.view === 'requirements'
  const ownView = backlog || sprintsView || requirementsView
  // The board filters by search, assignee and sprint only: its columns are the statuses.
  const filtered =
    debouncedSearch !== '' || v.assignee !== '' || (!board && (v.status !== '' || v.milestone !== '' || v.sprint !== ''))
  const flat = !board && !ownView && (filtered || v.view === 'flat')

  const treeQuery = useQuery({
    queryKey: ['tasks', 'tree', projectId],
    queryFn: () => getProjectTaskTree(projectId),
    enabled: !!projectId && !flat && !board && !ownView,
  })
  const listQuery = useQuery({
    queryKey: ['tasks', 'list', projectId, debouncedSearch, v.status, v.assignee, v.milestone, v.sprint, page],
    queryFn: () =>
      listTasks(projectId, {
        page,
        page_size: PAGE_SIZE,
        q: debouncedSearch || undefined,
        status_id: v.status || undefined,
        assignee_id: v.assignee || undefined,
        milestone_id: v.milestone || undefined,
        sprint_id: v.sprint || undefined,
      }),
    enabled: !!projectId && flat && !board,
  })
  const query = flat ? listQuery : treeQuery
  // Only to name the milestone a "View tasks" link filtered by.
  const milestonesQuery = useQuery({
    queryKey: ['milestones', projectId],
    queryFn: () => listMilestones(projectId),
    enabled: !!projectId && v.milestone !== '',
  })
  const milestoneName = milestonesQuery.data?.find((m) => m.id === v.milestone)?.name
  const sprintsQuery = useQuery({
    queryKey: ['sprints', projectId],
    queryFn: () => listSprints(projectId),
    enabled: !!projectId && v.sprint !== '' && !ownView,
  })
  const sprintName = sprintsQuery.data?.find((s) => s.id === v.sprint)?.name

  const rows = useMemo(() => {
    if (flat) return listQuery.data?.items ?? []
    return visibleRows(orderTree(treeQuery.data?.items ?? []), collapsed)
  }, [flat, listQuery.data, treeQuery.data, collapsed])
  const total = flat ? (listQuery.data?.total ?? 0) : (treeQuery.data?.total ?? 0)
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  // The hierarchy holds the first tasks only when the project has more than the API sends in one go.
  const treeCapped = !flat && !board && !ownView && (treeQuery.data?.total ?? 0) > (treeQuery.data?.items.length ?? 0)

  function toggle(id: string) {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // ADR-186 bulk selection: kept while the filters are unchanged, cleared when they change (the key).
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  type Picked = Pick<Task, 'title' | 'is_requirements_home'>
  const selectionKey = JSON.stringify([projectId, debouncedSearch, v.status, v.assignee, v.milestone, v.sprint, v.view])
  const [selection, setSelection] = useState<{ key: string; items: Map<string, Picked> }>({ key: selectionKey, items: new Map() })
  const picked = selection.key === selectionKey ? selection.items : new Map<string, Picked>()
  function updateSelection(change: (next: Map<string, Picked>) => void) {
    const next = new Map(picked)
    change(next)
    setSelection({ key: selectionKey, items: next })
  }
  const addCapped = (next: Map<string, Picked>, t: Task) => {
    if (next.size >= MAX_BULK_SELECTION) return false
    next.set(t.id, { title: t.title, is_requirements_home: t.is_requirements_home })
    return true
  }
  const capMessage = `You can select at most ${MAX_BULK_SELECTION} tasks`
  const bulkEnabled = (canManage || canTransition) && !projectQuery.data?.archived_at
  const bulkSelection = {
    selected: new Set(picked.keys()),
    label: (t: Task) => `Select ${t.title}`,
    onToggle: (id: string) => {
      const t = rows.find((r) => r.id === id)
      if (!t) return
      updateSelection((next) => {
        if (next.has(id)) next.delete(id)
        else if (!addCapped(next, t)) showToast('error', capMessage)
      })
    },
    onToggleAll: () => {
      const allShown = rows.length > 0 && rows.every((t) => picked.has(t.id))
      updateSelection((next) => {
        if (allShown) rows.forEach((t) => next.delete(t.id))
        else if (!rows.every((t) => next.has(t.id) || addCapped(next, t))) showToast('error', capMessage)
      })
    },
  }

  const columns: ResponsiveColumn<Task>[] = [
    {
      key: 'id',
      header: 'ID',
      card: 'meta',
      tdClassName: 'font-mono text-xs whitespace-nowrap',
      cell: (t) => t.display_id ?? '—',
    },
    {
      key: 'title',
      header: 'Title',
      card: 'title',
      tdClassName: 'font-medium',
      cell: (t) => (
        <div className="flex items-center gap-1" style={{ paddingLeft: flat ? 0 : t.depth * 20 }}>
          {!flat &&
            (t.sub_task_count > 0 ? (
              <button
                type="button"
                aria-expanded={!collapsed.has(t.id)}
                aria-label={`${collapsed.has(t.id) ? 'Expand' : 'Collapse'} sub-tasks of ${t.title}`}
                className="inline-flex size-6 shrink-0 items-center justify-center rounded-[var(--radius-control)] hover:bg-[var(--muted)]"
                onClick={() => toggle(t.id)}
              >
                {collapsed.has(t.id) ? <ChevronRight className="size-4" /> : <ChevronDown className="size-4" />}
              </button>
            ) : (
              <span aria-hidden="true" className="inline-block size-6 shrink-0" />
            ))}
          <Link to={`/projects/${projectId}/tasks/${t.id}`} className="leading-6 underline-offset-2 hover:underline">
            {t.title}
          </Link>
          {waitingLabel(t) && (
            <Badge tone="warning" className="ml-1 shrink-0">
              {waitingLabel(t)}
            </Badge>
          )}
          {t.is_requirements_home && (
            <Badge tone="info" className="ml-1 shrink-0">
              Default for requirements
            </Badge>
          )}
        </div>
      ),
      cardCell: (t) => (
        <Link to={`/projects/${projectId}/tasks/${t.id}`} className="font-medium leading-6 underline-offset-2 hover:underline">
          {t.depth > 0 ? '↳ ' : ''}
          {t.title}
        </Link>
      ),
    },
    { key: 'status', header: 'Status', card: 'badge', cell: (t) => <TaskStatusBadge status={t.status} /> },
    { key: 'priority', header: 'Priority', cell: (t) => t.priority },
    { key: 'type', header: 'Type', cell: (t) => t.task_type ?? '—' },
    { key: 'estimate', header: 'Estimate', cell: (t) => formatHours(t.estimate_hours) },
    { key: 'assignee', header: 'Assignee', cell: (t) => t.assignee_name ?? '—' },
    {
      key: 'due',
      header: 'Due',
      cell: (t) =>
        t.due_date ? (
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
            {t.due_date}
            {t.is_overdue && <Badge tone="critical">Overdue</Badge>}
          </span>
        ) : (
          '—'
        ),
    },
    { key: 'progress', header: 'Sub-tasks', cell: (t) => subTaskProgress(t) ?? '—' },
    {
      key: 'links',
      header: 'Linked items',
      cell: (t) => (
        <span className="whitespace-nowrap text-xs text-[var(--muted-foreground)]">
          {t.requirement_count} req · {t.defect_count} defects · {t.test_case_count} tests
        </span>
      ),
    },
  ]

  const memberOptions = membersQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        compactOnPhone
        title={
          <>
            Work items
            {/* The project header above names the project, so phones skip it here. */}
            {projectQuery.data && <span className="max-md:hidden"> — {projectQuery.data.name}</span>}
          </>
        }
        description="Group requirements, test cases and defects under tasks, and break a task into sub-tasks."
        actions={
          <>
            <Link
              to={`/projects/${projectId}/traceability-matrix`}
              className={buttonVariants({ variant: 'outline', size: 'sm' })}
            >
              Traceability matrix
            </Link>
            {canCreateRequirement && (
              <Button variant="outline" size="sm" onClick={() => setNewRequirement(true)}>
                New Requirement
              </Button>
            )}
            {canManage && (
              <Button size="sm" onClick={() => setCreating({ parentId: null })}>
                New Task
              </Button>
            )}
          </>
        }
      />

      <div className="flex flex-wrap items-end gap-3">
        {!ownView && (
        <div className="flex min-w-48 flex-1 flex-col gap-1.5">
          <label htmlFor="task-search" className="text-xs font-medium text-[var(--muted-foreground)]">
            Search
          </label>
          <Input
            id="task-search"
            placeholder="Title or ID"
            value={searchText}
            onChange={(e) => {
              setSearchText(e.target.value)
              urlFilters.setFilters({ q: e.target.value.trim(), page: '1' })
            }}
          />
        </div>
        )}
        {!board && !ownView && (
        <div className="flex min-w-40 flex-col gap-1.5">
          <label htmlFor="task-filter-status" className="text-xs font-medium text-[var(--muted-foreground)]">
            Status
          </label>
          <Select id="task-filter-status" value={v.status} onChange={(e) => urlFilters.setFilters({ status: e.target.value, page: '1' })}>
            <option value="">All statuses</option>
            {(statusesQuery.data ?? []).map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </Select>
        </div>
        )}
        {canManage && !ownView && (
          <div className="flex min-w-40 flex-col gap-1.5">
            <label htmlFor="task-filter-assignee" className="text-xs font-medium text-[var(--muted-foreground)]">
              Assignee
            </label>
            <Select id="task-filter-assignee" value={v.assignee} onChange={(e) => urlFilters.setFilters({ assignee: e.target.value, page: '1' })}>
              <option value="">Anyone</option>
              {memberOptions.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.name}
                </option>
              ))}
            </Select>
          </div>
        )}
        {/* Two controls for two questions (3.6): which part of the plan, and how to lay the tasks out. The
            address still carries one `view`, so every existing link keeps working. */}
        <SegmentedToggle
          label="Task section"
          value={ownView ? (v.view as 'backlog' | 'sprints' | 'requirements') : 'tasks'}
          // Choosing a section starts it without a sprint or milestone filter.
          onChange={(value) =>
            urlFilters.setFilters({ view: value === 'tasks' ? lastLayout.current : value, page: '1', sprint: '', milestone: '' })
          }
          options={[
            { value: 'tasks', label: 'Work items' },
            { value: 'backlog', label: 'Backlog' },
            { value: 'sprints', label: 'Sprints' },
            { value: 'requirements', label: 'Requirements' },
          ]}
        />
        {!ownView && (
          <SegmentedToggle
            label="Task layout"
            value={v.view === 'flat' || v.view === 'board' ? v.view : 'tree'}
            onChange={(value) => urlFilters.setFilters({ view: value, page: '1', sprint: '', milestone: '' })}
            options={[
              { value: 'tree', label: 'Hierarchy' },
              { value: 'flat', label: 'Flat list' },
              { value: 'board', label: 'Board' },
            ]}
          />
        )}
        {!board && !ownView && (
          // Phones show cards, which ignore column choices (as on the other lists).
          <div className="max-md:hidden">
            <ColumnVisibilityMenu
              columns={TASK_COLUMNS}
              isVisible={columnPrefs.isVisible}
              toggleVisible={columnPrefs.toggleVisible}
              showAll={columnPrefs.showAll}
              reset={columnPrefs.resetColumns}
              density={columnPrefs.density}
              setDensity={columnPrefs.setDensity}
            />
          </div>
        )}
      </div>
      {v.milestone !== '' && !board && !ownView && (
        <p role="note" className="flex flex-wrap items-center gap-2 text-sm">
          Showing tasks in milestone {milestoneName ? `“${milestoneName}”` : '…'}
          <Button variant="outline" size="sm" onClick={() => urlFilters.setFilters({ milestone: '', page: '1' })}>
            Show all tasks
          </Button>
        </p>
      )}
      {v.sprint !== '' && !ownView && (
        <p role="note" className="flex flex-wrap items-center gap-2 text-sm">
          Showing tasks in sprint {sprintName ? `“${sprintName}”` : '…'}
          <Button variant="outline" size="sm" onClick={() => urlFilters.setFilters({ sprint: '', page: '1' })}>
            Show all tasks
          </Button>
        </p>
      )}
      {treeCapped && (
        <p role="note" className="text-xs text-[var(--muted-foreground)]">
          Showing the first {treeQuery.data?.items.length} of {treeQuery.data?.total} tasks. Search or filter to find the rest.
        </p>
      )}
      {filtered && !flat && !board && !ownView && (
        <p className="text-xs text-[var(--muted-foreground)]">
          Filters show matching tasks as a flat list. Clear them to return to the hierarchy.
        </p>
      )}

      {backlog ? (
        <Backlog projectId={projectId} canReorder={canManage && !projectQuery.data?.archived_at} canPlan={canPlan} />
      ) : requirementsView ? (
        <RequirementsView projectId={projectId} canImport={canCreateRequirement && !projectQuery.data?.archived_at} />
      ) : sprintsView ? (
        <Sprints projectId={projectId} canPlan={canPlan} selectedId={v.sprint} onSelect={(id) => setFilter('sprint', id)} />
      ) : board ? (
        <TasksBoard
          projectId={projectId}
          statuses={statusesQuery.data ?? []}
          scope={{ q: debouncedSearch || undefined, assignee_id: v.assignee || undefined, sprint_id: v.sprint || undefined }}
          canManage={canManage}
          canTransition={canTransition}
          userId={user?.user_id}
        />
      ) : (
      <ResponsiveTable
        label="Work items"
        prefs={columnPrefs}
        rows={rows}
        rowKey={(t) => t.id}
        columns={columns}
        selection={bulkEnabled ? bulkSelection : undefined}
        loading={query.isLoading}
        state={
          query.isError ? (
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          ) : !query.isLoading && rows.length === 0 ? (
            filtered ? (
              <EmptyState
                variant="filtered"
                title="No tasks match these filters"
                action={
                  <Button variant="outline" size="sm" onClick={() => { setSearchText(''); urlFilters.clearAll() }}>
                    Clear filters
                  </Button>
                }
              />
            ) : (
              <EmptyState
                title="No tasks yet"
                description="Create a task to group the requirements, test cases and defects of a piece of work."
                action={
                  canManage ? (
                    <Button size="sm" onClick={() => setCreating({ parentId: null })}>
                      New Task
                    </Button>
                  ) : undefined
                }
              />
            )
          ) : undefined
        }
      />
      )}

      {picked.size > 0 && bulkEnabled && !board && !ownView && (
        <TaskBulkBar
          selected={picked}
          statuses={statusesQuery.data ?? []}
          members={canManage && membersQuery.data ? membersQuery.data : null}
          canManage={canManage}
          canTransition={canTransition}
          onClear={() => updateSelection((next) => next.clear())}
          onFinished={(failedIds) => {
            queryClient.invalidateQueries({ queryKey: ['tasks'] })
            updateSelection((next) => {
              for (const id of [...next.keys()]) if (!failedIds.includes(id)) next.delete(id)
            })
          }}
        />
      )}

      {flat && totalPages > 1 && (
        <Pagination
          page={page}
          totalPages={totalPages}
          total={total}
          noun="task"
          pageSize={PAGE_SIZE}
          onPageChange={(p) => urlFilters.setFilter('page', String(p))}
        />
      )}

      <NewRequirementDialog open={newRequirement} onClose={() => setNewRequirement(false)} projectId={projectId} />
      <TaskDialog
        key={creating ? `new-${creating.parentId ?? 'root'}` : (editingId ?? 'closed')}
        projectId={projectId}
        open={creating !== null || editingId !== null}
        taskId={creating ? null : editingId}
        parentId={creating?.parentId ?? null}
        onClose={() => {
          setCreating(null)
          urlFilters.setFilter('task', '')
        }}
        onAddSubTask={(parentId) => {
          urlFilters.setFilter('task', '')
          setCreating({ parentId })
        }}
        onOpenTask={(id) => {
          setCreating(null)
          urlFilters.setFilter('task', id)
        }}
      />
    </div>
  )
}
