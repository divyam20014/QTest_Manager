import { type AIExecution, type FollowOptions, type WithWarnings, followExecution } from '@/api/ai'
import type { Condition, RuleVersionStatus } from '@/api/aiKnowledge'
import { apiFetch } from '@/api/client'

// ADR-232: premium plans (rate tables and formulas, approved like insurance rules) and the
// insurance checks. Every amount is calculated by the server from an approved plan and
// travels as a string, so no paisa is lost to floating point on the way.

export type Component = 'od' | 'tp' | 'pa_cpa' | 'addon' | 'discount' | 'ncb' | 'gst' | 'other' | 'total'
export type LineComponent = Exclude<Component, 'total'>
export type Stage = 'quotation' | 'proposal' | 'policy' | 'ledger'

export const COMPONENT_LABEL: Record<Component, string> = {
  od: 'Own damage (OD)',
  tp: 'Third party (TP)',
  pa_cpa: 'PA / CPA',
  addon: 'Add-ons',
  discount: 'Discounts',
  ncb: 'No claim bonus (NCB)',
  gst: 'GST',
  other: 'Other charges',
  total: 'Total premium',
}
export const STAGE_LABEL: Record<Stage, string> = {
  quotation: 'Quotation',
  proposal: 'Proposal',
  policy: 'Policy',
  ledger: 'Financial ledger',
}

// --- premium plans -----------------------------------------------------------------------

export interface PlanStep {
  key: string
  label: string
  component: Component | null
  formula: string
}

export interface PremiumPlan {
  id: string
  key: string
  name: string
  insurer: string | null
  product: string | null
  description: string | null
  created_at: string
  updated_at: string
  current_version: number | null
  current_effective_to: string | null
  open_version: number | null
  open_status: RuleVersionStatus | null
  versions_count: number
}

export interface PlanSummary {
  inputs: string[]
  tables: number
  steps: number
  components: Component[]
}

export interface PremiumPlanVersion {
  id: string
  plan_id: string
  version: number
  status: RuleVersionStatus
  applicability: Condition | null
  applicability_text: string | null
  definition: Record<string, unknown>
  steps: PlanStep[]
  summary: PlanSummary
  effective_from: string
  effective_to: string | null
  knowledge_source_id: string | null
  knowledge_source_title: string | null
  source_page: number | null
  change_note: string | null
  created_by: string
  created_by_name: string | null
  created_at: string
  submitted_at: string | null
  decided_by: string | null
  decided_by_name: string | null
  decided_at: string | null
  decision_note: string | null
  retired_at: string | null
  can_decide: boolean
}

export interface PremiumPlanDetail extends PremiumPlan {
  versions: PremiumPlanVersion[]
}

export interface PlanVersionDraft {
  applicability: Condition | null
  definition: Record<string, unknown>
  effective_from: string
  effective_to: string | null
  knowledge_source_id: string | null
  source_page: number | null
  change_note: string | null
}

export interface PlanCheck {
  valid: boolean
  error: string | null
  path: string | null
  summary: PlanSummary | null
  steps: PlanStep[]
}

export interface CalculationStep {
  key: string
  label: string
  component: Component | null
  value: string | null
  status: 'ok' | 'not_applicable' | 'incomplete'
  formula: string
  used: Record<string, string>
  note: string | null
}

export interface Calculation {
  status: 'complete' | 'incomplete'
  steps: CalculationStep[]
  components: Partial<Record<Component, string | null>>
  total: string | null
  missing_inputs: string[]
  invalid_inputs: string[]
  problems: string[]
}

export function listPremiumPlans(params: { search?: string; awaiting_approval?: boolean } = {}): Promise<PremiumPlan[]> {
  const query = new URLSearchParams()
  if (params.search) query.set('search', params.search)
  if (params.awaiting_approval) query.set('awaiting_approval', 'true')
  const suffix = query.toString() ? `?${query}` : ''
  return apiFetch<PremiumPlan[]>(`/ai/premium-plans${suffix}`)
}

export function getPremiumPlan(id: string): Promise<PremiumPlanDetail> {
  return apiFetch<PremiumPlanDetail>(`/ai/premium-plans/${id}`)
}

