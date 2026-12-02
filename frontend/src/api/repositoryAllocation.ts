import { apiFetch } from '@/api/client'
import type { RepoPriority } from '@/api/repository'

// ADR-167 (suites) and ADR-168 (allocation, workload).

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
})

function qs(params: object): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '' && value !== false) query.set(key, String(value))
  }
  const text = query.toString()
  return text ? `?${text}` : ''
}

// --- suites ---

export interface SuiteCase {
  position: number
  test_case_id: string
  display_id: string | null
  title: string | null
  priority: string | null
  status: string | null
  problem: string | null
  allocatable: boolean
}

export interface SuiteSummary {
  id: string
  name: string
  description: string | null
  collection: string | null
  current_version: number
  case_count: number
  allocatable_count: number
  archived_at: string | null
  created_at: string
  updated_at: string
}

export interface SuiteDetail extends SuiteSummary {
  version_number: number
  cases: SuiteCase[]
  is_current: boolean
}

export interface SuiteVersion {
  version_number: number
  case_count: number
  note: string | null
  created_by_name: string | null
  created_at: string
}

export interface SuiteCompare {
  from_version: number
  to_version: number
  added: SuiteCase[]
  removed: SuiteCase[]
  reordered: boolean
  unchanged: number
}

export interface SuiteList {
  items: SuiteSummary[]
  total: number
  page: number
  page_size: number
}

export const listSuites = (params: { search?: string; collection?: string; archived?: boolean; page?: number } = {}) =>
  apiFetch<SuiteList>(`/repository/suites${qs({ page_size: 50, ...params })}`)
export const listCollections = () =>
  apiFetch<{ name: string | null; suite_count: number }[]>('/repository/suites/collections')
export const getSuite = (id: string, version?: number) =>
  apiFetch<SuiteDetail>(`/repository/suites/${id}${qs({ version })}`)
export const createSuite = (req: {
  name: string
  description?: string | null
  collection?: string | null
  test_case_ids: string[]
  note?: string | null
}) => apiFetch<SuiteDetail>('/repository/suites', json('POST', req))
export const updateSuite = (
  id: string,
  req: { name?: string; description?: string | null; collection?: string | null },
) => apiFetch<SuiteDetail>(`/repository/suites/${id}`, json('PATCH', req))
export const setSuiteCases = (
  id: string,
  req: { test_case_ids: string[]; note?: string | null; expected_version?: number },
) => apiFetch<SuiteDetail>(`/repository/suites/${id}/cases`, json('PUT', req))
export const listSuiteVersions = (id: string) =>
  apiFetch<SuiteVersion[]>(`/repository/suites/${id}/versions`)
export const compareSuiteVersions = (id: string, from: number, to: number) =>
  apiFetch<SuiteCompare>(`/repository/suites/${id}/versions/compare?from_version=${from}&to_version=${to}`)
export const restoreSuiteVersion = (id: string, version: number) =>
  apiFetch<SuiteDetail>(`/repository/suites/${id}/versions/${version}/restore`, json('POST'))
export const archiveSuite = (id: string) =>
  apiFetch<SuiteDetail>(`/repository/suites/${id}/archive`, json('POST'))
export const restoreSuite = (id: string) =>
  apiFetch<SuiteDetail>(`/repository/suites/${id}/restore`, json('POST'))

// --- allocations ---

/** `each` (create only): every chosen tester gets the whole set, in their own allocation. */
export type Strategy = 'none' | 'round_robin' | 'least_loaded' | 'manual' | 'each'

export interface AssignmentPlan {
  strategy: Strategy
  assignee_ids: string[]
  manual: Record<string, string>
}

export interface AllocationCreate {
  project_id: string
  name: string
  priority: RepoPriority
  start_date?: string | null
  due_date?: string | null
  note?: string | null
  suites: { suite_id: string; test_case_ids?: string[] | null }[]
  /** ADR-179: whole domains, products (with sub-products) or modules (with submodules): their approved test cases. */
  scopes?: { level: 'domain' | 'product' | 'module'; id: string }[]
  test_case_ids: string[]
  assignment: AssignmentPlan
  skip_unavailable: boolean
  /** A tester who already holds a test case open in the project: refuse (default), leave it out, or give it anyway. */
  duplicates?: 'block' | 'skip' | 'allow'
  /** ADR-176: testers of the project may claim unassigned test cases, at most `claim_cap` open ones each. */
  allow_claim?: boolean
  claim_cap?: number | null
  run_type?: 'Regression' | 'Sanity' | 'Smoke' | 'Retest'
}

