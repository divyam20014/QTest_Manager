// Phase 6 (ADR-158): allocations, work logs and workload. Mirrors app/schemas/resource.py.
import { apiFetch } from '@/api/client'

export interface OverAllocation {
  week_start: string
  allocated_hours: string
  capacity_hours: string
}

export interface Allocation {
  id: string
  project_id: string
  user_id: string
  user_name: string | null
  hours_per_week: string
  start_date: string
  end_date: string
  warnings: OverAllocation[]
}

export interface WorkLog {
  id: string
  project_id: string
  task_id: string
  task_display_id: string | null
  task_title: string | null
  user_id: string
  user_name: string | null
  work_date: string
  hours: string
  note: string | null
  created_at: string
}

export interface TaskTime {
  task_id: string
  total_hours: string
  estimate_hours: string | null
  entries: WorkLog[]
  /** True when the entries shown are only the person's own. */
  entries_hidden: boolean
}

export interface Workload {
  project_id: string
  week_starts: string[]
  rows: {
    user_id: string
    user_name: string | null
    capacity_hours: string
    weeks: { week_start: string; allocated_hours: string; logged_hours: string }[]
  }[]
  own_only: boolean
}

export const listAllocations = (projectId: string): Promise<Allocation[]> => apiFetch<Allocation[]>(`/projects/${projectId}/allocations`)

export const createAllocation = (
  projectId: string,
  req: { user_id: string; hours_per_week: number; start_date: string; end_date: string },
): Promise<Allocation> => apiFetch<Allocation>(`/projects/${projectId}/allocations`, { method: 'POST', body: JSON.stringify(req) })

export const deleteAllocation = (id: string): Promise<{ deleted: boolean }> =>
  apiFetch<{ deleted: boolean }>(`/allocations/${id}`, { method: 'DELETE' })

export const getTaskTime = (taskId: string): Promise<TaskTime> => apiFetch<TaskTime>(`/tasks/${taskId}/time`)

export const addWorkLog = (taskId: string, req: { work_date: string; hours: number; note?: string | null }): Promise<WorkLog> =>
  apiFetch<WorkLog>(`/tasks/${taskId}/work-logs`, { method: 'POST', body: JSON.stringify(req) })

export const deleteWorkLog = (id: string): Promise<{ deleted: boolean }> => apiFetch<{ deleted: boolean }>(`/work-logs/${id}`, { method: 'DELETE' })

export const getWorkload = (projectId: string, start: string, weeks: number): Promise<Workload> =>
  apiFetch<Workload>(`/projects/${projectId}/workload?start=${start}&weeks=${weeks}`)
