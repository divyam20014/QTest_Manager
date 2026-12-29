import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AIExecution } from '@/api/ai'

const apiFetch = vi.fn()
vi.mock('@/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/client')>()),
  apiFetch: (...args: unknown[]) => apiFetch(...args),
}))

const { followExecution, reviewTestCase } = await import('@/api/ai')
const { ApiError } = await import('@/api/client')

function execution(overrides: Partial<AIExecution>): AIExecution {
  return {
    id: 'e1',
    agent_key: 'test_architect',
    agent_name: 'AI Test Architect',
    agent_version: '1.0.0+abc',
    capability: 'review_test_case',
    capability_name: 'Review a test case',
    status: 'queued',
    progress: null,
    project_id: 'p1',
    target_type: 'test_case',
    target_id: 't1',
    initiated_by: 'u1',
    initiated_by_name: 'Ann',
    model: 'qwen3:4b',
    error: null,
    result: null,
    cancel_requested: false,
    created_at: '2026-12-27T10:00:00Z',
    started_at: null,
    finished_at: null,
    reused: false,
    ...overrides,
  }
}

beforeEach(() => apiFetch.mockReset())

describe('followExecution (ADR-229)', () => {
  it('polls until the run finishes and resolves with its result, reporting progress', async () => {
    apiFetch
      .mockResolvedValueOnce(execution({ status: 'running', progress: 'Reviewing the test case' }))
      .mockResolvedValueOnce(execution({ status: 'completed', result: { suggestions: [], total_tokens: 20 } }))
    const progress: (string | null)[] = []
    const result = await followExecution<{ suggestions: unknown[] }>(execution({ status: 'queued' }), {
      intervalMs: 1,
      onProgress: (e) => progress.push(e.progress),
    })
    expect(result.suggestions).toEqual([])
    expect(apiFetch).toHaveBeenCalledWith('/ai/executions/e1')
    expect(progress).toContain('Reviewing the test case')
  })

  it('keeps a partial result and turns the error into a warning', async () => {
    const partial = execution({
      status: 'partially_completed',
      error: 'simulated link failure',
      result: { items: [{ id: 'c1' }], warnings: ['Skipped suggestion 2'] },
    })
    const result = await followExecution<{ items: unknown[] }>(partial)
    expect(result.items).toHaveLength(1)
    expect(result.warnings).toEqual(['Stopped early: simulated link failure', 'Skipped suggestion 2'])
  })

  it.each([
    ['failed', 'The local AI model did not answer within 300 seconds', 'The local AI model did not answer within 300 seconds'],
    ['cancelled', null, 'The AI task was cancelled.'],
    ['expired', null, 'The AI task waited too long in the queue and was not run. Please try again.'],
  ] as const)('rejects a %s run with an ApiError', async (status, error, message) => {
    const promise = followExecution(execution({ status, error }))
    await expect(promise).rejects.toBeInstanceOf(ApiError)
    await expect(followExecution(execution({ status, error }))).rejects.toThrow(message)
  })

  it('stops polling when aborted', async () => {
    const controller = new AbortController()
    const promise = followExecution(execution({ status: 'running' }), { intervalMs: 50, signal: controller.signal })
    controller.abort()
    await expect(promise).rejects.toThrow('Aborted')
    expect(apiFetch).not.toHaveBeenCalled()
  })

  it('the feature functions start the run and follow it', async () => {
    apiFetch
      .mockResolvedValueOnce(execution({ status: 'queued' }))
      .mockResolvedValueOnce(execution({ status: 'completed', result: { suggestions: [{ category: 'clarity', message: 'm' }] } }))
    const result = await reviewTestCase('t1', { intervalMs: 1 })
    expect(apiFetch.mock.calls[0][0]).toBe('/test-cases/t1/ai-review')
    expect(result.suggestions[0].category).toBe('clarity')
  })
})
