import { apiFetch, downloadFile } from '@/api/client'

// ADR-230: the AI knowledge base (documents agents may cite) and insurance rules (the
// deterministic rule engine). Neither calls the AI model.

export type DocType =
  | 'brd'
  | 'policy_wording'
  | 'product_note'
  | 'rate_card'
  | 'regulation'
  | 'process'
  | 'other'
  // ADR-232: documents to validate. Evidence, not knowledge: never approved, never searched.
  | 'quotation'
  | 'proposal'
  | 'policy_schedule'
  | 'invoice'
  | 'endorsement'
  | 'cancellation'
export type SourceStatus = 'draft' | 'approved' | 'superseded' | 'retired'
export type ExtractionStatus = 'pending' | 'processing' | 'extracted' | 'partial' | 'failed'

export const DOC_TYPE_LABEL: Record<DocType, string> = {
  brd: 'Business requirements',
  policy_wording: 'Policy wording',
  product_note: 'Product note',
  rate_card: 'Rate card',
  regulation: 'Regulation',
  process: 'Process',
  other: 'Other',
  quotation: 'Quotation (to validate)',
  proposal: 'Proposal (to validate)',
  policy_schedule: 'Policy schedule (to validate)',
  invoice: 'Invoice (to validate)',
  endorsement: 'Endorsement (to validate)',
  cancellation: 'Cancellation (to validate)',
}

export const VALIDATION_DOC_TYPES: DocType[] = ['quotation', 'proposal', 'policy_schedule', 'invoice', 'endorsement', 'cancellation']

export interface KnowledgeSource {
  id: string
  project_id: string | null
  project_name: string | null
  title: string
  doc_type: DocType
  version_label: string | null
  effective_from: string | null
  effective_to: string | null
  status: SourceStatus
  supersedes_id: string | null
  superseded_by_id: string | null
  file_name: string
  mime_type: string
  size_bytes: number
  extraction_status: ExtractionStatus
  extraction_error: string | null
  page_count: number | null
  unreadable_pages: number[]
  chunk_count: number
  char_count: number
  uploaded_by: string
  uploaded_by_name: string | null
  approved_by: string | null
  approved_by_name: string | null
  approved_at: string | null
  retired_at: string | null
  created_at: string
  updated_at: string
  can_approve: boolean
}

export interface KnowledgeChunk {
  id: string
  seq: number
  page: number | null
  section: string | null
  text: string
  char_count: number
}

export interface KnowledgeSourceDetail extends KnowledgeSource {
  chunks: KnowledgeChunk[]
  chunks_total: number
}

export interface Citation {
  source_id: string
  title: string
  version_label: string | null
  doc_type: DocType
  page: number | null
  section: string | null
  chunk_id: string
}

export interface KnowledgeHit {
  citation: Citation
  text: string
  rank: number
}

export interface SourceListParams {
  status?: SourceStatus | ''
  doc_type?: DocType | ''
  project_id?: string
  scope?: 'tenant'
  search?: string
  page?: number
  page_size?: number
}

function query(params: Record<string, string | number | undefined>): string {
  const q = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') q.set(key, String(value))
  }
  const text = q.toString()
  return text ? `?${text}` : ''
}

export function listSources(params: SourceListParams = {}): Promise<{ items: KnowledgeSource[]; total: number }> {
  return apiFetch(`/ai/knowledge/sources${query({ ...params })}`)
}

export function getSource(id: string, offset = 0): Promise<KnowledgeSourceDetail> {
  return apiFetch(`/ai/knowledge/sources/${id}${query({ offset: offset || undefined })}`)
}

export interface SourceUpload {
  file: File
  doc_type?: DocType
  title?: string
  version_label?: string
  effective_from?: string
  effective_to?: string
  project_id?: string
}

function form(upload: SourceUpload): FormData {
  const data = new FormData()
  data.append('file', upload.file)
  for (const key of ['doc_type', 'title', 'version_label', 'effective_from', 'effective_to', 'project_id'] as const) {
    const value = upload[key]
    if (value) data.append(key, value)
  }
  return data
}

export function uploadSource(upload: SourceUpload): Promise<KnowledgeSource> {
  return apiFetch('/ai/knowledge/sources', { method: 'POST', body: form(upload) })
}

export function uploadNewVersion(id: string, upload: SourceUpload): Promise<KnowledgeSource> {
  return apiFetch(`/ai/knowledge/sources/${id}/versions`, { method: 'POST', body: form(upload) })
}

