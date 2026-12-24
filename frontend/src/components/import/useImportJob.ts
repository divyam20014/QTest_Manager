import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import { nextPollDelay } from '@/lib/importExport'

/**
 * 4.3: follows a background import until it ends. Both import wizards (the project one and the Test
 * Library one) queue large files as a job; this polls it, stops once it has succeeded or failed, and
 * reports a successful result exactly once. Pass `done` once the result is already known.
 */
export function useImportJob<TJob extends { status: string; result?: unknown }>({
  queryKey,
  jobId,
  fetchJob,
  onSucceeded,
  done = false,
  pollDelay = nextPollDelay,
}: {
  queryKey: readonly unknown[]
  jobId: string | null
  fetchJob: (jobId: string) => Promise<TJob>
  onSucceeded: (result: NonNullable<TJob['result']>) => void
  done?: boolean
  /** Milliseconds before the next check, given how many checks have been made. */
  pollDelay?: (attempt: number) => number
}): TJob | undefined {
  const query = useQuery({
    queryKey: [...queryKey, jobId],
    queryFn: () => fetchJob(jobId as string),
    enabled: !!jobId && !done,
    refetchInterval: (q) => {
      const status = q.state.data?.status
      return status === 'succeeded' || status === 'failed' ? false : pollDelay(q.state.dataUpdateCount)
    },
  })
  const job = query.data
  const reported = useRef<string | null>(null)
  useEffect(() => {
    if (job?.status === 'succeeded' && job.result && !done && reported.current !== jobId) {
      reported.current = jobId
      onSucceeded(job.result as NonNullable<TJob['result']>)
    }
    // Only the status change matters; the callback is read fresh when it fires.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.status])
  return job
}
