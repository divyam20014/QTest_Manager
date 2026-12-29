import { type AIExecution, type FollowOptions, type WithWarnings, followExecution } from '@/api/ai'
import type { KnowledgeHit } from '@/api/aiKnowledge'
import { apiFetch } from '@/api/client'

// ADR-231: the BRD workflow, the Motor Insurance Domain Expert and the Reviews tab, where
// people keep or discard what AI runs created as drafts.

export type DraftReviewStatus = 'pending' | 'kept' | 'discarded'
export type FindingKind = 'consistent' | 'conflict' | 'not_covered' | 'unclear'
export type Citation = KnowledgeHit['citation']

export interface DraftCounts {
  requirements: number
  test_cases: number
  pending: number
  kept: number
  discarded: number
}

export interface DraftBatch {
  execution_id: string
  agent_key: string
  capability: string
  status: AIExecution['status']
  project_id: string
  project_name: string | null
  source_title: string | null
  started_by_name: string | null
  created_at: string
  finished_at: string | null
  counts: DraftCounts
}

export interface RuleRef {
  key: string
  name: string
  version: number
  citation: { knowledge_source_id: string; title: string | null; page: number | null } | null
}

export interface DomainFinding {
  kind: FindingKind
  message: string
  rule: RuleRef | null
  passage: Citation | null
  /** "rules": decided by the rule lookup (no approved rule found); "model": by the agent. */
  by: 'rules' | 'model'
}

export interface PossibleDuplicate {
  id: string
  display_id: string | null
  title: string
  score: number
}

export interface DraftRecord {
  id: string
  entity_type: 'requirement' | 'test_case'
  entity_id: string
  display_id: string | null
  title: string
  /** The record's own status now (draft, in_review, approved...), or "deleted". */
  record_status: string
  review_status: DraftReviewStatus
  source_ref: string | null
  citation: (Citation & { chunk_id?: string }) | null
  findings: DomainFinding[] | null
  duplicates: PossibleDuplicate[] | null
  meta: { no_ref?: boolean; rule_topics?: string[] } | null
  scenario_type: string | null
  missing_for_review: string[]
  decided_by_name: string | null
  decided_at: string | null
  can_discard: boolean
  children: DraftRecord[]
}

export interface DraftBatchDetail extends DraftBatch {
  warnings: string[]
  records: DraftRecord[]
}

export interface DraftDecisionResult {
  decided: string[]
  skipped: { id: string; reason: string }[]
}

export function listReviews(params: { status?: 'pending' | 'all'; project_id?: string } = {}): Promise<DraftBatch[]> {
  const search = new URLSearchParams()
  if (params.status) search.set('status', params.status)
  if (params.project_id) search.set('project_id', params.project_id)
  const qs = search.toString()
  return apiFetch<DraftBatch[]>(`/ai/reviews${qs ? `?${qs}` : ''}`)
}

export function getReview(executionId: string): Promise<DraftBatchDetail> {
  return apiFetch<DraftBatchDetail>(`/ai/reviews/${executionId}`)
}

export function decideDrafts(recordIds: string[], decision: 'keep' | 'discard'): Promise<DraftDecisionResult> {
  return apiFetch<DraftDecisionResult>('/ai/reviews/decisions', {
    method: 'POST',
    body: JSON.stringify({ record_ids: recordIds, decision }),
  })
}

export interface BrdWorkflowRequest {
  knowledge_source_id: string
  project_id?: string | null
  generate_test_cases: boolean
  cases_per_requirement: number
}

/** Starts the BRD workflow. It runs in the background, in turns, for minutes to an hour. */
export function startBrdWorkflow(body: BrdWorkflowRequest): Promise<AIExecution> {
  return apiFetch<AIExecution>('/ai/brd-workflows', { method: 'POST', body: JSON.stringify(body) })
}

export interface BrdWorkflowResult {
  stage: 'extract' | 'domain' | 'test_cases' | 'done'
  source_title: string
  counts: {
    requirements: number
    test_cases: number
    repeated_refs_skipped: number
    domain_checked: number
    conflicts: number
    not_covered: number
    possible_duplicates: number
  }
  warnings?: string[]
}

export interface DomainAnswer {
  answer: string
  covered: boolean
  citations: Citation[]
  rules: RuleRef[]
  total_tokens: number
}

export function askDomainExpert(
  question: string,
  projectId: string | null,
  options?: FollowOptions,
): Promise<DomainAnswer & WithWarnings> {
  const start = apiFetch<AIExecution>('/ai/domain/questions', {
    method: 'POST',
    body: JSON.stringify({ question, project_id: projectId }),
  })
  return followExecution<DomainAnswer>(start, options)
}

export interface DomainCheckResult {
  findings: DomainFinding[]
  summary: Partial<Record<FindingKind, number>>
  total_tokens: number
}

export function checkRequirementAgainstRules(
  requirementId: string,
  options?: FollowOptions,
): Promise<DomainCheckResult & WithWarnings> {
  const start = apiFetch<AIExecution>(`/requirements/${requirementId}/ai-domain-check`, { method: 'POST' })
  return followExecution<DomainCheckResult>(start, options)
}

export const FINDING_LABEL: Record<FindingKind, string> = {
  consistent: 'Agrees with rule',
  conflict: 'Conflicts with rule',
  not_covered: 'Not covered by an approved rule',
  unclear: 'Unclear',
}

export const FINDING_TONE: Record<FindingKind, 'positive' | 'critical' | 'warning' | 'neutral'> = {
  consistent: 'positive',
  conflict: 'critical',
  not_covered: 'warning',
  unclear: 'neutral',
}
