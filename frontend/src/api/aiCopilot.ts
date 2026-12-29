import { type AIExecution, type FollowOptions, type WithWarnings, followExecution } from '@/api/ai'
import { apiFetch } from '@/api/client'

// ADR-233: AI Defect Intelligence, approvals of suggested changes, Copilot status reports,
// their schedules and the AI dashboard. Code computes every finding and figure; the model
// only suggests values from the organization's lists and writes the report prose.

// --- defect intelligence ------------------------------------------------------------------

export type SuggestibleField = 'severity' | 'priority' | 'root_cause'

export const SUGGESTIBLE_LABEL: Record<SuggestibleField, string> = {
  severity: 'Severity',
  priority: 'Priority',
  root_cause: 'Root cause',
}

export interface CompletenessFinding {
  field: string
  level: 'required' | 'recommended'
  message: string
}

export interface SimilarDefect {
  id: string
  display_id: string | null
  title: string
  status: string
  similarity: number
  closed: boolean
}

export interface RelatedRecord {
  id: string
  display_id: string | null
  title: string
  status: string
  score: number
}

export interface RegressionCase {
  id: string
  display_id: string | null
  title: string
  status: string
  reason: string
}

export interface SuggestedValue {
  value: string
  reason: string
  quote: string
}

export interface SuggestedChange {
  field: SuggestibleField
  old: string | null
  new: string
}

export interface DefectAnalysis {
  defect_version: number
  current: Record<SuggestibleField, string | null>
  completeness: CompletenessFinding[]
  complete: boolean
  duplicates: SimilarDefect[]
  related: { test_cases: RelatedRecord[]; requirements: RelatedRecord[] }
  regression_set: RegressionCase[]
  suggestion: {
    severity: SuggestedValue | null
    priority: SuggestedValue | null
    root_cause: SuggestedValue | null
    next_steps: string
  }
  suggested_changes: SuggestedChange[]
}

export interface DefectAnalysisRun {
  executionId: string
  result: DefectAnalysis & WithWarnings
}

/** Starts an analysis and follows it; the run's id is what an approval is proposed from. */
export async function analyzeDefect(defectId: string, options: FollowOptions = {}): Promise<DefectAnalysisRun> {
  let executionId = ''
  const result = await followExecution<DefectAnalysis>(
    apiFetch<AIExecution>(`/ai/defects/${defectId}/analyze`, { method: 'POST' }),
    {
      ...options,
      onProgress: (execution) => {
        executionId = execution.id
        options.onProgress?.(execution)
      },
    },
  )
  return { executionId, result }
}

// --- approvals ----------------------------------------------------------------------------

export type ApprovalStatus = 'pending' | 'applied' | 'rejected' | 'withdrawn' | 'expired' | 'stale'

export const APPROVAL_STATUS_LABEL: Record<ApprovalStatus, string> = {
  pending: 'Waiting',
  applied: 'Applied',
  rejected: 'Rejected',
  withdrawn: 'Withdrawn',
  expired: 'Expired',
  stale: 'Out of date',
}

export interface Approval {
  id: string
  project_id: string
  project_name: string
  execution_id: string | null
  action: string
  target_type: string
  target_id: string
  target_title: string
  target_display_id: string | null
  target_version: number
  changes: SuggestedChange[]
  status: ApprovalStatus
  requested_by: string
  requested_by_name: string
  created_at: string
  expires_at: string
  decided_by: string | null
  decided_by_name: string | null
  decided_at: string | null
  note: string | null
  can_decide: boolean
  can_withdraw: boolean
}

export function listApprovals(params: { status?: 'pending' | 'all'; target_id?: string } = {}): Promise<Approval[]> {
  const query = new URLSearchParams()
  if (params.status) query.set('status', params.status)
  if (params.target_id) query.set('target_id', params.target_id)
  const qs = query.toString()
  return apiFetch<Approval[]>(`/ai/approvals${qs ? `?${qs}` : ''}`)
}

export function proposeApproval(body: {
  execution_id: string
  fields: SuggestibleField[]
  apply_now?: boolean
}): Promise<Approval> {
  return apiFetch<Approval>('/ai/approvals', { method: 'POST', body: JSON.stringify(body) })
}

export function approveApproval(id: string, note?: string): Promise<Approval> {
  return apiFetch<Approval>(`/ai/approvals/${id}/approve`, {
    method: 'POST',
    body: JSON.stringify({ note: note || null }),
  })
}

export function rejectApproval(id: string, note?: string): Promise<Approval> {
  return apiFetch<Approval>(`/ai/approvals/${id}/reject`, {
    method: 'POST',
    body: JSON.stringify({ note: note || null }),
  })
}

export function withdrawApproval(id: string): Promise<Approval> {
  return apiFetch<Approval>(`/ai/approvals/${id}/withdraw`, { method: 'POST' })
}

// --- status reports -----------------------------------------------------------------------

export interface StatusFigure {
  key: string
  label: string
  value: string
  source: string
}

export interface StatusReport {
  scope: { project_id: string; project_name: string; release_id: string | null; release_name: string | null }
  figures: StatusFigure[]
  generated_at: string
  report: { summary: string; risks: string[]; actions: string[] } | null
}

export function startStatusReport(
  body: { project_id: string; release_id?: string | null },
  options?: FollowOptions,
): Promise<StatusReport & WithWarnings> {
  const start = apiFetch<AIExecution>('/ai/status-reports', { method: 'POST', body: JSON.stringify(body) })
  return followExecution<StatusReport>(start, options)
}

export type Cadence = 'daily' | 'weekly'

export interface ReportSchedule {
  id: string
  project_id: string
  project_name: string
  release_id: string | null
  release_name: string | null
  name: string
  cadence: Cadence
  recipients: { id: string; name: string }[]
  enabled: boolean
  created_by: string
  created_by_name: string
  created_at: string
  last_run_at: string | null
  last_execution_id: string | null
}

export interface ReportScheduleInput {
  project_id: string
  release_id?: string | null
  name: string
  cadence: Cadence
  recipient_ids: string[]
  enabled?: boolean
}

export function listReportSchedules(): Promise<ReportSchedule[]> {
  return apiFetch<ReportSchedule[]>('/ai/report-schedules')
}

export function createReportSchedule(body: ReportScheduleInput): Promise<ReportSchedule> {
  return apiFetch<ReportSchedule>('/ai/report-schedules', { method: 'POST', body: JSON.stringify(body) })
}

export function updateReportSchedule(
  id: string,
  body: Partial<Omit<ReportScheduleInput, 'project_id'>>,
): Promise<ReportSchedule> {
  return apiFetch<ReportSchedule>(`/ai/report-schedules/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export function deleteReportSchedule(id: string): Promise<null> {
  return apiFetch<null>(`/ai/report-schedules/${id}`, { method: 'DELETE' })
}

// --- dashboard ----------------------------------------------------------------------------

export interface AIDashboard {
  days: number
  scope: 'organization' | 'mine'
  runs_by_status: Record<string, number>
  runs_by_agent: { agent: string; name: string; runs: number }[]
  median_seconds: number | null
  drafts_pending: number
  drafts_kept: number
  drafts_discarded: number
  keep_rate: number | null
  approvals_by_status: Partial<Record<ApprovalStatus, number>>
}

export function getAIDashboard(): Promise<AIDashboard> {
  return apiFetch<AIDashboard>('/ai/dashboard')
}
