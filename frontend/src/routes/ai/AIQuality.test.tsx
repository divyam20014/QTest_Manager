import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AIAnalytics } from '@/api/aiQuality'
import { AIFeedback } from '@/components/ai/AIFeedback'
import { ToastProvider } from '@/lib/toast'

import { AIHub } from './AIHub'

let permissions: string[] = []
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { user_id: 'u1', permissions } }) }))
vi.mock('@/api/ai', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/ai')>()),
  listAgents: () => Promise.resolve([]),
  getExecution: () => Promise.resolve({ id: 'e1', status: 'completed', result: {}, my_feedback: null }),
}))
vi.mock('@/api/aiCopilot', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiCopilot')>()),
  getAIDashboard: () => new Promise(() => {}),
}))

const api = vi.hoisted(() => ({
  setFeedback: vi.fn(),
  removeFeedback: vi.fn(),
  getAIAnalytics: vi.fn(),
}))
vi.mock('@/api/aiQuality', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiQuality')>()),
  ...Object.fromEntries(
    Object.keys(api).map((name) => [name, (...args: unknown[]) => api[name as keyof typeof api](...args)]),
  ),
}))

function wrap(node: ReactNode, path = '/ai') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const analytics: AIAnalytics = {
  days: 30,
  totals: { runs: 5, success_rate: 0.8, helpful: 3, not_helpful: 1, helpful_rate: 0.75 },
  capabilities: [
    {
      agent: 'qa_copilot',
      agent_name: 'QA Manager Copilot',
      capability: 'qa_status_report',
      capability_name: 'Write a status report',
      runs: 5,
      runs_by_status: { completed: 4, failed: 1 },
      success_rate: 0.8,
      with_warnings: 1,
      median_seconds: 42.4,
      p90_seconds: 66,
      model_calls_per_run: 1,
      tokens_per_run: 900,
      helpful: 3,
      not_helpful: 1,
      helpful_rate: 0.75,
      top_reasons: ['made_up'],
      drafts_kept: 0,
      drafts_discarded: 0,
      keep_rate: null,
      approvals_applied: 0,
      approvals_rejected: 0,
      apply_rate: null,
      baseline: {
        suite: 'copilot',
        agent: 'qa_copilot',
        capability: 'qa_status_report',
        agent_version: '1.1.0+abcd1234',
        model: 'qwen3:4b',
        cases: 2,
        metrics: [
          { key: 'reports_kept', label: 'Reports kept (2/2)', value: 1, unit: 'ratio', target: 1 },
          { key: 'median_seconds', label: 'Median model time', value: 47, unit: 's', target: null },
        ],
        run_at: '2026-12-28T10:00:00Z',
        note: null,
      },
    },
  ],
  versions: [
    {
      agent: 'qa_copilot',
      agent_name: 'QA Manager Copilot',
      version: '1.1.0+abcd1234',
      runs: 5,
      success_rate: 0.8,
      median_seconds: 42,
      helpful_rate: 0.75,
      ratings: 4,
      first_run_at: '2026-12-20T10:00:00Z',
      last_run_at: '2026-12-28T10:00:00Z',
    },
  ],
  baselines_without_use: [
    {
      suite: 'brd',
      agent: 'test_architect',
      capability: 'brd_to_drafts',
      agent_version: '1.1.0',
      model: 'qwen3:4b',
      cases: 5,
      metrics: [{ key: 'extraction_recall', label: 'Requirements found (20/24)', value: 0.833, unit: 'ratio', target: 0.8 }],
      run_at: '2026-12-28T10:00:00Z',
      note: null,
    },
  ],
}

beforeEach(() => {
  permissions = ['ai.agent.run']
  Object.values(api).forEach((fn) => fn.mockReset())
})

