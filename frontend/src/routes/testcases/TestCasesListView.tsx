import { useEffect, useMemo, useState } from 'react'
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronUp, MoreHorizontal } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { createModule, deleteModule, listModules } from '@/api/modules'
import { getProject, listProjects } from '@/api/projects'
import {
  AUTOMATION_STATUSES,
  EXECUTION_STATUSES,
  deleteTestCase,
  duplicateTestCase,
  getTestCaseColumns,
  listAllTestCases,
  listTestCases,
  testCaseExportPath,
  type TestCase,
  type TestCaseListParams,
  type TestCaseStatus,
} from '@/api/testCases'
import { listUsers } from '@/api/users'
import { listFieldOptions } from '@/api/fieldCustomization'
import { exportUrl } from '@/api/csvImport'
import { MoreActionsMenu } from '@/components/list/MoreActionsMenu'
import { CommitTextFilter } from '@/components/list/CommitTextFilter'
import { ListFilterField, ListToolbar } from '@/components/list/ListToolbar'
import { RowDetailDrawer, type RowDetailConfig } from '@/components/list/RowDetailDrawer'
import { rowDetailProps } from '@/components/list/rowDetail'
import { buildStatusTabs } from '@/components/list/statusTabs'
import { FilterTabs } from '@/components/ui/filter-tabs'
import { filterTabId } from '@/components/ui/filterTabId'
import { LevelBadge } from '@/components/ui/LevelBadge'
import { Pagination } from '@/components/ui/pagination'
import { copySavedFilters } from '../testrepository/copySavedFilters'
import { NEXT_ACTION, runNextAction } from './reviewActions'
import { viewsKey } from '@/components/table/viewsHelpers'
import { ViewsMenu } from '@/components/table/ViewsMenu'
import { useColumnPrefs } from '@/components/table/tablePrefs'
import { hasPermission } from '@/api/auth'
import { MAX_BULK_SELECTION } from '@/lib/bulkActions'
import { TestCaseBulkBar, type BulkSelectedCase } from './TestCaseBulkBar'
import { compactFilters, useApplyDefaultView, type ViewState } from '@/components/table/viewsHelpers'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { QuarantinedBadge } from '@/components/ui/QuarantinedBadge'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { PageHeader } from '@/components/ui/PageHeader'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { Button } from '@/components/ui/button'
import { DropdownMenu } from '@/components/ui/dropdown-menu'
import { ExportMenu } from '@/components/ui/ExportMenu'
import { IconButton } from '@/components/ui/icon-button'
import { useConfirm } from '@/components/ui/useConfirm'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useToast } from '@/lib/toast'
import { useIsMobile } from '@/lib/useMediaQuery'
import { useUrlFilters } from '@/lib/useUrlFilters'
import { useAuth } from '@/lib/auth'
import { SegmentedToggle } from '@/components/ui/segmented'
import { type FilterChip } from '@/components/list/FilterChips'
import { useCanListUsers } from '@/lib/useCanListUsers'
import { exportKeyFor, pickerColumns, useTestCaseColumns } from '@/lib/testCaseColumns'
import { ImportWizard } from '@/components/import/ImportWizard'
import { SharedStepsDialog } from './SharedStepsDialog'
import { TemplatesDialog } from './TemplatesDialog'
import { draftToPrefill, type QuickDraft } from '@/lib/quickCase'
import { QuickCreateTestCaseDialog } from './QuickCreateTestCaseDialog'
import { ExecutionStatusBadge } from './ExecutionStatusBadge'
import { TestCaseColumnMenu } from './TestCaseColumnMenu'
import { buildTestCaseColumn } from './testCaseCells'
import { formatWhen } from '@/lib/formatWhen'
import { STATUS_DISPLAY } from './statusDisplay'
import { levelTone } from '@/lib/statusTones'
import { ViewSwitcher } from '@/components/list/ViewSwitcher'
import { useViewMode, type ViewMode } from '@/lib/viewMode'
import { useListModes } from '@/lib/workspaceConfig'
import { TestCasesBoard } from './TestCasesBoard'
import { testCaseEditPath, testCasePath } from '@/lib/entityRoutes'

const STATUSES: TestCaseStatus[] = ['draft', 'ready_for_review', 'approved', 'deprecated']
const PAGE_SIZE = 25
// ADR-124: a board of test cases by (derived) execution status is offered next to the list.
const TC_BUILT_IN_MODES: readonly ViewMode[] = ['list', 'board']

// ADR-096 / ADR-117: the URL filters a saved view can hold, and the all-cleared state applying one starts from.
const TC_VIEW_KEYS = [
  'search',
  'priority',
  'status',
  'assigneeId',
  'moduleId',
  'quarantined',
  'testType',
  'severity',
  'automationStatus',
  'environment',
  'executionStatus',
  'executedBy',
  'projectId',
] as const
const TC_VIEW_RESET = Object.fromEntries(TC_VIEW_KEYS.map((k) => [k, ''])) as Record<string, string>

/**
 * The one list of test cases (ADR-190). With `projectId` it is that project's Test Cases tab; without
 * one it is the all-projects "Test Cases" page, which can still be narrowed to a project with the Project
 * filter. Everything that belongs to a single project (modules, templates, shared steps, import, export,
 * the board, quick add) is offered whenever the list is in one project, scoped or chosen.
 */