export function createPremiumPlan(body: {
  key: string
  name: string
  insurer?: string
  product?: string
  description?: string
}): Promise<PremiumPlanDetail> {
  return apiFetch<PremiumPlanDetail>('/ai/premium-plans', { method: 'POST', body: JSON.stringify(body) })
}

export function createPlanVersion(planId: string, body: PlanVersionDraft): Promise<PremiumPlanVersion> {
  return apiFetch<PremiumPlanVersion>(`/ai/premium-plans/${planId}/versions`, { method: 'POST', body: JSON.stringify(body) })
}

export function updatePlanVersion(planId: string, versionId: string, body: PlanVersionDraft): Promise<PremiumPlanVersion> {
  return apiFetch<PremiumPlanVersion>(`/ai/premium-plans/${planId}/versions/${versionId}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function deletePlanVersion(planId: string, versionId: string): Promise<null> {
  return apiFetch<null>(`/ai/premium-plans/${planId}/versions/${versionId}`, { method: 'DELETE' })
}

export function planVersionAction(
  planId: string,
  versionId: string,
  action: 'submit' | 'approve' | 'reject' | 'retire',
  note?: string,
): Promise<PremiumPlanVersion> {
  const init: RequestInit = { method: 'POST' }
  if (action !== 'submit') init.body = JSON.stringify({ note: note ?? null })
  return apiFetch<PremiumPlanVersion>(`/ai/premium-plans/${planId}/versions/${versionId}/${action}`, init)
}

export function tryPlanVersion(planId: string, versionId: string, inputs: Record<string, unknown>): Promise<Calculation> {
  return apiFetch<Calculation>(`/ai/premium-plans/${planId}/versions/${versionId}/try`, {
    method: 'POST',
    body: JSON.stringify({ inputs }),
  })
}

export function checkPlanDefinition(definition: unknown): Promise<PlanCheck> {
  return apiFetch<PlanCheck>('/ai/premium-plans/check-definition', { method: 'POST', body: JSON.stringify({ definition }) })
}

// --- premium validation ------------------------------------------------------------------

export interface PremiumLine {
  component: LineComponent
  label: string
  amount: string
}

export interface StageInput {
  stage: Stage
  lines?: PremiumLine[]
  total?: string | null
  source_id?: string
}

export type ComparisonStatus =
  | 'match'
  | 'rounding_difference'
  | 'mismatch'
  | 'missing'
  | 'unexpected'
  | 'incomplete'
  | 'not_applicable'

export interface ComparisonRow {
  component: Component
  label: string
  expected: string | null
  actual: string | null
  difference: string | null
  status: ComparisonStatus
}

export interface StageIssue {
  kind: 'duplicate_line' | 'total_mismatch'
  component: Component
  message: string
}

export interface StageResult extends StageInput {
  issues: StageIssue[]
  comparison: ComparisonRow[]
  document?: { source_id: string; title: string; pages: Partial<Record<Component, number>> }
}

export type LifecycleStatus = 'unchanged' | 'rounding_difference' | 'changed' | 'dropped' | 'added'

export interface LifecycleStep {
  from: Stage
  to: Stage
  rows: { component: Component; label: string; before: string | null; after: string | null; difference: string | null; status: LifecycleStatus }[]
}

export interface ChosenPlan {
  key: string
  name: string
  insurer: string | null
  product: string | null
  version: number
  effective_from: string
  effective_to: string | null
  citation: { knowledge_source_id: string; title: string | null; page: number | null } | null
}

export type Conclusion = 'reconciled' | 'discrepancies_found' | 'incomplete'

export interface PremiumValidationResult {
  as_of: string
  plan: ChosenPlan
  calculation: Calculation
  stages: StageResult[]
  lifecycle: LifecycleStep[]
  conclusion: Conclusion
  summary: Partial<Record<ComparisonStatus, number>>
  follow_ups: string[]
  explanation: string | null
  tolerance: string
}

export interface PremiumValidationRequest {
  plan_key?: string
  as_of?: string
  facts: Record<string, unknown>
  stages: StageInput[]
  tolerance?: string
  explain?: boolean
}

function start(path: string, body: unknown): Promise<AIExecution> {
  return apiFetch<AIExecution>(path, { method: 'POST', body: JSON.stringify(body) })
}

export function validatePremium(
  body: PremiumValidationRequest,
  options?: FollowOptions,
): Promise<PremiumValidationResult & WithWarnings> {
  return followExecution<PremiumValidationResult>(start('/ai/insurance/premium-validation', body), options)
}

// --- insurer quotes ----------------------------------------------------------------------

export interface QuoteInput {
  insurer: string
  plan_key?: string
  lines: PremiumLine[]
  total?: string | null
}

export interface QuoteResult {
  insurer: string
  amounts: Partial<Record<LineComponent, string>>
  total: string
  total_basis: 'stated' | 'sum_of_lines'
  issues: StageIssue[]
  plan: ChosenPlan | null
  comparison: ComparisonRow[] | null
}

export interface QuoteMatrixRow {
  component: Component
  label: string
  values: Record<string, string | null>
  lowest: string[]
  highest: string[]
  spread: string | null
  missing_from: string[]
}

export interface QuoteComparisonResult {
  as_of: string
  quotes: QuoteResult[]
  matrix: QuoteMatrixRow[]
  summary: { lowest_total: string[]; quotes: number; quotes_with_issues: number }
  explanation: string | null
  tolerance: string
}

export function compareInsurerQuotes(
  body: { quotes: QuoteInput[]; facts?: Record<string, unknown>; as_of?: string; tolerance?: string; explain?: boolean },
  options?: FollowOptions,
): Promise<QuoteComparisonResult & WithWarnings> {
  return followExecution<QuoteComparisonResult>(start('/ai/insurance/quote-comparison', body), options)
}

// --- documents ---------------------------------------------------------------------------

export type DocumentRole = 'quotation' | 'proposal' | 'policy_schedule' | 'invoice' | 'endorsement' | 'cancellation'
export type FieldResult =
  | 'match'
  | 'mismatch'
  | 'missing_in_document'
  | 'missing_in_source'
  | 'unable_to_extract'
  | 'not_applicable'
  | 'requires_manual_review'

export const FIELD_RESULT_LABEL: Record<FieldResult, string> = {
  match: 'Match',
  mismatch: 'Mismatch',
  missing_in_document: 'Missing in document',
  missing_in_source: 'Missing in source',
  unable_to_extract: 'Unable to extract',
  not_applicable: 'Not applicable',
  requires_manual_review: 'Requires manual review',
}
export const FIELD_RESULT_TONE: Record<FieldResult, 'neutral' | 'positive' | 'warning' | 'critical' | 'info'> = {
  match: 'positive',
  mismatch: 'critical',
  missing_in_document: 'critical',
  missing_in_source: 'info',
  unable_to_extract: 'warning',
  not_applicable: 'neutral',
  requires_manual_review: 'warning',
}

export interface DocumentField {
  key: string
  label: string
  group: string
  type: string
  labels: string[]
}

export interface FieldRow {
  field: string
  label: string
  group: string
  source_id: string
  document: string
  role: DocumentRole
  result: FieldResult
  found: string | null
  expected: string | null
  page: number | null
  evidence: string | null
  method: 'label' | 'model' | null
  confidence: string | null
  difference: string | null
  note: string | null
}

export interface DocumentValidationResult {
  overall: 'passed' | 'failed' | 'needs_review'
  documents: {
    source_id: string
    title: string
    file_name: string
    role: DocumentRole
    pages: number
    unreadable_pages: number[]
    fields_found: number
  }[]
  fields: FieldRow[]
  inconsistencies: {
    field: string
    label: string
    values: { source_id: string; document: string; page: number | null; value: string }[]
  }[]
  summary: Record<FieldResult, number>
}

export function listDocumentFields(): Promise<DocumentField[]> {
  return apiFetch<DocumentField[]>('/ai/insurance/document-fields')
}

export function validateDocuments(
  body: {
    documents: { source_id: string; role?: DocumentRole }[]
    reference: Record<string, unknown>
    fields?: string[]
    not_applicable?: string[]
    use_model?: boolean
  },
  options?: FollowOptions,
): Promise<DocumentValidationResult & WithWarnings> {
  return followExecution<DocumentValidationResult>(start('/ai/insurance/document-validation', body), options)
}