describe('AI feedback', () => {
  it('rates a result helpful, and the same button again removes the rating', async () => {
    api.setFeedback.mockResolvedValue({ rating: 'helpful', reason: null, comment: null, updated_at: 'now' })
    api.removeFeedback.mockResolvedValue(null)
    wrap(<AIFeedback executionId="e1" status="completed" initial={null} />)
    const helpful = screen.getByRole('button', { name: /^Helpful/ })
    expect(helpful).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(helpful)
    await waitFor(() => expect(helpful).toHaveAttribute('aria-pressed', 'true'))
    expect(api.setFeedback).toHaveBeenCalledWith('e1', { rating: 'helpful' })
    expect(screen.getByRole('status')).toHaveTextContent('Thanks, saved.')
    await userEvent.click(helpful)
    await waitFor(() => expect(api.removeFeedback).toHaveBeenCalledWith('e1'))
    await waitFor(() => expect(helpful).toHaveAttribute('aria-pressed', 'false'))
  })

  it('saves "not helpful" at once, then a reason and a comment', async () => {
    api.setFeedback.mockImplementation((_id: string, body: Record<string, unknown>) =>
      Promise.resolve({ reason: null, comment: null, ...body, updated_at: 'now' }),
    )
    wrap(<AIFeedback executionId="e1" status="completed_with_warnings" initial={null} />)
    await userEvent.click(screen.getByRole('button', { name: /Not helpful/ }))
    expect(api.setFeedback).toHaveBeenLastCalledWith('e1', { rating: 'not_helpful', reason: null, comment: null })
    const reasons = await screen.findByRole('group', { name: 'What was wrong?' })
    await userEvent.click(within(reasons).getByRole('button', { name: 'Made something up' }))
    await userEvent.type(screen.getByLabelText('Comment (optional)'), 'The pass rate is invented')
    await userEvent.click(screen.getByRole('button', { name: 'Save details' }))
    expect(api.setFeedback).toHaveBeenLastCalledWith('e1', {
      rating: 'not_helpful',
      reason: 'made_up',
      comment: 'The pass rate is invented',
    })
  })

  it('shows nothing for a run that has not finished', () => {
    wrap(<AIFeedback executionId="e1" status="running" initial={null} />)
    expect(screen.queryByTestId('ai-feedback')).not.toBeInTheDocument()
  })

  it('loads the existing rating when the caller has not', async () => {
    wrap(<AIFeedback executionId="e1" />)
    expect(await screen.findByRole('button', { name: /^Helpful/ })).toHaveAttribute('aria-pressed', 'false')
  })
})

describe('AI analytics tab', () => {
  it('is offered only to people who manage AI agents', async () => {
    wrap(<AIHub />)
    expect(screen.queryByRole('button', { name: 'Analytics' })).not.toBeInTheDocument()
  })

  it('shows real use beside the measured score, by agent and by version', async () => {
    permissions = ['ai.agent.run', 'ai.agent.manage']
    api.getAIAnalytics.mockResolvedValue(analytics)
    wrap(<AIHub />, '/ai?tab=analytics')
    const table = await screen.findByTestId('ai-analytics-table')
    const row = within(table).getByRole('row', { name: /Write a status report/ })
    expect(row).toHaveTextContent('80%')
    expect(row).toHaveTextContent('42s / 66s')
    expect(row).toHaveTextContent('75% helpful (4)')
    expect(row).toHaveTextContent('Mostly: made something up')
    expect(row).toHaveTextContent('Reports kept (2/2): 100%')
    expect(row).toHaveTextContent('2 cases · qwen3:4b')
    expect(screen.getByTestId('ai-analytics-totals')).toHaveTextContent('75%')
    expect(screen.getByTestId('ai-analytics-versions')).toHaveTextContent('1.1.0+abcd1234')
    expect(screen.getByText('brd to drafts')).toBeInTheDocument()
    expect(api.getAIAnalytics).toHaveBeenCalledWith(30)

    await userEvent.click(screen.getByRole('button', { name: '7 days' }))
    await waitFor(() => expect(api.getAIAnalytics).toHaveBeenCalledWith(7))
  })

  it('says so when nothing ran in the period', async () => {
    permissions = ['ai.agent.run', 'ai.agent.manage']
    api.getAIAnalytics.mockResolvedValue({ ...analytics, capabilities: [], versions: [], baselines_without_use: [] })
    wrap(<AIHub />, '/ai?tab=analytics')
    expect(await screen.findByText('No AI tasks in this period')).toBeInTheDocument()
  })
})
