import type { AIFeedback, FeedbackRating, FeedbackReason } from '@/api/ai'
import { apiFetch } from '@/api/client'

// ADR-234: feedback on AI results, AI analytics and evaluation baselines.

export const FEEDBACK_REASONS: { value: FeedbackReason; label: string }[] = [
  { value: 'wrong', label: 'Wrong' },
  { value: 'incomplete', label: 'Incomplete' },
  { value: 'made_up', label: 'Made something up' },
  { value: 'too_slow', label: 'Too slow' },
  { value: 'other', label: 'Other' },
]

export interface FeedbackInput {
  rating: FeedbackRating
  reason?: FeedbackReason | null
  comment?: string | null
}

export function setFeedback(executionId: string, body: FeedbackInput): Promise<AIFeedback> {
  return apiFetch<AIFeedback>(`/ai/executions/${executionId}/feedback`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function removeFeedback(executionId: string): Promise<null> {
  return apiFetch<null>(`/ai/executions/${executionId}/feedback`, { method: 'DELETE' })
}

export interface BaselineMetric {
  key: string
  label: string
  value: number | null
  unit: string
  target: number | null
}

export interface AnalyticsBaseline {
  suite: string
  agent: string
  capability: string
  agent_version: string | null
  model: string
  cases: number
  metrics: BaselineMetric[]
  run_at: string
  note: string | null
}

export interface AnalyticsCapabilityRow {
  agent: string
  agent_name: string
  capability: string
  capability_name: string
  runs: number
  runs_by_status: Record<string, number>
  success_rate: number | null
  with_warnings: number
  median_seconds: number | null
  p90_seconds: number | null
  model_calls_per_run: number | null
  tokens_per_run: number | null
  helpful: number
  not_helpful: number
  helpful_rate: number | null
  top_reasons: FeedbackReason[]
  drafts_kept: number
  drafts_discarded: number
  keep_rate: number | null
  approvals_applied: number
  approvals_rejected: number
  apply_rate: number | null
  baseline: AnalyticsBaseline | null
}

export interface AnalyticsVersionRow {
  agent: string
  agent_name: string
  version: string
  runs: number
  success_rate: number | null
  median_seconds: number | null
  helpful_rate: number | null
  ratings: number
  first_run_at: string
  last_run_at: string
}

export interface AIAnalytics {
  days: number
  totals: {
    runs: number
    success_rate: number | null
    helpful: number
    not_helpful: number
    helpful_rate: number | null
  }
  capabilities: AnalyticsCapabilityRow[]
  versions: AnalyticsVersionRow[]
  baselines_without_use: AnalyticsBaseline[]
}

export function getAIAnalytics(days: 7 | 30 | 90): Promise<AIAnalytics> {
  return apiFetch<AIAnalytics>(`/ai/analytics?days=${days}`)
}
