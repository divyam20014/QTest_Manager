import { apiFetch } from '@/api/client'

// ADR-164: the tenant test case repository and the read-only global library.

export type RepoStatus = 'draft' | 'ready_for_review' | 'approved' | 'deprecated'
export type RepoPriority = 'Low' | 'Medium' | 'High' | 'Critical'
export type RepoAutomation = 'Manual' | 'Automated' | 'Candidate for Automation'

export interface PathItem {
  id: string
  name: string
}

export interface RepoDomain {
  id: string
  name: string
  description: string | null
  case_count: number
}
export interface RepoProduct {
  id: string
  domain_id: string
  parent_id: string | null
  name: string
  description: string | null
  case_count: number
}
export interface RepoModule {
  id: string
  product_id: string
  parent_id: string | null
  name: string
  description: string | null
  case_count: number
}
export interface Hierarchy {
  domains: RepoDomain[]
  products: RepoProduct[]
  modules: RepoModule[]
  unclassified_count: number
}

export interface RepoStep {
  step_number?: number
  action: string
  expected: string
  test_data?: string | null
}

export interface RepoCaseSummary {
  id: string
  display_id: string | null
  title: string
  priority: RepoPriority
  status: RepoStatus
  test_type: string | null
  severity: string | null
  automation_status: string | null
  domain: PathItem | null
  product: PathItem | null
  module: PathItem | null
  source_global_case_id: string | null
  source_global_version: number | null
  library_current_version?: number | null
  version_number: number
  row_version: number
  created_at: string
  archived_at: string | null
}

export interface RepoCase extends RepoCaseSummary {
  description: string
  preconditions: string | null
  test_data: string | null
  expected_result: string | null
  postconditions: string | null
  scenario_id: string | null
  scenario_description: string | null
  environment: string | null
  requirement_ref: string | null
  steps: (RepoStep & { step_number: number })[]
  source_global_display_id: string | null
  current_approval: Approval | null
}

export interface RepoCaseInput {
  title: string
  priority: RepoPriority
  description: string
  preconditions: string | null
  test_data: string | null
  expected_result: string | null
  postconditions: string | null
  scenario_id: string | null
  scenario_description: string | null
  test_type: string | null
  severity: string | null
  automation_status: RepoAutomation
  environment: string | null
  requirement_ref: string | null
  repo_domain_id: string | null
  repo_product_id: string | null
  repo_module_id: string | null
  steps: { action: string; expected: string; test_data: string | null }[]
}

export interface RepoCaseList {
  items: RepoCaseSummary[]
  total: number
  page: number
  page_size: number
}

export interface RepoListParams {
  search?: string
  domain_id?: string
  product_id?: string
  module_id?: string
  unclassified?: boolean
  archived?: boolean
  status?: RepoStatus | ''
  priority?: RepoPriority | ''
  source?: 'global' | 'own' | ''
  sort?: 'created' | 'id' | 'title' | 'priority'
  page?: number
  page_size?: number
}

export interface BulkResult {
  succeeded: number
  failed: number
  items: { test_case_id: string; ok: boolean; error: string | null }[]
  /** Review by scope: matching test cases this call left for the next one. */
  remaining?: number
}

export interface CopyResult {
  copied: number
  skipped: number
  items: {
    global_case_id: string
    result: 'copied' | 'already_copied' | 'unavailable'
    test_case_id: string | null
    display_id: string | null
  }[]
}

function qs(params: object): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '' && value !== false) query.set(key, String(value))
  }
  const text = query.toString()
  return text ? `?${text}` : ''
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
})

export const getHierarchy = () => apiFetch<Hierarchy>('/repository/hierarchy')

export const createDomain = (req: { name: string }) =>
  apiFetch<RepoDomain>('/repository/domains', json('POST', req))
export const renameDomain = (id: string, name: string) =>
  apiFetch<RepoDomain>(`/repository/domains/${id}`, json('PATCH', { name }))
export const deleteDomain = (id: string, cascade = false) =>
  apiFetch<{ deleted: boolean }>(`/repository/domains/${id}${cascade ? '?cascade=true' : ''}`, json('DELETE'))

export const createProduct = (req: { domain_id: string; parent_id?: string | null; name: string }) =>
  apiFetch<RepoProduct>('/repository/products', json('POST', req))
export const renameProduct = (id: string, name: string) =>
  apiFetch<RepoProduct>(`/repository/products/${id}`, json('PATCH', { name }))
