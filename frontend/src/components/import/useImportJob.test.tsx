// 4.3: both import wizards follow a background import the same way.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { useImportJob } from './useImportJob'

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

type Job = { status: 'queued' | 'running' | 'succeeded' | 'failed'; result: { n: number } | null }

describe('useImportJob', () => {
  it('does nothing until there is a job to follow', async () => {
    const fetchJob = vi.fn()
    renderHook(() => useImportJob<Job>({ queryKey: ['j'], jobId: null, fetchJob, onSucceeded: vi.fn() }), { wrapper })
    await new Promise((r) => setTimeout(r, 20))
    expect(fetchJob).not.toHaveBeenCalled()
  })

  it('polls until the job succeeds, then reports the result once', async () => {
    const answers: Job[] = [
      { status: 'running', result: null },
      { status: 'succeeded', result: { n: 7 } },
    ]
    const fetchJob = vi.fn(async () => answers.shift() ?? { status: 'succeeded' as const, result: { n: 7 } })
    const onSucceeded = vi.fn()
    renderHook(
      () => useImportJob<Job>({ queryKey: ['j2'], jobId: 'job1', fetchJob, onSucceeded, pollDelay: () => 10 }),
      { wrapper },
    )
    await waitFor(() => expect(onSucceeded).toHaveBeenCalledWith({ n: 7 }))
    await new Promise((r) => setTimeout(r, 60))
    expect(onSucceeded).toHaveBeenCalledTimes(1)
    expect(fetchJob).toHaveBeenCalledTimes(2) // stopped polling once it had succeeded
  })

  it('stops polling a failed job and exposes it, without calling onSucceeded', async () => {
    const fetchJob = vi.fn(async () => ({ status: 'failed' as const, result: null }))
    const onSucceeded = vi.fn()
    const { result } = renderHook(
      () => useImportJob<Job>({ queryKey: ['j3'], jobId: 'job2', fetchJob, onSucceeded, pollDelay: () => 10 }),
      { wrapper },
    )
    await waitFor(() => expect(result.current?.status).toBe('failed'))
    await new Promise((r) => setTimeout(r, 50))
    expect(fetchJob).toHaveBeenCalledTimes(1)
    expect(onSucceeded).not.toHaveBeenCalled()
  })

  it('stops following once the result is already known', async () => {
    const fetchJob = vi.fn(async () => ({ status: 'running' as const, result: null }))
    renderHook(
      () => useImportJob<Job>({ queryKey: ['j4'], jobId: 'job3', fetchJob, onSucceeded: vi.fn(), done: true }),
      { wrapper },
    )
    await new Promise((r) => setTimeout(r, 30))
    expect(fetchJob).not.toHaveBeenCalled()
  })
})
