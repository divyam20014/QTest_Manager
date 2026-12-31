import { useEffect, useState } from 'react'
import { keepPreviousData, useQueries, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'

import { hasPermission } from '@/api/auth'
import { listAllTestRuns, type RunType, type TestRunSummary } from '@/api/execution'
import { getProject, listProjects, type Project } from '@/api/projects'
import { ListFilterField, ListToolbar } from '@/components/list/ListToolbar'
import { RowDetailDrawer, type RowDetailConfig } from '@/components/list/RowDetailDrawer'
import { rowDetailProps } from '@/components/list/rowDetail'
import { buildStatusTabs } from '@/components/list/statusTabs'
import { FilterTabs } from '@/components/ui/filter-tabs'
import { filterTabId } from '@/components/ui/filterTabId'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { useDebouncedValue } from '@/lib/useDebouncedValue'
import { RUN_STATUSES, RUN_STATUS_ICON, RUN_STATUS_LABEL, RUN_STATUS_TONE, runStatusOf, type RunStatus } from './runStatus'
import { ViewsMenu } from '@/components/table/ViewsMenu'
import { useApplyDefaultView, type ViewState } from '@/components/table/viewsHelpers'
import { ColumnVisibilityMenu } from '@/components/table/ColumnVisibilityMenu'
import { useColumnPrefs, type TableColumnDef } from '@/components/table/tablePrefs'
import { CARD_LINK_CLASS, ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/PageHeader'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { Pagination } from '@/components/ui/pagination'
import { Select } from '@/components/ui/select'
import { ViewSwitcher } from '@/components/list/ViewSwitcher'
import { parseViewMode, useViewMode, type ViewMode } from '@/lib/viewMode'
import { useListModes } from '@/lib/workspaceConfig'
import { NewTestRunDialog, RUN_TYPES } from './NewTestRunDialog'
import { RunsBoard } from './RunsBoard'
import { RunsViewNav } from './RunsViewNav'
import { RunsCalendar } from './RunsCalendar'
import { testRunPath } from '@/lib/entityRoutes'
import { useAuth } from '@/lib/auth'
import { formatDay } from '@/lib/formatWhen'

const RUNS_PAGE_SIZE = 50
// ADR-124: runs are also shown as a board by status and on a calendar.
const RUN_BUILT_IN_MODES: readonly ViewMode[] = ['list', 'board', 'calendar']

type OverviewRow = { project: Project; run: TestRunSummary }

// One column set for both scopes. The project column only makes sense across projects; the
// environment and build columns are on by default only inside a project, where they separate runs.
const COLUMN_DEFS: TableColumnDef[] = [
  { key: 'run', label: 'Run', alwaysVisible: true },
  { key: 'status', label: 'Status', alwaysVisible: true },
  { key: 'project', label: 'Project' },
  { key: 'type', label: 'Type' },
  { key: 'environment', label: 'Environment', defaultHidden: true },
  { key: 'build', label: 'Build', defaultHidden: true },
  { key: 'cases', label: 'Cases' },
  { key: 'created', label: 'Created' },
]
const PROJECT_COLUMN_DEFS: TableColumnDef[] = COLUMN_DEFS.filter((c) => c.key !== 'project').map((c) =>
  c.key === 'environment' || c.key === 'build' ? { ...c, defaultHidden: false } : c,
)

const RUN_DETAIL: RowDetailConfig<OverviewRow> = {
  entity: 'test run',
  title: ({ run }) => run.name,
  badges: ({ run }) => (
    <StatusBadge tone={RUN_STATUS_TONE[runStatusOf(run)]} icon={RUN_STATUS_ICON[runStatusOf(run)]}>{RUN_STATUS_LABEL[runStatusOf(run)]}</StatusBadge>
  ),
  fields: ({ run, project }) => [
    { label: 'ID', value: <span className="font-mono text-xs">{run.id.slice(0, 8)}</span> },
    { label: 'Project', value: project.name },
    { label: 'Type', value: run.run_type },
    { label: 'Environment', value: run.environment_name ?? 'Not recorded' },
    { label: 'Build', value: run.build_name ?? 'Not recorded' },
    { label: 'Release', value: run.release_name ?? 'Not recorded' },
    ...(run.allocation_name ? [{ label: 'Allocation', value: run.allocation_name }] : []),
    { label: 'Cases', value: run.case_count },
    { label: 'Created', value: formatDay(run.created_at) },
    { label: 'Finished', value: run.finished_at ? formatDay(run.finished_at) : '—' },
  ],
  href: ({ run }) => testRunPath(run.project_id, run.id),
}

const ALL_COLUMNS: ResponsiveColumn<OverviewRow>[] = [
  {
    key: 'run',
    header: 'Run',
    card: 'title',
    grow: true,
    tdClassName: 'min-w-[16rem]',
    cell: ({ run }) => (
      <Link to={testRunPath(run.project_id, run.id)} title={run.name} className="font-medium leading-6 md:block md:truncate underline-offset-2 hover:underline">
        {run.name}
      </Link>
    ),
    cardCell: ({ run }) => (
      <Link to={testRunPath(run.project_id, run.id)} className={CARD_LINK_CLASS}>
        {run.name}
      </Link>
    ),
  },
  {
    key: 'status',
    header: 'Status',
    card: 'badge',
    cell: ({ run }) => (
      <StatusBadge tone={RUN_STATUS_TONE[runStatusOf(run)]} icon={RUN_STATUS_ICON[runStatusOf(run)]}>{RUN_STATUS_LABEL[runStatusOf(run)]}</StatusBadge>
    ),
  },
  {
    key: 'project',
    header: 'Project',
    cell: ({ project }) => (
      <Link to={`/projects/${project.id}/test-runs`} className="relative z-10 text-[var(--muted-foreground)] hover:underline">
        {project.name}
      </Link>
    ),
  },
  { key: 'type', header: 'Type', tdClassName: 'text-[var(--muted-foreground)]', cell: ({ run }) => run.run_type },
  { key: 'environment', header: 'Environment', tdClassName: 'whitespace-nowrap', cell: ({ run }) => run.environment_name ?? 'Not recorded', cardCell: ({ run }) => run.environment_name },
  { key: 'build', header: 'Build', tdClassName: 'whitespace-nowrap', cell: ({ run }) => run.build_name ?? 'Not recorded', cardCell: ({ run }) => run.build_name },
  { key: 'cases', header: 'Cases', cell: ({ run }) => run.case_count },
  {
    key: 'created',
    header: 'Created',
    tdClassName: 'whitespace-nowrap',
    cardLabel: '',
    cell: ({ run }) => formatDay(run.created_at),
  },
]

/**
 * The one list of test runs. Without `projectId` it is the cross-project "Test Runs" page; with
 * one it is that project's Test Runs tab. Both read the same server-paged endpoint, so filters,
 * saved views, board and calendar behave the same in each place.
 */
export function TestRunsListView({ projectId: scopedProjectId }: { projectId?: string }) {
  const { user } = useAuth()
  const scoped = Boolean(scopedProjectId)
  const columnDefs = scoped ? PROJECT_COLUMN_DEFS : COLUMN_DEFS
  const columns = scoped ? ALL_COLUMNS.filter((c) => c.key !== 'project') : ALL_COLUMNS
  const columnPrefs = useColumnPrefs(scoped ? 'test-runs-list' : 'test-runs-overview', columnDefs)
  const [typeFilter, setTypeFilter] = useState<RunType | ''>('')
  const [createOpen, setCreateOpen] = useState(false)
  // Pass C (deferred item #3): the Dashboard's "Active Test Runs" KPI
  // links here with `?status=in_progress`, a deep link that silently did
  // nothing until this page actually read it. Read once on mount (not a
  // full bidirectional URL sync like Test Cases/Defects got, since this
  // page has only the one boolean toggle) so landing on that link
  // actually pre-filters.
  const [searchParams, setSearchParams] = useSearchParams()
  // The project filter lives in the address, so the sidebar's switcher and this list always agree.
  const pickedProjectId = scoped ? '' : (searchParams.get('projectId') ?? '')
  const projectId = scopedProjectId ?? pickedProjectId
  const setProjectId = (id: string) =>
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (id) next.set('projectId', id)
        else next.delete('projectId')
        return next
      },
      { replace: true },
    )
  // ADR-125: the tenant may switch the board and calendar off; the list is always there.
  const RUN_MODES = useListModes('test_runs', RUN_BUILT_IN_MODES)
  const { mode: viewMode, setMode: setViewMode } = useViewMode('test_runs', RUN_MODES)
  // Bug #9: this previously defaulted to hiding finished runs, so a
  // tenant with only finished runs saw a dead-end "No test runs match"
  // on first visit even though data existed. Show everything by default;
  // the toggle now narrows down to active-only instead of opting in to
  // seeing finished runs at all.
  const initialStatus = searchParams.get('status')
  const [status, setStatus] = useState<RunStatus | ''>(
    (RUN_STATUSES as string[]).includes(initialStatus ?? '') ? (initialStatus as RunStatus) : '',
  )
  const [search, setSearch] = useState('')
  const debouncedSearch = useDebouncedValue(search.trim(), 300)
  const [detailRow, setDetailRow] = useState<OverviewRow | null>(null)

  // ADR-096: saved views map onto this page's two local filters.
  const applyView = (view: ViewState) => {
    setTypeFilter((RUN_TYPES as string[]).includes(view.filters.runType ?? '') ? (view.filters.runType as RunType) : '')
    const saved = view.filters.status ?? (view.filters.activeOnly === 'true' ? 'in_progress' : '')
    setStatus((RUN_STATUSES as string[]).includes(saved) ? (saved as RunStatus) : '')
    // The project, the saved view mode and the calendar's overdue switch live in the URL; one update sets them all.
    const mode = parseViewMode(view.filters.view, RUN_MODES)
    setSearchParams(
      (prev) => {
        const p = new URLSearchParams(prev)
        if (!scoped && view.filters.projectId) p.set('projectId', view.filters.projectId)
        else p.delete('projectId')
        if (mode) p.set('view', mode)
        if (view.filters.overdue === 'true') p.set('overdue', 'true')
        else p.delete('overdue')
        return p
      },
      { replace: true },
    )
  }
  useApplyDefaultView('test_runs', Boolean(pickedProjectId) || Boolean(status) || Boolean(typeFilter), applyView)

  const projectsQuery = useQuery({
    queryKey: ['projects', 'all'],
    queryFn: () => listProjects({ page_size: 100 }),
  })
  const projects = projectsQuery.data?.items ?? []
  const scopedProjectQuery = useQuery({
    queryKey: ['projects', scopedProjectId],
    queryFn: () => getProject(scopedProjectId!),
    enabled: scoped,
  })

  // The top bar's "+ New" menu (lib/quickCreate.ts) links to a project's runs with ?action=create.
  useEffect(() => {
    if (scoped && searchParams.get('action') === 'create') {
      setCreateOpen(true)
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          next.delete('action')
          return next
        },
        { replace: true },
      )
    }
  }, [scoped, searchParams, setSearchParams])

  // ADR-078: the server pages the runs across every project the caller can see (newest
  // first), so one page is downloaded however many projects and runs exist. The page
  // resets to 1 when a filter changes.
  const filterKey = `${projectId}|${status}|${typeFilter}|${debouncedSearch}`
  const [paging, setPaging] = useState({ key: filterKey, page: 1 })
  const page = paging.key === filterKey ? paging.page : 1
  const runsQuery = useQuery({
    queryKey: ['test-runs', 'list', { projectId, status, typeFilter, search: debouncedSearch, page }],
    queryFn: () =>
      listAllTestRuns({
        project_id: projectId || undefined,
        status: status || undefined,
        run_type: typeFilter || undefined,
        search: debouncedSearch || undefined,
        page,
        page_size: RUNS_PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  })
  // Status tab counts: a one-row request per tab (only `total` is read), under the project and
  // search filters. "All" is the sum of the three statuses.
  const countQueries = useQueries({
    queries: RUN_STATUSES.map((s) => ({
      queryKey: ['test-runs', 'list', 'count', { s, projectId, typeFilter, search: debouncedSearch }],
      queryFn: () =>
        listAllTestRuns({
          project_id: projectId || undefined,
          status: s,
          run_type: typeFilter || undefined,
          search: debouncedSearch || undefined,
          page: 1,
          page_size: 1,
        }).then((r) => r.total),
      placeholderData: keepPreviousData,
    })),
  })
  const countsReady = countQueries.every((q) => q.data !== undefined)
  const statusCounts = Object.fromEntries(RUN_STATUSES.map((s, i) => [s, countQueries[i].data ?? 0]))
  const statusTabs = buildStatusTabs({
    order: RUN_STATUSES,
    counts: statusCounts,
    total: Object.values(statusCounts).reduce((a, b) => a + b, 0),
    ready: countsReady,
    labels: RUN_STATUS_LABEL,
  })
  const chips = [
    ...(!scoped && pickedProjectId
      ? [{ key: 'project', label: 'Project', value: projects.find((p) => p.id === pickedProjectId)?.name ?? pickedProjectId }]
      : []),
    ...(typeFilter ? [{ key: 'type', label: 'Type', value: typeFilter }] : []),
  ]
  const clearFilters = () => {
    setProjectId('')
    setTypeFilter('')
  }
  const isLoading = runsQuery.isLoading
  const total = runsQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / RUNS_PAGE_SIZE))
  // Runs can be deleted while on a later page: if that page no longer exists, step back to
  // the last one that does (a state update during render, which React re-runs immediately).
  if (runsQuery.data && runsQuery.data.items.length === 0 && page > totalPages) {
    setPaging({ key: filterKey, page: totalPages })
  }
  // The project list holds up to 100 projects; a run in one beyond that still shows,
  // just without a project name.
  const projectsById = new Map(projects.map((p) => [p.id, p]))
  const pageRows: OverviewRow[] = (runsQuery.data?.items ?? []).map((run) => ({
    project:
      projectsById.get(run.project_id) ??
      (scopedProjectQuery.data?.id === run.project_id ? scopedProjectQuery.data : undefined) ??
      ({ id: run.project_id, name: 'Project' } as Project),
    run,
  }))
  return (
    <div className="flex flex-col gap-3">
      <PageHeader
        title="Test Runs"
        // Inside a project the header above already says whose runs these are.
        description={scoped ? undefined : 'Test runs across every project you can see.'}
        actions={scoped ? <Button onClick={() => setCreateOpen(true)}>New Test Run</Button> : undefined}
      />

      {!scoped && <RunsViewNav current="runs" />}

      {viewMode === 'list' && (
        <FilterTabs
          label="Test run status"
          items={statusTabs}
          value={status}
          onChange={(key) => setStatus(key as RunStatus | '')}
          panelId="runs-panel"
        />
      )}

      <ListToolbar
        search={{ id: 'runs-search', value: search, onChange: setSearch, placeholder: 'Search runs by name…' }}
        activeCount={chips.length}
        onClearFilters={clearFilters}
        chips={chips}
        onRemoveChip={(key) => (key === 'type' ? setTypeFilter('') : setProjectId(''))}
        view={<ViewSwitcher modes={RUN_MODES} value={viewMode} onChange={setViewMode} />}
        saved={
          <ViewsMenu
            listKey="test_runs"
            current={{
              filters: {
                ...(!scoped && pickedProjectId ? { projectId: pickedProjectId } : {}),
                ...(typeFilter ? { runType: typeFilter } : {}),
                ...(status ? { status } : {}),
                view: viewMode,
                ...(viewMode === 'calendar' && searchParams.get('overdue') === 'true' ? { overdue: 'true' } : {}),
              },
              sort: null,
            }}
            onApply={applyView}
          />
        }
        columns={
          viewMode !== 'list' ? undefined : <ColumnVisibilityMenu
            columns={columnDefs}
            isVisible={columnPrefs.isVisible}
            toggleVisible={columnPrefs.toggleVisible}
            showAll={columnPrefs.showAll}
            reset={columnPrefs.resetColumns}
            density={columnPrefs.density}
            setDensity={columnPrefs.setDensity}
          />
        }
        filters={
          <>
            {!scoped && (
              <ListFilterField label="Project">
                <Select
                  id="runs-project"
                  aria-label="Project"
                  value={pickedProjectId}
                  onChange={(e) => setProjectId(e.target.value)}
                >
                  <option value="">All projects</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </Select>
              </ListFilterField>
            )}
            <ListFilterField label="Type">
              <Select
                id="runs-type"
                aria-label="Type"
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value as RunType | '')}
              >
                <option value="">All types</option>
                {RUN_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </Select>
            </ListFilterField>
          </>
        }
      />

      <div
        id="runs-panel"
        role={viewMode === 'list' ? 'tabpanel' : undefined}
        aria-labelledby={viewMode === 'list' ? filterTabId('runs-panel', status) : undefined}
        className="flex flex-col gap-4"
      >
      {viewMode === 'board' ? (
        <RunsBoard projectId={projectId || undefined} search={debouncedSearch || undefined} runType={typeFilter || undefined} projectNames={new Map(projects.map((p) => [p.id, p.name]))} />
      ) : viewMode === 'calendar' ? (
        <RunsCalendar projectId={projectId || undefined} />
      ) : (
      <>
      <ResponsiveTable
        label="Test runs"
        prefs={columnPrefs}
        rows={pageRows}
        rowKey={(r) => r.run.id}
        columns={columns}
        rowProps={(r) => rowDetailProps(() => setDetailRow(r))}
        loading={isLoading}
        className="bg-[var(--background)]"
        state={
          runsQuery.isError ? (
            <ErrorState error={runsQuery.error} onRetry={() => runsQuery.refetch()} />
          ) : !isLoading && total === 0 ? (
            pickedProjectId || status || typeFilter || debouncedSearch ? (
              <EmptyState
                variant="filtered"
                title="No test runs match these filters"
                description="Try clearing a filter to see more runs."
                action={
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      clearFilters()
                      setStatus('')
                      setSearch('')
                    }}
                  >
                    Clear filters
                  </Button>
                }
              />
            ) : (
              <EmptyState
                title="No test runs yet"
                description={
                  scoped
                    ? 'A test run executes a set of approved test cases and records the results.'
                    : "Runs from every project you can see appear here. Start one from a project's Test Runs tab."
                }
                action={
                  scoped && hasPermission(user, 'testrun.create') ? (
                    <Button size="sm" onClick={() => setCreateOpen(true)}>
                      Create your first test run
                    </Button>
                  ) : undefined
                }
              />
            )
          ) : undefined
        }
      />
      <Pagination
        page={page}
        totalPages={totalPages}
        total={total}
        noun="run"
        pageSize={RUNS_PAGE_SIZE}
        onPageChange={(next) => setPaging({ key: filterKey, page: next })}
      />
      </>
      )}
      </div>
      <RowDetailDrawer row={detailRow} onClose={() => setDetailRow(null)} config={RUN_DETAIL} />
      {scopedProjectId && (
        <NewTestRunDialog projectId={scopedProjectId} open={createOpen} onClose={() => setCreateOpen(false)} />
      )}
    </div>
  )
}
