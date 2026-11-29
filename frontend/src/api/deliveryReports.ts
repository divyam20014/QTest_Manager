// Phase 7 (ADR-159): metric definitions, role presets and the sprint, release and fix-and-retest reports.
import { apiFetch } from '@/api/client'
import type { ReleaseReadiness } from '@/api/releaseMgmt'

export interface MetricDefinition {
  key: string
  name: string
  formula: string
  shown_in: string
}

export interface PresetWidget {
  widget_type: string
  size: 'S' | 'M' | 'L'
}

export type PresetKey = 'management' | 'project' | 'qa'

export interface DashboardPreset {
  label: string
  description: string
  organization: PresetWidget[]
  project: PresetWidget[]
}

export interface Amount {
  count: number
  hours: string
}

export interface SprintFigures {
  sprint_id: string
  name: string
  state: 'planned' | 'active' | 'closed'
  start_date: string
  end_date: string
  planned: Amount
  added: Amount
  removed: Amount
  done: Amount
  not_done: Amount
}

export interface SprintReport extends SprintFigures {
  /** Approximate: by each task's completion date. */
  done_by_day: { date: string; hours: string; count: number }[]
}

export interface SprintVelocity {
  project_id: string
  active: SprintReport | null
  closed: SprintFigures[]
  average_done_hours: string | null
}

export interface ReleaseFocus {
  project_id: string
  release: { id: string; name: string; release_date: string | null; readiness: ReleaseReadiness } | null
}

export interface FixLoop {
  project_id: string
  verified_fixes: number
  average_days: number | null
  median_days: number | null
  fixed_defects: number
  reopened_defects: number
  reopen_rate: number | null
  open_defects: number
  queue_total: number
  queue: { id: string; display_id: string | null; title: string; status: string; days_waiting: number }[]
}

export const listMetrics = (): Promise<MetricDefinition[]> => apiFetch<MetricDefinition[]>('/metrics')

export const listDashboardPresets = (): Promise<Record<PresetKey, DashboardPreset>> =>
  apiFetch<Record<PresetKey, DashboardPreset>>('/dashboard-presets')

export const fetchSprintVelocity = (projectId: string, count = 6): Promise<SprintVelocity> =>
  apiFetch<SprintVelocity>(`/projects/${projectId}/reports/sprints?count=${count}`)

export const fetchReleaseFocus = (projectId: string): Promise<ReleaseFocus> =>
  apiFetch<ReleaseFocus>(`/projects/${projectId}/reports/release-focus`)

export const fetchSprintReport = (sprintId: string): Promise<SprintReport> => apiFetch<SprintReport>(`/sprints/${sprintId}/report`)

export const fetchFixLoop = (projectId: string): Promise<FixLoop> => apiFetch<FixLoop>(`/projects/${projectId}/reports/fix-loop`)
