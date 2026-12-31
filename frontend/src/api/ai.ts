import { ApiError, apiFetch } from '@/api/client'
import type { TestCase } from '@/api/testCases'

// ADR-229: every AI feature runs in the background. Its route answers at once with an
// execution; `followExecution` polls it until it finishes and resolves with the result,
// which has the same shape the routes returned before. The five feature functions below
// keep their signatures, so the screens that call them work unchanged.

export type AIExecutionStatus =
  | 'created'
  | 'queued'
  | 'running'
  | 'waiting_for_input'
  | 'waiting_for_approval'
  | 'completed'
  | 'completed_with_warnings'
  | 'partially_completed'
  | 'failed'
  | 'cancelled'
  | 'expired'

export const ACTIVE_EXECUTION_STATUSES: ReadonlySet<AIExecutionStatus> = new Set([
  'created',
  'queued',
  'running',
])

export interface AIExecutionStep {
  seq: number
  kind: 'model_call' | 'tool_call' | 'validation' | 'retrieval' | 'rule' | string
  name: string
  status: 'succeeded' | 'failed' | 'skipped' | string
  model: string | null
  prompt_version: string | null
  prompt_tokens: number
  completion_tokens: number
  duration_ms: number
  detail: Record<string, unknown> | null
  error: string | null
  created_at: string
}

export interface AIExecution {
  id: string
  agent_key: string
  agent_name: string
  agent_version: string
  capability: string
  capability_name: string
  status: AIExecutionStatus
  progress: string | null
  project_id: string | null
  target_type: string | null
  target_id: string | null
  initiated_by: string
  initiated_by_name: string | null
  model: string | null
  error: string | null
  result: Record<string, unknown> | null
  cancel_requested: boolean
  created_at: string
  started_at: string | null
  finished_at: string | null
  reused: boolean
}

export type FeedbackRating = 'helpful' | 'not_helpful'
export type FeedbackReason = 'wrong' | 'incomplete' | 'made_up' | 'too_slow' | 'other'

/** ADR-234: the signed-in person's own rating of a finished run. */
export interface AIFeedback {
  rating: FeedbackRating
  reason: FeedbackReason | null
  comment: string | null
  updated_at: string
}

export interface AIExecutionDetail extends AIExecution {
  input: Record<string, unknown>
  steps: AIExecutionStep[]
  my_feedback?: AIFeedback | null
}

/** Warnings a finished run attached to its result (skipped suggestions, missing assessments). */
export interface WithWarnings {
  warnings?: string[]
}

export interface FollowOptions {
  onProgress?: (execution: AIExecution) => void
  signal?: AbortSignal
  /** First poll delay; later polls back off to 5 s. */
  intervalMs?: number
}

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('Aborted', 'AbortError'))
    const timer = setTimeout(resolve, ms)
    signal?.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new DOMException('Aborted', 'AbortError'))
      },
      { once: true },
    )
  })
}

const FAILED_MESSAGES: Partial<Record<AIExecutionStatus, string>> = {
  cancelled: 'The AI task was cancelled.',
  expired: 'The AI task waited too long in the queue and was not run. Please try again.',
  failed: 'The AI task failed.',
}

/** Polls an execution until it finishes. Resolves with its result (a partial result keeps
 * what was done and carries the error as a warning); rejects with an ApiError otherwise. */
export async function followExecution<T>(
  start: Promise<AIExecution> | AIExecution,
  { onProgress, signal, intervalMs = 1500 }: FollowOptions = {},
): Promise<T & WithWarnings> {
  let execution: AIExecution = await start
  onProgress?.(execution)
  let delay = intervalMs
  while (ACTIVE_EXECUTION_STATUSES.has(execution.status)) {
    await wait(delay, signal)
    execution = await getExecution(execution.id)
    onProgress?.(execution)
    delay = Math.min(Math.round(delay * 1.4), 5000)
  }
  const result = (execution.result ?? {}) as T & WithWarnings
  if (execution.status === 'completed' || execution.status === 'completed_with_warnings') return result
  if (execution.status === 'partially_completed' && execution.result) {
    const warnings = [...(result.warnings ?? [])]
    if (execution.error) warnings.unshift(`Stopped early: ${execution.error}`)
    return { ...result, warnings }
  }
  throw new ApiError(
    execution.error || FAILED_MESSAGES[execution.status] || 'The AI task did not finish.',
    `ai_${execution.status}`,
  )
}

export function getExecution(id: string): Promise<AIExecutionDetail> {
  return apiFetch<AIExecutionDetail>(`/ai/executions/${id}`)
}

export function cancelExecution(id: string): Promise<AIExecution> {
  return apiFetch<AIExecution>(`/ai/executions/${id}/cancel`, { method: 'POST' })
}

export interface ExecutionListParams {
  scope?: 'mine' | 'all'
  status?: string
  agent?: string
  page?: number
  page_size?: number
}

export function listExecutions(params: ExecutionListParams = {}): Promise<{ items: AIExecution[]; total: number }> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  const qs = query.toString()
  return apiFetch<{ items: AIExecution[]; total: number }>(`/ai/executions${qs ? `?${qs}` : ''}`)
}

export interface AICapability {
  key: string
  name: string
  description: string
  target: 'requirement' | 'test_case' | 'defect' | 'none' | string
  output: string
  permissions: string[]
  tools: string[]
  allowed: boolean
}