export function updateSource(
  id: string,
  body: Partial<Pick<KnowledgeSource, 'title' | 'doc_type' | 'version_label' | 'effective_from' | 'effective_to'>>,
): Promise<KnowledgeSource> {
  return apiFetch(`/ai/knowledge/sources/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export function deleteSource(id: string): Promise<null> {
  return apiFetch(`/ai/knowledge/sources/${id}`, { method: 'DELETE' })
}

export function sourceAction(id: string, action: 'approve' | 'retire' | 'reextract'): Promise<KnowledgeSource> {
  return apiFetch(`/ai/knowledge/sources/${id}/${action}`, { method: 'POST' })
}

export function downloadSource(source: Pick<KnowledgeSource, 'id' | 'file_name'>): Promise<void> {
  return downloadFile(`/ai/knowledge/sources/${source.id}/file`, source.file_name)
}

export function searchKnowledge(q: string, params: { project_id?: string; limit?: number } = {}): Promise<KnowledgeHit[]> {
  return apiFetch(`/ai/knowledge/search${query({ q, ...params })}`)
}

// --- insurance rules ----------------------------------------------------------------------

export type RuleCategory = 'eligibility' | 'underwriting' | 'premium' | 'discount' | 'documentation' | 'claims' | 'other'
export type RuleVersionStatus = 'draft' | 'pending_approval' | 'approved' | 'rejected' | 'retired'
export type OutcomeOnFail = 'fail' | 'refer' | 'warn'
export type RuleResult = 'pass' | 'fail' | 'refer' | 'warn' | 'not_applicable' | 'incomplete' | 'no_approved_version'
// A condition tree: {all: [...]}, {any: [...]}, {not: ...} or {fact, op, value}.
export type Condition = Record<string, unknown>

export const RULE_CATEGORY_LABEL: Record<RuleCategory, string> = {
  eligibility: 'Eligibility',
  underwriting: 'Underwriting',
  premium: 'Premium',
  discount: 'Discount',
  documentation: 'Documentation',
  claims: 'Claims',
  other: 'Other',
}

export interface InsuranceRule {
  id: string
  key: string
  name: string
  category: RuleCategory
  description: string | null
  created_at: string
  updated_at: string
  current_version: number | null
  current_effective_to: string | null
  open_version: number | null
  open_status: RuleVersionStatus | null
  versions_count: number
}

export interface RuleVersion {
  id: string
  rule_id: string
  version: number
  status: RuleVersionStatus
  applicability: Condition | null
  requirement: Condition
  applicability_text: string | null
  requirement_text: string
  facts: string[]
  outcome_on_fail: OutcomeOnFail
  message: string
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

export interface InsuranceRuleDetail extends InsuranceRule {
  versions: RuleVersion[]
}

export interface RuleVersionDraft {
  applicability: Condition | null
  requirement: Condition
  outcome_on_fail: OutcomeOnFail
  message: string
  effective_from: string
  effective_to?: string | null
  knowledge_source_id?: string | null
  source_page?: number | null
  change_note?: string | null
}

export interface ConditionCheck {
  valid: boolean
  error: string | null
  path: string | null
  text: string | null
  facts: string[]
}

export interface RuleResultItem {
  rule_key: string
  rule_name: string
  category: RuleCategory
  version: number | null
  result: RuleResult
  message: string | null
  missing_facts: string[]
  invalid_facts: string[]
  citation: { knowledge_source_id: string; title: string | null; page: number | null } | null
  trace: Record<string, unknown>
}

export interface EvaluateResult {
  as_of: string
  results: RuleResultItem[]
  summary: Partial<Record<RuleResult, number>>
}

export interface SuggestedFact {
  name: string
  type: string
  description: string
}

export function listRules(params: { category?: string; search?: string; awaiting_approval?: boolean } = {}): Promise<InsuranceRule[]> {
  return apiFetch(
    `/ai/rules${query({ ...params, awaiting_approval: params.awaiting_approval ? 'true' : undefined })}`,
  )
}

export function getRule(id: string): Promise<InsuranceRuleDetail> {
  return apiFetch(`/ai/rules/${id}`)
}

export function createRule(body: { key: string; name: string; category: RuleCategory; description?: string }): Promise<InsuranceRuleDetail> {
  return apiFetch('/ai/rules', { method: 'POST', body: JSON.stringify(body) })
}

export function createRuleVersion(ruleId: string, body: RuleVersionDraft): Promise<RuleVersion> {
  return apiFetch(`/ai/rules/${ruleId}/versions`, { method: 'POST', body: JSON.stringify(body) })
}

export function updateRuleVersion(ruleId: string, versionId: string, body: RuleVersionDraft): Promise<RuleVersion> {
  return apiFetch(`/ai/rules/${ruleId}/versions/${versionId}`, { method: 'PUT', body: JSON.stringify(body) })
}

export function deleteRuleVersion(ruleId: string, versionId: string): Promise<null> {
  return apiFetch(`/ai/rules/${ruleId}/versions/${versionId}`, { method: 'DELETE' })
}

export function ruleVersionAction(
  ruleId: string,
  versionId: string,
  action: 'submit' | 'approve' | 'reject' | 'retire',
  note?: string,
): Promise<RuleVersion> {
  return apiFetch(`/ai/rules/${ruleId}/versions/${versionId}/${action}`, {
    method: 'POST',
    body: action === 'submit' ? undefined : JSON.stringify({ note: note || null }),
  })
}

export function tryRuleVersion(ruleId: string, versionId: string, facts: Record<string, unknown>): Promise<RuleResultItem> {
  return apiFetch(`/ai/rules/${ruleId}/versions/${versionId}/test`, { method: 'POST', body: JSON.stringify({ facts }) })
}

export function checkCondition(condition: unknown): Promise<ConditionCheck> {
  return apiFetch('/ai/rules/check-condition', { method: 'POST', body: JSON.stringify({ condition }) })
}

export function evaluateRules(body: { facts: Record<string, unknown>; as_of?: string; category?: string }): Promise<EvaluateResult> {
  return apiFetch('/ai/rules/evaluate', { method: 'POST', body: JSON.stringify(body) })
}

export function listSuggestedFacts(): Promise<SuggestedFact[]> {
  return apiFetch('/ai/rules/facts')
}
