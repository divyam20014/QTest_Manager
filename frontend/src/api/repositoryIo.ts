import { apiFetch } from '@/api/client'
import type { ImportMode, PreviewIssue, PreviewRow, PreviewRowsPage, PreviewTotals } from '@/api/importExport'

// ADR-166: import and export of repository test cases.

/** How a header was recognised: its name or alias, a close spelling, or the user's choice. */
export type MappingMatch = 'exact' | 'similar' | 'manual' | null

/** What happens to a column: read into a field, added to the description, left out. */
export type MappingTreatment = 'field' | 'extra' | 'skipped' | 'ignored'

export interface MappingEntry {
  header: string
  field: string | null
  field_label: string | null
  match?: MappingMatch
  treatment?: MappingTreatment
  sheets?: string[]
}

export interface SheetInfo {
  name: string
  status: 'used' | 'skipped'
  reason: string | null
  rows: number
  header_row: number
}

/** The column-mapping choices that are not a field: keep the value in the description, or drop it. */
export const MAP_EXTRA = '__extra__'
export const MAP_SKIP = '__skip__'

export interface RepoImportPreview {
  token: string
  expires_at: string
  filename: string | null
  file_type: 'csv' | 'xlsx'
  totals: PreviewTotals
  update_candidates: number
  duplicates: number
  async_commit: boolean
  file_warnings: string[]
  unknown_columns: string[]
  ignored_columns: string[]
  mapping: MappingEntry[]
  sheets: SheetInfo[]
  /** Mandatory columns the file lacks: it can be checked but not imported until they are matched. */
  missing_columns?: string[]
  available_fields: { key: string; label: string }[]
  positions_to_create: string[]
  preview_columns: { key: string; label: string }[]
  rows: PreviewRow[]
  rows_shown: number
  issues: PreviewIssue[]
  issues_truncated: boolean
}

export interface RepoCommitSummary {
  async: false
  created: number
  updated: number
  skipped: number
  failed: number
  total_rows: number
  positions_created: number
  mode: ImportMode
  errors: { row_number: number; sheet?: string; column: string | null; message: string; kind: 'error' | 'skipped' }[]
  history_id: string
}

export interface RepoCommitQueued {
  async: true
  job_id: string
  history_id: string
  status: string
}

export interface RepoImportJob {
  id: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  error: string | null
  result: (Omit<RepoCommitSummary, 'async'> & { async: true }) | null
}

export interface ImportHistoryItem {
  id: string
  filename: string | null
  file_type: string | null
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  mode: ImportMode
  update_existing: boolean
  skip_duplicates: boolean
  total_rows: number
  created: number
  updated: number
  skipped: number
  errors: number
  error: string | null
  has_report: boolean
  user_name: string | null
  created_at: string
  finished_at: string | null
}

export interface ExportHistoryItem {
  id: string
  format: 'xlsx' | 'csv'
  scope: 'filtered' | 'selected'
  filters: Record<string, unknown>
  row_count: number
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  error: string | null
  filename: string | null
  size_bytes: number | null
  downloadable: boolean
  user_name: string | null
  created_at: string
  finished_at: string | null
  async?: boolean
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface ExportFilters {
  search?: string
  domain_id?: string
  product_id?: string
  module_id?: string
  unclassified?: boolean
  status?: string
  priority?: string
  test_type?: string
  automation_status?: string
  source?: 'global' | 'own'
  archived?: boolean
}

export function repoTemplatePath(format: 'xlsx' | 'csv'): string {
  return `/repository/import-template.${format}`
}

export function previewRepoImport(
  file: File,
  columnMap?: Record<string, string>,
): Promise<RepoImportPreview> {
  const form = new FormData()
  form.append('file', file)
  if (columnMap && Object.keys(columnMap).length > 0) form.append('column_map', JSON.stringify(columnMap))
  return apiFetch<RepoImportPreview>('/repository/import/preview', { method: 'POST', body: form })
}

export function fetchRepoPreviewRows(
  token: string,
  params: { status: 'all' | 'valid' | 'warning' | 'error' | 'issues'; offset: number; limit: number },
): Promise<PreviewRowsPage> {
  const query = new URLSearchParams({
    status: params.status,
    offset: String(params.offset),
    limit: String(params.limit),
  })
  return apiFetch<PreviewRowsPage>(`/repository/import/preview/${token}/rows?${query.toString()}`)
}

export function repoPreviewIssuesPath(token: string): string {
  return `/repository/import/preview/${token}/errors.csv`
}

export function commitRepoImport(req: {
  token: string
  mode: ImportMode
  update_existing: boolean
  skip_duplicates: boolean
}): Promise<RepoCommitSummary | RepoCommitQueued> {
  return apiFetch<RepoCommitSummary | RepoCommitQueued>('/repository/import/commit', {
    method: 'POST',
    body: JSON.stringify(req),
  })
}

export const getRepoImportJob = (jobId: string) =>
  apiFetch<RepoImportJob>(`/repository/import/status/${jobId}`)

export const listRepoImportHistory = (page = 1) =>
  apiFetch<Page<ImportHistoryItem>>(`/repository/import/history?page=${page}&page_size=10`)

export const repoImportReportPath = (historyId: string) =>
  `/repository/import/history/${historyId}/errors.csv`

export const requestRepoExport = (req: {
  format: 'xlsx' | 'csv'
  filters?: ExportFilters
  test_case_ids?: string[]
}) =>
  apiFetch<ExportHistoryItem>('/repository/export', {
    method: 'POST',
    body: JSON.stringify(req),
  })

export const getRepoExport = (id: string) => apiFetch<ExportHistoryItem>(`/repository/export/${id}`)

export const listRepoExportHistory = (page = 1) =>
  apiFetch<Page<ExportHistoryItem>>(`/repository/export/history?page=${page}&page_size=10`)

export const repoExportDownloadPath = (id: string) => `/repository/export/${id}/download`