export interface AIAgentVersion {
  id: string
  version: string
  label: string
  content_hash: string
  created_at: string
}

export interface AIAgent {
  key: string
  name: string
  category: string
  description: string
  version: string
  version_label: string
  enabled: boolean
  pinned: boolean
  capabilities: AICapability[]
}

export interface AIAgentDetail extends AIAgent {
  purpose: string
  limitations: string[]
  instructions: string
  shared_instructions: string
  versions: AIAgentVersion[]
  pinned_version_id: string | null
}

export function listAgents(): Promise<AIAgent[]> {
  return apiFetch<AIAgent[]>('/ai/agents')
}

export function getAgent(key: string): Promise<AIAgentDetail> {
  return apiFetch<AIAgentDetail>(`/ai/agents/${key}`)
}

export function updateAgent(
  key: string,
  body: { enabled?: boolean; pinned_version_id?: string | null; unpin?: boolean },
): Promise<AIAgentDetail> {
  return apiFetch<AIAgentDetail>(`/ai/agents/${key}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export interface GenerateTestCasesResponse {
  items: TestCase[]
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export interface AIUsageSummary {
  total_requests: number
  successful_requests: number
  total_prompt_tokens: number
  total_completion_tokens: number
  total_tokens: number
}

export type ReviewSuggestionCategory = 'clarity' | 'missing_steps' | 'ambiguous_expected' | 'other'

export interface ReviewSuggestion {
  category: ReviewSuggestionCategory | string
  message: string
}

export interface ReviewTestCaseResponse {
  suggestions: ReviewSuggestion[]
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export interface ChangeImpactFinding {
  test_case_id: string
  test_case_title: string
  needs_review: boolean
  reason: string
}

export interface AnalyzeRequirementChangeResponse {
  old_version_number: number
  new_version_number: number
  findings: ChangeImpactFinding[]
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export function generateTestCases(
  requirementId: string,
  maxCases: number = 3,
  options?: FollowOptions,
): Promise<GenerateTestCasesResponse & WithWarnings> {
  const start = apiFetch<AIExecution>(`/requirements/${requirementId}/generate-test-cases`, {
    method: 'POST',
    body: JSON.stringify({ max_cases: maxCases }),
  })
  return followExecution<GenerateTestCasesResponse>(start, options)
}

export function reviewTestCase(
  testCaseId: string,
  options?: FollowOptions,
): Promise<ReviewTestCaseResponse & WithWarnings> {
  const start = apiFetch<AIExecution>(`/test-cases/${testCaseId}/ai-review`, { method: 'POST' })
  return followExecution<ReviewTestCaseResponse>(start, options)
}

export function analyzeRequirementChange(
  requirementId: string,
  options?: FollowOptions,
): Promise<AnalyzeRequirementChangeResponse & WithWarnings> {
  const start = apiFetch<AIExecution>(`/requirements/${requirementId}/analyze-change`, {
    method: 'POST',
  })
  return followExecution<AnalyzeRequirementChangeResponse>(start, options)
}

export function getAIUsageSummary(): Promise<AIUsageSummary> {
  return apiFetch<AIUsageSummary>('/ai/usage')
}

/** ADR-228: whether the local model server answers and has its model installed. */
export interface AIModelStatus {
  provider: string
  model: string
  reachable: boolean
  model_installed: boolean
  /** ADR-235: the optional fast model for simple capabilities; null when none is configured. */
  fast_model?: string | null
  fast_model_installed?: boolean | null
  /** ADR-236: external providers, in the order they are tried. */
  external?: ExternalAIStatus[]
}

export interface ExternalAIStatus {
  provider: string
  label: string
  model: string | null
  state: 'not_configured' | 'not_approved' | 'paused' | 'limit_reached' | 'ready'
  approved_tasks: string[]
  requests_left: number | null
  requests_limit: number | null
  units_left: number | null
  units_limit: number | null
  unit: string
  paused_until: string | null
  last_error: string | null
  last_error_at: string | null
  last_success_at: string | null
}

export function getAIStatus(): Promise<AIModelStatus> {
  return apiFetch<AIModelStatus>('/ai/status')
}

// Post-gap-closure pass / ADR-060: AI QA Assistant (conversational Q&A
// over this tenant's own data) and AI Defect Assistant (root-cause/fix
// suggestions) -- the two capabilities the original roadmap left
// explicitly unscheduled, now built per the user's own later approval.

export interface AssistantQueryResponse {
  answer: string
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export function queryAssistant(
  question: string,
  options?: FollowOptions,
): Promise<AssistantQueryResponse & WithWarnings> {
  const start = apiFetch<AIExecution>('/ai/assistant/query', {
    method: 'POST',
    body: JSON.stringify({ question }),
  })
  return followExecution<AssistantQueryResponse>(start, options)
}

export type RootCauseCategory =
  | 'requirements_gap'
  | 'code_defect'
  | 'design_flaw'
  | 'test_data_issue'
  | 'environment_issue'
  | 'third_party_integration'
  | 'other'

export interface RootCauseSuggestion {
  category: RootCauseCategory | string
  reasoning: string
  next_steps: string
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export function suggestDefectRootCause(
  defectId: string,
  options?: FollowOptions,
): Promise<RootCauseSuggestion & WithWarnings> {
  const start = apiFetch<AIExecution>(`/defects/${defectId}/ai-suggest-root-cause`, {
    method: 'POST',
  })
  return followExecution<RootCauseSuggestion>(start, options)
}
