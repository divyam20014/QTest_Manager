import type { DefectListFilters } from '@/api/defects'
import { parseList } from '@/lib/defectWorkflow'

export const PAGE_SIZE = 50
export const DEFAULT_SORT = '-created_at'

// ADR-096 / ADR-119: the URL filters a saved view can hold, and the all-cleared state applying one starts from.
export const DEFECT_VIEW_KEYS = [
  'search',
  'projectId',
  'status',
  'severity',
  'priority',
  'assigneeId',
  'reportedBy',
  'moduleId',
  'taskId',
  'labels',
  'testCaseId',
  'createdFrom',
  'createdTo',
  'fixVersion',
  'environment',
  'resolution',
] as const
export const VIEW_RESET = Object.fromEntries(DEFECT_VIEW_KEYS.map((k) => [k, ''])) as Record<string, string>

export const filterDefaults = {
  search: '',
  projectId: '',
  status: '',
  severity: '',
  priority: '',
  assigneeId: '',
  reportedBy: '',
  moduleId: '',
  taskId: '',
  labels: '',
  testCaseId: '',
  createdFrom: '',
  createdTo: '',
  fixVersion: '',
  environment: '',
  resolution: '',
  view: '',
  sort: DEFAULT_SORT,
  page: '1',
}

export function toDay(value: string, end: boolean): string | undefined {
  if (!value) return undefined
  return end ? new Date(`${value}T23:59:59`).toISOString() : new Date(value).toISOString()
}

/**
 * The filters every defect query shares, from the URL values. The status counts leave `status` out
 * (they feed the status tabs), so the caller adds it for the list itself.
 */
export function buildDefectScope(v: typeof filterDefaults, search: string): DefectListFilters {
  return {
    search: search || undefined,
    project_id: v.projectId || undefined,
    severity: parseList(v.severity),
    priority: parseList(v.priority),
    labels: parseList(v.labels),
    assignee_id: v.assigneeId || undefined,
    reported_by: v.reportedBy || undefined,
    module_id: v.moduleId || undefined,
    task_id: v.taskId || undefined,
    test_case_id: v.testCaseId || undefined,
    created_from: toDay(v.createdFrom, false),
    created_to: toDay(v.createdTo, true),
    fix_version: v.fixVersion || undefined,
    environment: v.environment || undefined,
    resolution: v.resolution || undefined,
  }
}