export interface Problem {
  test_case_id: string | null
  display_id: string | null
  message: string
}

export interface TesterLoad {
  user_id: string
  name: string
  given: number
  open_before: number
  open_after: number
}

export interface AllocationPreview {
  case_count: number
  excluded: Problem[]
  copies_to_create: number
  copies_to_refresh: number
  copies_reused: number
  modules_to_create: number
  testers: TesterLoad[]
  unassigned: number
  warnings: string[]
  /** Allocations (test runs) that would be made: one per tester for `each`, else 1. */
  allocations: number
}

export interface Progress {
  total: number
  pending: number
  in_progress: number
  passed: number
  failed: number
  blocked: number
  ignored: number
  unassigned: number
  overdue: number
}

export interface AllocationSummary {
  id: string
  project_id: string
  project_name: string | null
  name: string
  status: 'active' | 'completed' | 'cancelled'
  priority: RepoPriority
  start_date: string | null
  due_date: string | null
  test_run_id: string
  created_by_name: string | null
  created_at: string
  progress: Progress
  testers: string[]
  /** Set when this is one tester's share of an "everyone does all" group. */
  group_id: string | null
  allow_claim: boolean
  claim_cap: number | null
  /** Set when the allocation's test run finished (status `completed`). */
  completed_at: string | null
}

export interface AllocationItem {
  id: string
  repo_case_id: string
  repo_display_id: string | null
  title: string | null
  repo_case_version: number
  repo_current_version: number | null
  suite_name: string | null
  suite_version: number | null
  project_case_id: string
  run_case_id: string
  status: string
  assignee_id: string | null
  assignee_name: string | null
  due_date: string | null
  overdue: boolean
  assignments: number
}

export interface AllocationDetail extends AllocationSummary {
  note: string | null
  items: AllocationItem[]
  excluded: Problem[]
  copies_created: number
  copies_refreshed: number
  warnings: string[]
  /** Allocations made by one create: more than 1 means a group (strategy `each`). */
  group_size: number
}

export interface AllocationList {
  items: AllocationSummary[]
  total: number
  page: number
  page_size: number
}

export interface ChangeResult {
  changed: number
  skipped: Problem[]
  allocation: AllocationDetail
}

export interface HistoryEntry {
  item_id: string
  repo_display_id: string | null
  title: string | null
  assignee_name: string | null
  assigned_by_name: string | null
  assigned_at: string
  ended_at: string | null
  end_reason: string | null
  reason: string | null
}

export interface Tester {
  user_id: string
  name: string
  email: string
  open_cases: number
  overdue: number
}

export interface WorkloadRow {
  user_id: string
  name: string
  projects: string[]
  open_cases: number
  in_progress: number
  overdue: number
  due_this_week: number
  completed_30d: number
  allocations: number
}

export interface AllocationGroup {
  id: string
  name: string
  project_id: string
  project_name: string | null
  created_by_name: string | null
  created_at: string
  status: 'active' | 'completed' | 'cancelled'
  case_count: number
  progress: Progress
  members: AllocationSummary[]
}

// --- ADR-176: accept, decline and claim; templates ---

export interface ItemChange {
  run_case_id: string
  allocation_id: string
  allocation_name: string
  assigned_to: string | null
  accepted_at: string | null
}

export interface ClaimableItem {
  run_case_id: string
  allocation_id: string
  allocation_name: string
  project_id: string
  project_name: string | null
  priority: RepoPriority
  due_date: string | null
  repo_display_id: string | null
  title: string | null
  held: number
  claim_cap: number | null
}

export type TemplateBody = Omit<AllocationCreate, 'name' | 'start_date' | 'due_date' | 'project_id'> & {
  project_id?: string | null
}

export interface AllocationTemplate {
  id: string
  name: string
  description: string | null
  body: TemplateBody
  created_by: string
  created_by_name: string | null
  created_at: string
}

export const acceptAllocatedItem = (runCaseId: string) =>
  apiFetch<ItemChange>(`/repository/allocation-items/${runCaseId}/accept`, json('POST'))
export const declineAllocatedItem = (runCaseId: string, reason: string) =>
  apiFetch<ItemChange>(`/repository/allocation-items/${runCaseId}/decline`, json('POST', { reason }))
export const claimAllocatedItem = (runCaseId: string) =>
  apiFetch<ItemChange>(`/repository/allocation-items/${runCaseId}/claim`, json('POST'))