export const deleteProduct = (id: string, cascade = false) =>
  apiFetch<{ deleted: boolean }>(`/repository/products/${id}${cascade ? '?cascade=true' : ''}`, json('DELETE'))

export const createModule = (req: { product_id: string; parent_id?: string | null; name: string }) =>
  apiFetch<RepoModule>('/repository/modules', json('POST', req))
export const renameModule = (id: string, name: string) =>
  apiFetch<RepoModule>(`/repository/modules/${id}`, json('PATCH', { name }))
export const deleteModule = (id: string, cascade = false) =>
  apiFetch<{ deleted: boolean }>(`/repository/modules/${id}${cascade ? '?cascade=true' : ''}`, json('DELETE'))

export const listRepoCases = (params: RepoListParams = {}) =>
  apiFetch<RepoCaseList>(`/repository/test-cases${qs(params)}`)
export const getRepoCase = (id: string) => apiFetch<RepoCase>(`/repository/test-cases/${id}`)
export const createRepoCase = (req: RepoCaseInput) =>
  apiFetch<RepoCase>('/repository/test-cases', json('POST', req))
export const updateRepoCase = (id: string, req: Partial<RepoCaseInput> & { expected_version?: number }) =>
  apiFetch<RepoCase>(`/repository/test-cases/${id}`, json('PATCH', req))
export const deleteRepoCase = (id: string) =>
  apiFetch<{ deleted: boolean }>(`/repository/test-cases/${id}`, json('DELETE'))
export const bulkRepoCases = (req: {
  action: 'update' | 'delete'
  test_case_ids: string[]
  priority?: RepoPriority
  repo_domain_id?: string | null
  repo_product_id?: string | null
  repo_module_id?: string | null
}) => apiFetch<BulkResult>('/repository/test-cases/bulk', json('POST', req))

export type ReviewScope = { level: 'all' } | { level: 'domain' | 'product' | 'module'; id: string }
export const bulkReviewRepoCases = (
  req:
    | { action: 'submit' | 'approve'; test_case_ids: string[] }
    | { action: 'submit' | 'approve'; scope: ReviewScope; include_drafts?: boolean; skip?: number },
) =>
  apiFetch<BulkResult>('/repository/test-cases/bulk-review', json('POST', req))

export const copyFromGlobal =(req: { global_case_ids: string[]; copy_again?: boolean }) =>
  apiFetch<CopyResult>('/repository/copy-from-global', json('POST', req))

// --- the global library, read-only for tenants ---

export interface GlobalSummary {
  id: string
  display_id: string
  status: string
  domain: string
  product: string | null
  sub_product: string | null
  module: string | null
  submodule: string | null
  title: string
  priority: RepoPriority
  test_type: string | null
  severity: string | null
  automation_status: string | null
  version_number: number | null
  step_count: number
  updated_at: string
}

export interface GlobalDetail {
  id: string
  display_id: string
  domain: string
  product: string | null
  sub_product: string | null
  module: string | null
  submodule: string | null
  current_version: {
    version_number: number
    title: string
    description: string
    priority: RepoPriority
    test_type: string | null
    severity: string | null
    automation_status: string | null
    environment: string | null
    requirement_ref: string | null
    prerequisite: string | null
    test_data: string | null
    postconditions: string | null
    expected_result: string | null
    steps: { step_number: number; action: string; expected: string; test_data: string | null }[]
    published_at: string | null
  } | null
}

export interface GlobalList {
  items: GlobalSummary[]
  total: number
  page: number
  page_size: number
}

export interface GlobalFacets {
  domains: { name: string; count: number }[]
  products: { domain: string; name: string; count: number }[]
  modules: { domain: string; product: string | null; name: string; count: number }[]
  priorities: { name: string; count: number }[]
  test_types: { name: string; count: number }[]
}

export interface GlobalListParams {
  search?: string
  domain?: string
  product?: string
  priority?: RepoPriority | ''
  page?: number
  page_size?: number
}

export const listGlobalLibrary = (params: GlobalListParams = {}) =>
  apiFetch<GlobalList>(`/repository/global/test-cases${qs(params)}`)
export const getGlobalLibraryCase = (id: string) =>
  apiFetch<GlobalDetail>(`/repository/global/test-cases/${id}`)
export const getGlobalFacets = () => apiFetch<GlobalFacets>('/repository/global/facets')

// --- review, approval, versions, archive (ADR-165) ---

export type ApprovalMode = 'none' | 'single' | 'multi'
export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'withdrawn'

