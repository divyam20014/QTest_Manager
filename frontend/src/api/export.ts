import { apiFetch, downloadFile } from '@/api/client'

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed'

export interface ExportJob {
  id: string
  job_type: string
  status: JobStatus
  error: string | null
  result: { manifest: Record<string, number>; size_bytes: number } | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export function requestExport(): Promise<{ job_id: string; status: JobStatus }> {
  return apiFetch<{ job_id: string; status: JobStatus }>('/export', { method: 'POST' })
}

export function getExportJob(jobId: string): Promise<ExportJob> {
  return apiFetch<ExportJob>(`/export/jobs/${jobId}`)
}

// Binary download, not the JSON envelope apiFetch expects: apiFetchBlob keeps the timeout and ApiError
// handling, and the bytes are handed to the browser as a file.
export async function downloadExport(jobId: string): Promise<void> {
  await downloadFile(`/export/jobs/${jobId}/download`, `qtesthub-export-${jobId}.zip`)
}
