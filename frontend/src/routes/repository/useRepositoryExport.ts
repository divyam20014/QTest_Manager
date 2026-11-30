import { useMutation, useQueryClient } from '@tanstack/react-query'

import { ApiError, downloadFile } from '@/api/client'
import {
  getRepoExport,
  repoExportDownloadPath,
  requestRepoExport,
  type ExportFilters,
  type ExportHistoryItem,
} from '@/api/repositoryIo'
import { useToast } from '@/lib/toast'

const POLL_MS = 1500
const MAX_POLLS = 80 // about two minutes; the history tab shows it afterwards

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** Exports repository test cases and downloads the file. A small export is ready at once; a
 * large one is built by the worker, so this polls until it is. */
export function useRepositoryExport(pollMs = POLL_MS) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  return useMutation({
    mutationFn: async (req: {
      format: 'xlsx' | 'csv'
      filters?: ExportFilters
      test_case_ids?: string[]
    }): Promise<ExportHistoryItem> => {
      let item = await requestRepoExport(req)
      if (item.status !== 'succeeded') {
        show('success', 'This is a large export. It is being prepared; the download starts when it is ready.')
      }
      for (let i = 0; item.status !== 'succeeded' && i < MAX_POLLS; i++) {
        if (item.status === 'failed') throw new ApiError(item.error ?? 'The export failed', 'export_failed')
        await wait(pollMs)
        item = await getRepoExport(item.id)
      }
      if (item.status !== 'succeeded') {
        throw new ApiError('The export is still being prepared. Find it under Import / Export when it is done.', 'export_pending')
      }
      await downloadFile(repoExportDownloadPath(item.id), item.filename ?? `repository-test-cases.${item.format}`)
      return item
    },
    onSuccess: (item) => {
      void queryClient.invalidateQueries({ queryKey: ['repo-export-history'] })
      show('success', `Exported ${item.row_count} test case${item.row_count === 1 ? '' : 's'}`)
    },
    onError: (err) => {
      void queryClient.invalidateQueries({ queryKey: ['repo-export-history'] })
      show('error', err instanceof ApiError ? err.message : 'The export failed')
    },
  })
}