export interface WorkflowStep {
  order: number
  name: string
  role_id: string | null
  role_name: string | null
}

export interface Workflow {
  mode: ApprovalMode
  steps: WorkflowStep[]
  updated_at: string | null
}

export interface ApproverRole {
  id: string
  name: string
  is_system: boolean
}

export interface Decision {
  step_order: number
  step_name: string
  decision: 'approved' | 'rejected'
  decided_by: string
  decided_by_name: string | null
  reason: string | null
  decided_at: string
}

export interface Approval {
  id: string
  test_case_id: string
  version_number: number
  status: ApprovalStatus
  submitted_by: string
  submitted_by_name: string | null
  submitted_at: string
  completed_at: string | null
  current_step: number
  total_steps: number
  waiting_for: string | null
  steps: WorkflowStep[]
  decisions: Decision[]
  can_decide: boolean
}

export interface InboxItem {
  approval: Approval
  test_case_id: string
  display_id: string | null
  title: string
  priority: RepoPriority
}

export interface RepoVersion {
  version_number: number
  title: string
  description: string
  preconditions: string | null
  test_data: string | null
  expected_result: string | null
  postconditions: string | null
  approved_by: string | null
  approved_at: string | null
  created_at: string
  steps: { step_number: number; action: string; expected: string; test_data: string | null }[]
}

export interface VersionCompare {
  from_version: number
  to_version: number
  title_changed: boolean
  old_title: string
  new_title: string
  description_changed: boolean
  old_description: string
  new_description: string
  steps: {
    step_number: number
    change: 'added' | 'removed' | 'modified' | 'unchanged'
    old_action: string | null
    old_expected: string | null
    new_action: string | null
    new_expected: string | null
  }[]
  field_changes: { field: string; label: string; old: string | null; new: string | null }[]
}

export interface HistoryEntry {
  id: string
  action: string
  user_name: string | null
  event_metadata: Record<string, unknown>
  created_at: string
}

const act = (id: string, what: string, body?: unknown) =>
  apiFetch<RepoCase>(`/repository/test-cases/${id}/${what}`, json('POST', body))

export const submitRepoCase = (id: string) => act(id, 'submit')
export const approveRepoCase = (id: string, comment?: string) =>
  act(id, 'approve', comment ? { comment } : undefined)
export const rejectRepoCase = (id: string, reason: string) => act(id, 'reject', { reason })
export const withdrawRepoCase = (id: string) => act(id, 'withdraw')
export const deprecateRepoCase = (id: string) => act(id, 'deprecate')
export const archiveRepoCase = (id: string) => act(id, 'archive')
export const restoreRepoCase = (id: string) => act(id, 'restore')

export const listRepoApprovals = (id: string) =>
  apiFetch<Approval[]>(`/repository/test-cases/${id}/approvals`)
export const listRepoVersions = (id: string) =>
  apiFetch<RepoVersion[]>(`/repository/test-cases/${id}/versions`)
export const compareRepoVersions = (id: string, from: number, to: number) =>
  apiFetch<VersionCompare>(
    `/repository/test-cases/${id}/versions/compare?from_version=${from}&to_version=${to}`,
  )
export const getRepoHistory = (id: string) =>
  apiFetch<HistoryEntry[]>(`/repository/test-cases/${id}/history`)
export const getApprovalInbox = (mine: boolean) =>
  apiFetch<{ items: InboxItem[]; total: number }>(
    `/repository/approvals${mine ? '?mine=true' : ''}`,
  )
export const getWorkflow = () => apiFetch<Workflow>('/repository/settings/approval')
export const getApproverRoles = () => apiFetch<ApproverRole[]>('/repository/settings/approval/roles')
export const setWorkflow = (req: {
  mode: ApprovalMode
  steps: { name: string; role_id: string }[]
}) => apiFetch<Workflow>('/repository/settings/approval', json('PUT', req))

// ADR-186: deleted cases can be listed and brought back.
export interface TrashItem {
  id: string
  display_id: string | null
  title: string
  priority: string
  status: RepoStatus
  module: PathItem | null
  deleted_at: string
  deleted_by_name: string | null
}
export const listTrash = (page = 1, pageSize = 50) =>
  apiFetch<{ items: TrashItem[]; total: number; page: number; page_size: number }>(
    `/repository/test-cases/trash${qs({ page, page_size: pageSize })}`,
  )
export const undeleteCase = (id: string) =>
  apiFetch<RepoCase>(`/repository/test-cases/${id}/undelete`, json('POST'))
