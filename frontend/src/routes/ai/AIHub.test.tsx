import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AIAgent, AIAgentDetail, AIExecution, AIExecutionDetail } from '@/api/ai'
import { ToastProvider } from '@/lib/toast'

import { AIHub } from './AIHub'

let permissions: string[] = ['ai.agent.run']
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { user_id: 'u1', permissions } }) }))

const listAgents = vi.fn()
const getAgent = vi.fn()
const updateAgent = vi.fn()
const listExecutions = vi.fn()
const getExecution = vi.fn()
const cancelExecution = vi.fn()
vi.mock('@/api/ai', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/ai')>()),
  listAgents: () => listAgents(),
  getAgent: (key: string) => getAgent(key),
  updateAgent: (...args: unknown[]) => updateAgent(...args),
  listExecutions: (...args: unknown[]) => listExecutions(...args),
  getExecution: (id: string) => getExecution(id),
  cancelExecution: (id: string) => cancelExecution(id),
}))

const architect: AIAgent = {
  key: 'test_architect',
  name: 'AI Test Architect',
  category: 'test_design',
  description: 'Designs and reviews test cases from your requirements.',
  version: '1.0.0',
  version_label: '1.0.0+abcd1234',
  enabled: true,
  pinned: false,
  capabilities: [
    { key: 'generate_test_cases', name: 'Generate test cases', description: 'd', target: 'requirement', output: 'Draft test cases', permissions: [], tools: [], allowed: false },
    { key: 'review_test_case', name: 'Review a test case', description: 'd', target: 'test_case', output: 'Suggestions', permissions: [], tools: [], allowed: true },
  ],
}
const copilot: AIAgent = {
  ...architect,
  key: 'qa_copilot',
  name: 'QA Manager Copilot',
  category: 'management',
  description: 'Answers questions about your QA data.',
  capabilities: [{ ...architect.capabilities[1], key: 'assistant_query', name: 'Ask a question', target: 'none' }],
}
const detail: AIAgentDetail = {
  ...architect,
  purpose: 'Turns requirements into draft test cases.',
  limitations: ['Generated test cases are drafts.'],
  instructions: 'i',
  shared_instructions: 's',
  versions: [{ id: 'v1', version: '1.0.0', label: '1.0.0+abcd1234', content_hash: 'abcd', created_at: '2026-12-27T00:00:00Z' }],
  pinned_version_id: null,
}
const run: AIExecution = {
  id: 'e1',
  agent_key: 'test_architect',
  agent_name: 'AI Test Architect',
  agent_version: '1.0.0+abcd1234',
  capability: 'review_test_case',
  capability_name: 'Review a test case',
  status: 'running',
  progress: 'Reviewing the test case',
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
  started_at: '2026-12-27T10:00:01Z',
  finished_at: null,
  reused: false,
}
const runDetail: AIExecutionDetail = {
  ...run,
  input: {},
  steps: [
    { seq: 1, kind: 'tool_call', name: 'read_test_case', status: 'succeeded', model: null, prompt_version: null, prompt_tokens: 0, completion_tokens: 0, duration_ms: 12, detail: null, error: null, created_at: run.created_at },
    { seq: 2, kind: 'model_call', name: 'review_test_case', status: 'failed', model: 'qwen3:4b', prompt_version: 'p', prompt_tokens: 0, completion_tokens: 0, duration_ms: 3000, detail: null, error: 'timed out', created_at: run.created_at },
  ],
}

function setup(path = '/ai') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <AIHub />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  permissions = ['ai.agent.run']
  for (const fn of [listAgents, getAgent, updateAgent, listExecutions, getExecution, cancelExecution]) fn.mockReset()
  listAgents.mockResolvedValue([architect, copilot])
  getAgent.mockResolvedValue(detail)
  listExecutions.mockResolvedValue({ items: [run], total: 1 })
  getExecution.mockResolvedValue(runDetail)
  cancelExecution.mockResolvedValue({ ...run, cancel_requested: true })
})

describe('AI page (ADR-229)', () => {
  it('has a section per kind of work, and old tab links still open their view (ADR-240)', async () => {
    permissions = ['ai.agent.run', 'ai.agent.manage']
    setup('/ai?tab=tasks')
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Agents', 'Activity'])
    expect(screen.getByRole('tab', { name: 'Activity' })).toHaveAttribute('aria-selected', 'true')
    const views = screen.getByRole('group', { name: 'Activity sections' })
    expect(within(views).getAllByRole('button').map((b) => b.textContent)).toEqual(['Reviews', 'Reports', 'Tasks'])
    expect(within(views).getByRole('button', { name: 'Tasks' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('tab', { name: 'Agents' }))
    expect(await screen.findByTestId('ai-agent-list')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Analytics' })).toBeInTheDocument()
  })

  it('shows no switch for a section with one view, and falls back to the agents for a link you may not open', async () => {
    setup('/ai?tab=analytics')
    expect(await screen.findByTestId('ai-agent-list')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Agents sections' })).not.toBeInTheDocument()
  })

  it('lists the agents with what each can do, and filters them', async () => {
    setup()
    const list = await screen.findByTestId('ai-agent-list')
    expect(within(list).getByText('AI Test Architect')).toBeInTheDocument()
    expect(within(list).getByText('QA Manager Copilot')).toBeInTheDocument()
    expect(within(list).getByText('Not available to you')).toBeInTheDocument()

    await userEvent.type(screen.getByLabelText('Search agents'), 'copilot')
    expect(screen.queryByText('AI Test Architect')).not.toBeInTheDocument()
    expect(screen.getByText('QA Manager Copilot')).toBeInTheDocument()
  })

  it('shows an agent’s details; only managers get the switch', async () => {
    setup()
    await userEvent.click(await screen.findByRole('button', { name: 'Details for AI Test Architect' }))
    expect(await screen.findByText('Turns requirements into draft test cases.')).toBeInTheDocument()
    expect(screen.getByText('Generated test cases are drafts.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Switch off for the organization' })).not.toBeInTheDocument()
  })

  it('lets an agent manager switch an agent off', async () => {
    permissions = ['ai.agent.run', 'ai.agent.manage']
    updateAgent.mockResolvedValue({ ...detail, enabled: false })
    setup()
    await userEvent.click(await screen.findByRole('button', { name: 'Details for AI Test Architect' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Switch off for the organization' }))
    expect(updateAgent).toHaveBeenCalledWith('test_architect', { enabled: false })
  })

  it('lists tasks with live progress and opens one with its steps and a cancel button', async () => {
    setup('/ai?tab=tasks')
    const table = await screen.findByTestId('ai-task-table')
    expect(within(table).getByText('Reviewing the test case')).toBeInTheDocument()
    expect(within(table).getByText('Running')).toBeInTheDocument()
    expect(listExecutions).toHaveBeenCalledWith({ scope: 'mine', status: undefined, page: 1, page_size: 25 })
    expect(screen.queryByLabelText('Whose tasks')).not.toBeInTheDocument()

    await userEvent.click(within(table).getByRole('button', { name: 'Review a test case' }))
    expect(await screen.findByText('Tool: read_test_case')).toBeInTheDocument()
    expect(screen.getByText('timed out')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Cancel task' }))
    expect(cancelExecution).toHaveBeenCalledWith('e1')
  })

  it('explains where tasks come from when there are none', async () => {
    listExecutions.mockResolvedValue({ items: [], total: 0 })
    setup('/ai?tab=tasks')
    expect(await screen.findByText('No AI tasks yet')).toBeInTheDocument()
  })
})