export const listClaimable = () => apiFetch<ClaimableItem[]>('/repository/claimable')
export const listAllocationTemplates = () => apiFetch<AllocationTemplate[]>('/repository/allocation-templates')
export const createAllocationTemplate = (req: { name: string; description?: string | null; body: TemplateBody }) =>
  apiFetch<AllocationTemplate>('/repository/allocation-templates', json('POST', req))
export const deleteAllocationTemplate = (id: string) =>
  apiFetch<{ deleted: boolean }>(`/repository/allocation-templates/${id}`, json('DELETE'))
export const runAllocationTemplate = (
  id: string,
  req: {
    name: string
    project_id?: string | null
    start_date?: string | null
    due_date?: string | null
    assignment?: AssignmentPlan
    duplicates?: 'block' | 'skip' | 'allow'
  },
) => apiFetch<AllocationDetail>(`/repository/allocation-templates/${id}/use`, json('POST', req))

export const getAllocationGroup = (id: string) => apiFetch<AllocationGroup>(`/repository/allocations/groups/${id}`)
export const cancelAllocationGroup = (id: string) =>
  apiFetch<AllocationGroup>(`/repository/allocations/groups/${id}/cancel`, json('POST'))
export const listAllocations = (
  params: { project_id?: string; status?: string; search?: string; assignee_id?: string; group_id?: string; suite_id?: string; page?: number } = {},
) => apiFetch<AllocationList>(`/repository/allocations${qs({ page_size: 25, ...params })}`)
export const getAllocation = (id: string) => apiFetch<AllocationDetail>(`/repository/allocations/${id}`)
export const previewAllocation = (req: AllocationCreate) =>
  apiFetch<AllocationPreview>('/repository/allocations/preview', json('POST', req))
export const createAllocation = (req: AllocationCreate) =>
  apiFetch<AllocationDetail>('/repository/allocations', json('POST', req))
export const updateAllocation = (
  id: string,
  req: {
    name?: string
    priority?: RepoPriority
    start_date?: string | null
    due_date?: string | null
    note?: string | null
    allow_claim?: boolean
    claim_cap?: number | null
  },
) => apiFetch<AllocationDetail>(`/repository/allocations/${id}`, json('PATCH', req))
export const cancelAllocation = (id: string) =>
  apiFetch<AllocationDetail>(`/repository/allocations/${id}/cancel`, json('POST'))
export const assignAllocation = (id: string, req: { item_ids?: string[]; assignment: AssignmentPlan }) =>
  apiFetch<ChangeResult>(`/repository/allocations/${id}/assign`, json('POST', req))
export const reassignAllocation = (
  id: string,
  req: { item_ids?: string[]; from_user_id?: string; assignment: AssignmentPlan; reason?: string },
) => apiFetch<ChangeResult>(`/repository/allocations/${id}/reassign`, json('POST', req))
export const getAllocationHistory = (id: string) =>
  apiFetch<HistoryEntry[]>(`/repository/allocations/${id}/history`)
export const listEligibleTesters = (projectId: string) =>
  apiFetch<Tester[]>(`/repository/allocations/testers?project_id=${projectId}`)
export const getWorkload = (projectId?: string) =>
  apiFetch<{ testers: WorkloadRow[]; warn_over: number }>(`/repository/workload${qs({ project_id: projectId })}`)

// --- ADR-170: analytics ---

export interface RepositoryAnalytics {
  repository: {
    total: number
    archived: number
    by_status: Record<'draft' | 'ready_for_review' | 'approved' | 'deprecated', number>
    pending_approvals: number
    domains: { domain_id: string | null; name: string; count: number }[]
    health: {
      score: number
      no_steps: number
      no_expected_result: number
      stale: number
      stale_days: number
      unclassified: number
      deprecated: number
    }
    reuse: {
      allocated_cases: number
      never_allocated: number
      reuse_rate: number
      top: { test_case_id: string; display_id: string | null; title: string; allocations: number; projects: number }[]
    }
  }
  /** Null when the caller lacks `allocation.view`. */
  allocation: {
    allocations: { active: number; completed: number; cancelled: number }
    cases: number
    progress: Record<'pending' | 'in_progress' | 'passed' | 'failed' | 'blocked' | 'ignored', number>
    executed: number
    execution_percent: number
    pass_rate: number | null
    overdue: number
    unassigned: number
    requirement_coverage: { covered: number; total: number; percent: number | null }
    projects: { project: string; cases: number; executed: number; passed: number }[]
  } | null
}

export const getRepositoryAnalytics = () => apiFetch<RepositoryAnalytics>('/repository/analytics')