export function TestCasesListView({ projectId: scopedProjectId }: { projectId?: string }) {
  const scoped = Boolean(scopedProjectId)
  const navigate = useNavigate()
  // ADR-106: quick-create dialog; the dashboard's 'New test case' opens it via ?quick=1.
  const [searchParams, setSearchParams] = useSearchParams()
  const [quickOpen, setQuickOpen] = useState(scoped && searchParams.get('quick') === '1')
  const [pickProjectOpen, setPickProjectOpen] = useState(false)
  const [pickedProject, setPickedProject] = useState('')
  const [importOpen, setImportOpen] = useState(false)
  const [templatesOpen, setTemplatesOpen] = useState(false)
  const [sharedStepsOpen, setSharedStepsOpen] = useState(false)
  const [modulesOpen, setModulesOpen] = useState(false)
  const [detailRow, setDetailRow] = useState<TestCase | null>(null)
  const [newModuleName, setNewModuleName] = useState('')
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const { user } = useAuth()
  // Widths and density only; which columns show comes from the column modes below.
  const tablePrefs = useColumnPrefs('test-cases-list', [])
  const canCreate = hasPermission(user, 'testcase.create')
  const canEdit = hasPermission(user, 'testcase.edit')
  const canDelete = hasPermission(user, 'testcase.delete')
  const canExport = hasPermission(user, 'testcase.export') || hasPermission(user, 'testcase.bulk_import_export')
  const canImport = hasPermission(user, 'testcase.bulk_import_export') || canCreate

  const catalogQuery = useQuery({ queryKey: ['test-cases', 'columns'], queryFn: getTestCaseColumns, staleTime: 5 * 60_000 })
  const catalog = catalogQuery.data
  const cols = useTestCaseColumns(catalog)

  // Bug #13: filters persist in the URL (shareable, survives refresh) instead of component state.
  const filterDefaults = useMemo(
    () => ({
      search: '',
      priority: '',
      status: '',
      assigneeId: '',
      moduleId: '',
      quarantined: '',
      testType: '',
      severity: '',
      automationStatus: '',
      environment: '',
      executionStatus: '',
      executedBy: '',
      projectId: '',
      view: '',
      sort: 'created_at',
      page: '1',
    }),
    [],
  )
  const urlFilters = useUrlFilters(filterDefaults)
  // The all-projects list keeps its own saved views (and the legacy ones copied into them, below).
  const viewsListKey = scoped ? 'test_cases' : 'test_repository'
  const applyView = (view: ViewState) => {
    const f = { ...view.filters }
    // Views saved by the old all-projects page: "mine" and "show deprecated" were stored as words.
    if (f.assignee === 'me' && user) f.assigneeId = user.user_id
    delete f.assignee
    if (f.showDeprecated !== undefined) {
      setShowDeprecated(f.showDeprecated === 'true')
      delete f.showDeprecated
    }
    if (scoped) delete f.projectId
    urlFilters.setFilters({ ...TC_VIEW_RESET, ...f, sort: view.sort ?? 'created_at', page: '1' })
    // A saved view carries its column layout; older views (no columns) leave the layout as it is.
    if (view.columns && view.columns.length > 0) cols.applyKeys(view.columns)
  }
  useApplyDefaultView(viewsListKey, urlFilters.active.length > 0 || searchParams.has('assignee') || searchParams.has('action'), applyView)
  const v = urlFilters.values
  // One project, or all of them.
  const projectId = scopedProjectId ?? (v.projectId || undefined)
  // ADR-125: the tenant may switch the board off; the list is always there.
  const ALL_MODES = useListModes('test_cases', TC_BUILT_IN_MODES)
  // The board needs one project's cases.
  const TC_MODES = projectId ? ALL_MODES : ALL_MODES.filter((m) => m !== 'board')
  const { mode: viewMode, setMode: setViewMode } = useViewMode('test_cases', TC_MODES, {
    raw: v.view,
    set: (value) => urlFilters.setFilters({ view: value }),
  })
  const search = v.search
  const priority = v.priority
  const status = v.status as TestCaseStatus | ''
  const assigneeId = v.assigneeId
  const moduleId = v.moduleId
  const quarantined = v.quarantined as '' | 'only' | 'exclude'
  const sort = v.sort
  const page = Number(v.page) || 1
  // Bug #8: deprecated cases cluttered the list by default -- hidden unless toggled on or filtered to Deprecated.
  const [showDeprecated, setShowDeprecated] = useState(false)
  const isMobile = useIsMobile()

  // The filters every query below shares (the tabs and the count queries vary `status`).
  const baseParams: TestCaseListParams = {
    search,
    priority,
    assignee_id: assigneeId,
    module_id: moduleId || undefined,
    quarantined: quarantined || undefined,
    test_type: v.testType,
    severity: v.severity,
    automation_status: v.automationStatus,
    environment: v.environment,
    execution_status: v.executionStatus,
    executed_by: v.executedBy,
  }

  const priorityOptionsQuery = useQuery({ queryKey: ['field-options', 'test_case_priority'], queryFn: () => listFieldOptions('test_case_priority') })
  const typeOptionsQuery = useQuery({ queryKey: ['field-options', 'test_type'], queryFn: () => listFieldOptions('test_type') })
  const severityOptionsQuery = useQuery({ queryKey: ['field-options', 'test_case_severity'], queryFn: () => listFieldOptions('test_case_severity') })
  const priorityFilterOptions: { code: string; label: string }[] = (priorityOptionsQuery.data ?? []).map((o) => ({
    code: o.code,
    label: o.label,
  }))

  const projectQuery = useQuery({ queryKey: ['projects', scopedProjectId], queryFn: () => getProject(scopedProjectId!), enabled: scoped })
  const projectsQuery = useQuery({ queryKey: ['projects', 'all'], queryFn: () => listProjects({ page_size: 100 }), enabled: !scoped })
  const projects = projectsQuery.data?.items ?? []
  const projectsById = new Map(projects.map((p) => [p.id, p]))
  const projectName = (id: string) => (scoped ? projectQuery.data?.name : projectsById.get(id)?.name) ?? '—'
  const canListUsers = useCanListUsers()
  const usersQuery = useQuery({ queryKey: ['users'], queryFn: listUsers, enabled: canListUsers })
  const modulesQuery = useQuery({ queryKey: ['test-modules', projectId], queryFn: () => listModules(projectId!), enabled: !!projectId })
  // One project uses its own listing, otherwise the tenant-wide one (ADR-077); both take the same filters.
  const fetchCases = (params: TestCaseListParams) => (projectId ? listTestCases(projectId, params) : listAllTestCases(params))
  const testCasesQuery = useQuery({
    queryKey: ['test-cases', projectId ?? 'all', { ...baseParams, status, sort, page }],
    queryFn: () => fetchCases({ ...baseParams, status, sort, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  })

  const createModuleMutation = useMutation({
    mutationFn: () => createModule(projectId!, { name: newModuleName }),
    onSuccess: () => {
      setNewModuleName('')
      queryClient.invalidateQueries({ queryKey: ['test-modules', projectId] })
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not create module'),
  })

  const deleteModuleMutation = useMutation({
    mutationFn: (id: string) => deleteModule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-modules', projectId] })
      queryClient.invalidateQueries({ queryKey: ['test-cases'] })
      showToast('success', 'Module deleted')
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not delete that module'),
  })

  const duplicateMutation = useMutation({
    mutationFn: (id: string) => duplicateTestCase(id),
    onSuccess: (copy) => {
      queryClient.invalidateQueries({ queryKey: ['test-cases'] })
      showToast('success', `Duplicated as ${copy.display_id ?? 'a new draft'}`)
      navigate(testCasePath(copy.project_id, copy.id))
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not duplicate the test case'),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteTestCase(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-cases'] })
      showToast('success', 'Test case deleted')
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not delete the test case'),
  })

  const advanceMutation = useMutation({
    mutationFn: (tc: TestCase) => runNextAction(tc),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-cases'] })
      showToast('success', 'Test case updated')
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not update that test case'),
  })
  // Deprecating is one-way, so it is confirmed; Submit and Approve are not.
  function advance(tc: TestCase) {
    if (tc.status !== 'approved') {
      advanceMutation.mutate(tc)
      return
    }
    ask({
      title: 'Deprecate this test case?',
      description: `“${tc.title}” is retired: it can no longer be added to new runs and cannot be returned to Approved.`,
      confirmLabel: 'Deprecate',
      run: () => advanceMutation.mutateAsync(tc),
    })
  }

  // The create form is a full page per project: go straight there with a project chosen (or only one to choose
  // from), otherwise ask which project first.
  function createTarget() {
    return projectId || (projects.length === 1 ? projects[0].id : '')
  }
  function startCreate() {
    const target = createTarget()
    if (target) navigate(`/projects/${target}/test-cases/new`)
    else {
      setPickedProject('')
      setPickProjectOpen(true)
    }
  }
  // The top bar's "+ New" and the palette link here with ?action=create; `?assignee=me` is the old "mine" link.
  // Each is answered with ONE navigation, so the clean-up of the address cannot override where it leads.
  useEffect(() => {
    if (scoped) return
    if (searchParams.get('action') === 'create' && !projectsQuery.isLoading) {
      const target = createTarget()
      if (target) {
        navigate(`/projects/${target}/test-cases/new`, { replace: true })
      } else {
        setPickedProject('')
        setPickProjectOpen(true)
        setSearchParams((prev) => { const n = new URLSearchParams(prev); n.delete('action'); return n }, { replace: true })
      }
    } else if (searchParams.get('assignee') === 'me' && user) {
      setSearchParams(
        (prev) => {
          const n = new URLSearchParams(prev)
          n.delete('assignee')
          n.set('assigneeId', user.user_id)
          n.delete('page')
          return n
        },
        { replace: true },
      )
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams, projectsQuery.isLoading, user])
  // Saved filters from before saved views existed are copied into this list's views once.
  useEffect(() => {
    if (scoped || !user) return
    void copySavedFilters(user.user_id).then((created) => {
      if (created > 0) void queryClient.invalidateQueries({ queryKey: viewsKey('test_repository') })
    })
  }, [scoped, user, queryClient])

  const usersById = new Map((usersQuery.data ?? []).map((u) => [u.id, u.name]))
  const modules = modulesQuery.data ?? []

  const total = testCasesQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  type FilterKey = keyof typeof filterDefaults
  function setFilter(key: FilterKey, value: string) {
    urlFilters.setFilters({ [key]: value, page: '1' })
  }

  function toggleSort(key: string) {
    const currentKey = sort.replace(/^-/, '')
    const next = currentKey !== key ? key : sort.startsWith('-') ? key : `-${key}`
    urlFilters.setFilters({ sort: next, page: '1' })
  }

  function setPage(next: number) {
    urlFilters.setFilter('page', String(Math.max(1, next)))
  }

  const filterChips: FilterChip[] = [
    ...(!scoped && projectId ? [{ key: 'projectId', label: 'Project', value: projectName(projectId) }] : []),
    ...(priority ? [{ key: 'priority', label: 'Priority', value: priority }] : []),
    ...(v.testType ? [{ key: 'testType', label: 'Test type', value: v.testType }] : []),
    ...(v.severity ? [{ key: 'severity', label: 'Severity', value: v.severity }] : []),
    ...(v.automationStatus ? [{ key: 'automationStatus', label: 'Automation', value: v.automationStatus }] : []),
    ...(v.environment ? [{ key: 'environment', label: 'Environment', value: v.environment }] : []),
    ...(v.executionStatus ? [{ key: 'executionStatus', label: 'Execution status', value: v.executionStatus }] : []),
    ...(v.executedBy
      ? [{ key: 'executedBy', label: 'Executed by', value: usersQuery.data?.find((u) => u.id === v.executedBy)?.name ?? v.executedBy }]
      : []),
    ...(assigneeId
      ? [
          {
            key: 'assigneeId',
            label: 'Assignee',
            value: assigneeId === user?.user_id ? 'Me' : (usersQuery.data?.find((u) => u.id === assigneeId)?.name ?? assigneeId),
          },
        ]
      : []),
    ...(moduleId ? [{ key: 'moduleId', label: 'Module', value: modules.find((m) => m.id === moduleId)?.name ?? moduleId }] : []),
    ...(quarantined ? [{ key: 'quarantined', label: 'Quarantine', value: quarantined === 'only' ? 'Only quarantined' : 'Hide quarantined' }] : []),
    ...(showDeprecated ? [{ key: 'deprecated', label: 'Deprecated', value: 'Shown' }] : []),
  ]
  function removeChip(key: string) {
    if (key === 'deprecated') setShowDeprecated(false)
    else if (key === 'projectId') urlFilters.setFilters({ projectId: '', moduleId: '', page: '1' })
    else setFilter(key as FilterKey, '')
  }
  // Clears the filters in the panel; the search box and the review-status tab have their own controls.
  function clearPanelFilters() {
    urlFilters.setFilters({
      priority: '',
      assigneeId: '',
      moduleId: '',
      quarantined: '',
      testType: '',
      severity: '',
      automationStatus: '',
      environment: '',
      executionStatus: '',
      executedBy: '',
      ...(scoped ? {} : { projectId: '' }),
      page: '1',
    })
    setShowDeprecated(false)
  }

  // Review-status tab counts: one one-row request per tab (only `total` is read) under the other filters.
  const countKeys: (TestCaseStatus | '')[] = ['', ...STATUSES]
  const countQueries = useQueries({
    queries: countKeys.map((key) => ({
      queryKey: ['test-cases', projectId ?? 'all', 'status-count', { key, ...baseParams }],
      queryFn: () => fetchCases({ ...baseParams, status: key, page_size: 1 }).then((r) => r.total),
      placeholderData: keepPreviousData,
    })),
  })
  const countsReady = countQueries.every((q) => q.data !== undefined)
  const countByStatus = Object.fromEntries(STATUSES.map((s, i) => [s, countQueries[i + 1].data ?? 0]))
  const statusTabs = buildStatusTabs({
    order: STATUSES,
    counts: countByStatus,
    // Deprecated cases are hidden unless asked for, so "All" matches what the list can show.
    total: (countQueries[0].data ?? 0) - (showDeprecated ? 0 : (countByStatus.deprecated ?? 0)),
    ready: countsReady,
    labels: Object.fromEntries(STATUSES.map((s) => [s, STATUS_DISPLAY[s].label])),
  })

  const detailConfig: RowDetailConfig<TestCase> = {
    entity: 'test case',
    title: (tc) => tc.title,
    badges: (tc) => (
      <>
        <ExecutionStatusBadge status={tc.execution_status} />
        <StatusBadge tone={STATUS_DISPLAY[tc.status].tone}>Review: {tc.review_status_label ?? tc.status_label}</StatusBadge>
        <LevelBadge tone={levelTone(tc.priority)}>{tc.priority} priority</LevelBadge>
        {tc.quarantined && <QuarantinedBadge title={tc.quarantine_reason} />}
      </>
    ),
    fields: (tc) => [
      { label: 'Test Case ID', value: <span className="font-mono text-xs">{tc.display_id ?? tc.id.slice(0, 8)}</span> },
      { label: 'Project', value: projectName(tc.project_id) },
      { label: 'Module', value: tc.module_path ?? 'Ungrouped' },
      { label: 'Test type', value: tc.test_type ?? '—' },
      { label: 'Severity', value: tc.severity ?? '—' },
      { label: 'Automation', value: tc.automation_status ?? '—' },
      { label: 'Environment', value: tc.environment ?? '—' },
      { label: 'Requirement', value: tc.requirement_ref ?? '—' },
      { label: 'Assignee', value: tc.assignee_id ? (usersById.get(tc.assignee_id) ?? 'Unknown') : 'Unassigned' },
      { label: 'Executed by', value: tc.last_executed_by ?? '—' },
      { label: 'Last execution', value: formatWhen(tc.last_executed_at) },
      { label: 'Version', value: `v${tc.version_number}` },
      { label: 'Steps', value: tc.steps.length },
      { label: 'Created', value: new Date(tc.created_at).toLocaleDateString() },
    ],
    description: (tc) => tc.description,
    href: (tc) => testCasePath(tc.project_id, tc.id),
  }

  const allItems = testCasesQuery.data?.items ?? []
  const visibleItems = allItems.filter((tc) => showDeprecated || status === 'deprecated' || tc.status !== 'deprecated')
  const hiddenCount = allItems.length - visibleItems.length

  // ADR-105 bulk selection: kept across pages while the filters are unchanged, cleared when they change (the key below).
  const selectionKey = JSON.stringify([projectId, baseParams, status, showDeprecated])
  const [selection, setSelection] = useState<{ key: string; items: Map<string, BulkSelectedCase> }>({
    key: selectionKey,
    items: new Map(),
  })
  const selectedCases = selection.key === selectionKey ? selection.items : new Map<string, BulkSelectedCase>()
  function updateSelection(change: (next: Map<string, BulkSelectedCase>) => void) {
    const next = new Map(selectedCases)
    change(next)
    setSelection({ key: selectionKey, items: next })
  }
  function addCapped(next: Map<string, BulkSelectedCase>, tc: TestCase) {
    if (next.size >= MAX_BULK_SELECTION) return false
    next.set(tc.id, { title: tc.title, quarantined: tc.quarantined, status: tc.status, rowVersion: tc.row_version })
    return true
  }
  const bulkSelection = {
    selected: new Set(selectedCases.keys()),
    label: (tc: TestCase) => `Select ${tc.title}`,
    onToggle: (id: string) => {
      const tc = visibleItems.find((t) => t.id === id)
      if (!tc) return
      updateSelection((next) => {
        if (next.has(id)) next.delete(id)
        else if (!addCapped(next, tc)) showToast('error', `You can select at most ${MAX_BULK_SELECTION} test cases`)
      })
    },
    onToggleAll: () => {
      const allOnPage = visibleItems.length > 0 && visibleItems.every((tc) => selectedCases.has(tc.id))
      updateSelection((next) => {
        if (allOnPage) visibleItems.forEach((tc) => next.delete(tc.id))
        else if (!visibleItems.every((tc) => next.has(tc.id) || addCapped(next, tc)))
          showToast('error', `You can select at most ${MAX_BULK_SELECTION} test cases`)
      })
    },
  }
  const canBulkEdit = canEdit
  const canBulkQuarantine = hasPermission(user, 'testcase.approve')
  const bulkEnabled = canBulkEdit || canBulkQuarantine || (!scoped && canDelete)

  const sortableKeys = new Set(catalog?.sortable ?? ['created_at', 'title', 'priority', 'status', 'display_id'])
  const sortHeader = (key: string, label: string) => {
    const isActive = sort.replace(/^-/, '') === key
    return (
      <button
        type="button"
        className="flex items-center gap-1 hover:text-[var(--foreground)]"
        aria-label={`Sort by ${label}${isActive ? (sort.startsWith('-') ? ', descending' : ', ascending') : ''}`}
        onClick={() => toggleSort(key)}
      >
        {label}
        {isActive && (sort.startsWith('-') ? <ChevronDown className="size-3.5" /> : <ChevronUp className="size-3.5" />)}
      </button>
    )
  }

  const labelByKey = new Map(pickerColumns(catalog).map((c) => [c.key, c.label]))
  const fieldColumns: ResponsiveColumn<TestCase>[] = cols.keys.map((key) =>
    buildTestCaseColumn(key, labelByKey.get(key) ?? key, {
      usersById,
      header: sortHeader,
      sortable: (k) => sortableKeys.has(k),
    }),
  )
  // Across projects each row says which project it is in; inside one project that would only repeat it.
  const projectColumn: ResponsiveColumn<TestCase> = {
    key: 'project',
    header: 'Project',
    card: 'meta',
    tdClassName: 'text-[var(--muted-foreground)]',
    cell: (tc) => projectName(tc.project_id),
  }
  const titleAt = fieldColumns.findIndex((c) => c.key === 'title')
  const columns: ResponsiveColumn<TestCase>[] =
    projectId ? fieldColumns : [...fieldColumns.slice(0, titleAt + 1), projectColumn, ...fieldColumns.slice(titleAt + 1)]
  const tableColumnPrefs = {
    isVisible: () => true,
    width: tablePrefs.width,
    setWidth: tablePrefs.setWidth,
    density: tablePrefs.density,
  }

  const rowActions = (tc: TestCase) => (
    <div className="flex justify-end">
      <DropdownMenu
        label={`Actions for ${tc.display_id ?? tc.title}`}
        items={[
          { label: 'Open', onSelect: () => navigate(testCasePath(tc.project_id, tc.id)) },
          ...(canEdit ? [{ label: 'Edit', onSelect: () => navigate(testCaseEditPath(tc.project_id, tc.id)) }] : []),
          ...(NEXT_ACTION[tc.status] ? [{ label: NEXT_ACTION[tc.status]!.label, onSelect: () => advance(tc) }] : []),
          ...(canCreate ? [{ label: 'Duplicate', onSelect: () => duplicateMutation.mutate(tc.id) }] : []),
          ...(canDelete
            ? [
                { type: 'separator' as const },
                {
                  label: 'Delete',
                  destructive: true,
                  onSelect: () =>
                    ask({
                      title: `Delete ${tc.display_id ?? 'this test case'}?`,
                      description: `"${tc.title}" is removed from lists, search and reports. Its runs, defects and history are kept.`,
                      confirmLabel: 'Delete test case',
                      run: () => deleteMutation.mutateAsync(tc.id),
                    }),
                },
              ]
            : []),
        ]}
        trigger={(props) => (
          <IconButton {...props} tooltipAlign="end" aria-label={`Actions for ${tc.display_id ?? tc.title}`}>
            <MoreHorizontal aria-hidden="true" />
          </IconButton>
        )}
      />
    </div>
  )

  // The export is the current filtered set; "Selected columns" maps to `columns=`.
  const exportParams: TestCaseListParams = { ...baseParams, status, sort }
  const selectedExportColumns = cols.keys.map(exportKeyFor)
  const exportItems = projectId
    ? [
        { label: 'Excel: all fields', path: testCaseExportPath(projectId, 'xlsx', exportParams), fallbackName: 'test_cases_export.xlsx' },
        {
          label: 'Excel: selected columns',
          path: testCaseExportPath(projectId, 'xlsx', exportParams, selectedExportColumns),
          fallbackName: 'test_cases_export.xlsx',
        },
        { label: 'CSV: all fields', path: testCaseExportPath(projectId, 'csv', exportParams), fallbackName: 'test_cases_export.csv' },
        {
          label: 'CSV: selected columns',
          path: testCaseExportPath(projectId, 'csv', exportParams, selectedExportColumns),
          fallbackName: 'test_cases_export.csv',
        },
      ]
    : []

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        back={
          scoped ? (
            <Link
              to={`/projects/${projectId}`}
              className="inline-flex text-xs text-[var(--muted-foreground)] hover:underline max-md:min-h-11 max-md:items-center max-md:text-sm"
            >
              ← {projectQuery.data?.name ?? 'Project'}
            </Link>
          ) : undefined
        }
        title="Test Cases"
        compactOnPhone
        actionsClassName="max-md:flex-nowrap max-md:[&>button:last-child]:flex-1"
        description={scoped ? 'Write, review and approve the test cases for this project.' : 'Test cases across every project you can see.'}
        actions={
          <>
            {canExport && exportItems.length > 0 && <ExportMenu items={exportItems} menuLabel="Export test cases" className="max-md:flex-1" />}
            {projectId && (
              <MoreActionsMenu
                items={[
                  ...(canCreate ? [{ label: 'Quick add', onSelect: () => setQuickOpen(true) }, { type: 'separator' as const }] : []),
                  ...(canImport ? [{ label: 'Import test cases', onSelect: () => setImportOpen(true) }] : []),
                  {
                    label: 'Export CSV (legacy columns)',
                    onSelect: () => {
                      window.open(exportUrl(projectId), '_blank', 'noopener,noreferrer')
                    },
                  },
                  { type: 'separator' },
                  { label: 'Manage Modules', onSelect: () => setModulesOpen(true) },
                  { label: 'Templates', onSelect: () => setTemplatesOpen(true) },
                  { label: 'Shared Steps', onSelect: () => setSharedStepsOpen(true) },
                ]}
              />
            )}
            <Button
              disabled={!canCreate}
              title={canCreate ? undefined : 'You need the Create test case permission'}
              onClick={startCreate}
            >
              New Test Case
            </Button>
          </>
        }
      />

      <FilterTabs
        label="Review status"
        items={statusTabs}
        value={status}
        onChange={(key) => setFilter('status', key)}
        panelId="tc-panel"
      />

      <ListToolbar
        search={{
          id: 'tc-search',
          value: search,
          onChange: (value) => setFilter('search', value),
          placeholder: 'Search by ID, title, requirement or module…',
        }}
        activeCount={filterChips.length}
        onClearFilters={clearPanelFilters}
        chips={filterChips}
        onRemoveChip={removeChip}
        saved={
          <ViewsMenu
            listKey={viewsListKey}
            current={{
              filters: { ...compactFilters(urlFilters.values, TC_VIEW_KEYS), view: viewMode },
              sort: urlFilters.values.sort === 'created_at' ? null : urlFilters.values.sort,
              columns: cols.keys,
            }}
            onApply={applyView}
          />
        }
        view={TC_MODES.length > 1 ? <ViewSwitcher modes={TC_MODES} value={viewMode} onChange={setViewMode} /> : undefined}
        columns={
          viewMode === 'board' && projectId ? undefined : <TestCaseColumnMenu
            catalog={catalog}
            keys={cols.keys}
            mode={cols.mode}
            onMode={cols.setMode}
            onToggle={cols.toggle}
            density={tablePrefs.density}
            setDensity={tablePrefs.setDensity}
          />
        }
        quick={
          user && (
            // BRD FR-TC-01: one click between everything and my own work. It drives the same `assigneeId` URL filter.
            <SegmentedToggle
              label="Whose test cases to show"
              value={assigneeId === user.user_id ? 'mine' : 'all'}
              onChange={(value) => setFilter('assigneeId', value === 'mine' ? user.user_id : '')}
              options={[
                { value: 'all', label: 'All cases' },
                { value: 'mine', label: 'Assigned to me' },
              ]}
            />
          )
        }
        filters={
          <>
            {!scoped && (
              <ListFilterField label="Project">
                <Select
                  id="tc-filter-project"
                  aria-label="Project"
                  value={v.projectId}
                  onChange={(e) => urlFilters.setFilters({ projectId: e.target.value, moduleId: '', page: '1' })}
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
            <ListFilterField label="Test type">
              <Select id="tc-filter-type" aria-label="Test type" value={v.testType} onChange={(e) => setFilter('testType', e.target.value)}>
                <option value="">All test types</option>
                {(typeOptionsQuery.data ?? []).map((o) => (
                  <option key={o.code} value={o.code}>
                    {o.label}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Priority">
              <Select id="tc-filter-priority" aria-label="Priority" value={priority} onChange={(e) => setFilter('priority', e.target.value)}>
                <option value="">All priorities</option>
                {priorityFilterOptions.map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.label}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Severity">
              <Select id="tc-filter-severity" aria-label="Severity" value={v.severity} onChange={(e) => setFilter('severity', e.target.value)}>
                <option value="">All severities</option>
                {(severityOptionsQuery.data ?? []).map((o) => (
                  <option key={o.code} value={o.code}>
                    {o.label}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Automation status">
              <Select
                id="tc-filter-automation"
                aria-label="Automation status"
                value={v.automationStatus}
                onChange={(e) => setFilter('automationStatus', e.target.value)}
              >
                <option value="">Any automation status</option>
                {AUTOMATION_STATUSES.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Environment">
              <CommitTextFilter
                key={v.environment}
                id="tc-filter-environment"
                label="Environment"
                placeholder="e.g. QA"
                value={v.environment}
                onCommit={(value) => setFilter('environment', value)}
              />
            </ListFilterField>
            <ListFilterField label="Execution status">
              <Select
                id="tc-filter-execution"
                aria-label="Execution status"
                value={v.executionStatus}
                onChange={(e) => setFilter('executionStatus', e.target.value)}
              >
                <option value="">Any execution status</option>
                <option value="Executed">Executed (any result)</option>
                {EXECUTION_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            {canListUsers && (
              <ListFilterField label="Executed by">
                <Select
                  id="tc-filter-executed-by"
                  aria-label="Executed by"
                  value={v.executedBy}
                  onChange={(e) => setFilter('executedBy', e.target.value)}
                >
                  <option value="">Anyone</option>
                  {(usersQuery.data ?? []).map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name}
                    </option>
                  ))}
                </Select>
              </ListFilterField>
            )}
            {projectId && (
              <ListFilterField label="Module">
                <Select id="tc-filter-module" aria-label="Module" value={moduleId} onChange={(e) => setFilter('moduleId', e.target.value)}>
                  <option value="">All modules</option>
                  {modules.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.parent_id ? `↳ ${m.name}` : m.name}
                    </option>
                  ))}
                </Select>
              </ListFilterField>
            )}
            <ListFilterField label="Review status">
              <Select id="tc-filter-review" aria-label="Review status" value={status} onChange={(e) => setFilter('status', e.target.value)}>
                <option value="">Any review status</option>
                {STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {STATUS_DISPLAY[s].label}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            {canListUsers && (
              <ListFilterField label="Assignee">
                <Select id="tc-filter-assignee" aria-label="Assignee" value={assigneeId} onChange={(e) => setFilter('assigneeId', e.target.value)}>
                  <option value="">All assignees</option>
                  {(usersQuery.data ?? []).map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name}
                    </option>
                  ))}
                </Select>
              </ListFilterField>
            )}
            <ListFilterField label="Quarantine">
              <Select id="tc-filter-quarantined" aria-label="Quarantine" value={quarantined} onChange={(e) => setFilter('quarantined', e.target.value)}>
                <option value="">Any</option>
                <option value="only">Only quarantined</option>
                <option value="exclude">Exclude quarantined</option>
              </Select>
            </ListFilterField>
            {isMobile && (
              <ListFilterField label="Sort by">
                <Select
                  id="tc-sort"
                  aria-label="Sort by"
                  value={sort}
                  onChange={(e) => urlFilters.setFilters({ sort: e.target.value, page: '1' })}
                >
                  <option value="created_at">Newest</option>
                  <option value="title">Title (A-Z)</option>
                  <option value="-title">Title (Z-A)</option>
                  <option value="display_id">Test Case ID (low to high)</option>
                  <option value="-display_id">Test Case ID (high to low)</option>
                  <option value="priority">Priority (A-Z)</option>
                  <option value="-priority">Priority (Z-A)</option>
                  <option value="-last_executed_at">Last executed (newest)</option>
                </Select>
              </ListFilterField>
            )}
            <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-0">
              <input type="checkbox" checked={showDeprecated} onChange={(e) => setShowDeprecated(e.target.checked)} />
              Show deprecated
            </label>
          </>
        }
      />

      <div id="tc-panel" role="tabpanel" aria-labelledby={filterTabId('tc-panel', status)} className="flex flex-col gap-4">
        {viewMode === 'board' && projectId ? (
          <TestCasesBoard projectId={projectId} params={{ ...baseParams, status }} usersById={usersById} />
        ) : (
        <>
        <ResponsiveTable
          label="Test cases"
          rows={visibleItems}
          rowKey={(tc) => tc.id}
          columns={columns}
          prefs={tableColumnPrefs}
          rowProps={(tc) => rowDetailProps(() => setDetailRow(tc))}
          rowActions={rowActions}
          selection={bulkEnabled ? bulkSelection : undefined}
          loading={testCasesQuery.isLoading}
          stateCellClassName="px-4"
          state={
            testCasesQuery.isError ? (
              <ErrorState error={testCasesQuery.error} onRetry={() => testCasesQuery.refetch()} />
            ) : testCasesQuery.data && visibleItems.length === 0 ? (
              hiddenCount > 0 || filterChips.length > 0 || search || status ? (
                <EmptyState
                  variant="filtered"
                  title="No test cases match these filters"
                  description={
                    hiddenCount > 0
                      ? `${hiddenCount} deprecated case${hiddenCount === 1 ? ' is' : 's are'} hidden. Tick "Show deprecated" to see ${hiddenCount === 1 ? 'it' : 'them'}.`
                      : 'Try clearing a filter to see more results.'
                  }
                  action={
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        urlFilters.clearAll()
                        setShowDeprecated(false)
                      }}
                    >
                      Clear filters
                    </Button>
                  }
                />
              ) : (
                <EmptyState
                  title="No test cases yet"
                  description="Test cases describe what to verify, step by step. Write one, then bundle approved cases into a run."
                  action={
                    canCreate ? (
                      <Button size="sm" onClick={startCreate}>
                        Create your first test case
                      </Button>
                    ) : undefined
                  }
                />
              )
            ) : undefined
          }
        />

        <Pagination page={page} totalPages={totalPages} total={total} noun="test case" pageSize={PAGE_SIZE} onPageChange={setPage} />
        </>
        )}
      </div>

      {selectedCases.size > 0 && bulkEnabled && (
        <TestCaseBulkBar
          selected={selectedCases}
          priorities={priorityFilterOptions}
          users={canListUsers ? (usersQuery.data ?? []) : null}
          modules={modules}
          canEdit={canBulkEdit}
          canQuarantine={canBulkQuarantine}
          canMoveModule={Boolean(projectId)}
          allowDelete={!scoped && canDelete}
          onClear={() => updateSelection((next) => next.clear())}
          onFinished={(failedIds) => {
            queryClient.invalidateQueries({ queryKey: ['test-cases'] })
            updateSelection((next) => {
              for (const id of [...next.keys()]) if (!failedIds.includes(id)) next.delete(id)
            })
          }}
        />
      )}

      {projectId && (
        <>
      <QuickCreateTestCaseDialog
        open={quickOpen}
        onClose={() => {
          setQuickOpen(false)
          if (searchParams.has('quick')) {
            searchParams.delete('quick')
            setSearchParams(searchParams, { replace: true })
          }
        }}
        projectId={projectId}
        modules={modules}
        onMoreOptions={(draft: QuickDraft) => {
          setQuickOpen(false)
          navigate(`/projects/${projectId}/test-cases/new`, { state: { prefill: draftToPrefill(draft) } })
        }}
      />

        </>
      )}

      <RowDetailDrawer row={detailRow} onClose={() => setDetailRow(null)} config={detailConfig} />
      {projectId && (
        <>
      <ImportWizard
        open={importOpen}
        onClose={() => setImportOpen(false)}
        kind="test_case"
        noun="test case"
        projectId={projectId}
        viewHref={(id) => `/projects/${id}/test-cases`}
        allowMapped
      />
      <TemplatesDialog open={templatesOpen} onClose={() => setTemplatesOpen(false)} projectId={projectId} />
      <SharedStepsDialog open={sharedStepsOpen} onClose={() => setSharedStepsOpen(false)} projectId={projectId} />

      <Dialog open={modulesOpen} onClose={() => setModulesOpen(false)} title="Manage Modules">
        <div className="flex flex-col gap-3 text-sm">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="new-module-name">New module name</Label>
            <div className="flex gap-2">
              <Input id="new-module-name" value={newModuleName} onChange={(e) => setNewModuleName(e.target.value)} />
              <Button
                size="sm"
                disabled={createModuleMutation.isPending || newModuleName.trim().length === 0}
                onClick={() => createModuleMutation.mutate()}
              >
                Add
              </Button>
            </div>
          </div>
          <ul className="flex flex-col gap-1">
            {modules.length === 0 && <li className="text-xs text-[var(--muted-foreground)]">No modules yet.</li>}
            {modules.map((m) => (
              <li key={m.id} className="flex items-center justify-between rounded-md border border-[var(--border)] px-3 py-2">
                <span>
                  {m.name}{' '}
                  <span className="text-xs text-[var(--muted-foreground)]">
                    ({m.test_case_count} test case{m.test_case_count === 1 ? '' : 's'})
                  </span>
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={deleteModuleMutation.isPending}
                  onClick={() =>
                    ask({
                      title: `Delete module “${m.name}”?`,
                      description: `The module is deleted. Its ${m.test_case_count} test case${m.test_case_count === 1 ? '' : 's'} are not deleted, but they lose this module grouping.`,
                      confirmLabel: 'Delete module',
                      run: () => deleteModuleMutation.mutateAsync(m.id),
                    })
                  }
                >
                  Delete
                </Button>
              </li>
            ))}
          </ul>
        </div>
      </Dialog>
      {confirmDialog}
        </>
      )}

      <Dialog open={pickProjectOpen} onClose={() => setPickProjectOpen(false)} title="New Test Case">
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (pickedProject) navigate(`/projects/${pickedProject}/test-cases/new`)
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="create-project" required>
              Project
            </Label>
            <Select id="create-project" required value={pickedProject} onChange={(e) => setPickedProject(e.target.value)}>
              <option value="" disabled>
                Select a project…
              </option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          </div>
          <p className="text-sm text-[var(--muted-foreground)]">The test case form opens for that project.</p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setPickProjectOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={!pickedProject}>
              Continue
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  )
}
