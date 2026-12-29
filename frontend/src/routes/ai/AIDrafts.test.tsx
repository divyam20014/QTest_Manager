import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { DraftBatch, DraftBatchDetail, DraftRecord } from '@/api/aiDrafts'
import type { KnowledgeSource, KnowledgeSourceDetail } from '@/api/aiKnowledge'
import { ToastProvider } from '@/lib/toast'

import { AIHub } from './AIHub'

let permissions: string[] = []
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { user_id: 'u1', permissions } }) }))
vi.mock('@/api/ai', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/ai')>()),
  listAgents: () => Promise.resolve([]),
}))
vi.mock('@/api/projects', () => ({ listProjects: () => Promise.resolve({ items: [{ id: 'p1', name: 'Motor Claims' }], total: 1 }) }))

const api = vi.hoisted(() => ({
  listReviews: vi.fn(),
  getReview: vi.fn(),
  decideDrafts: vi.fn(),
  startBrdWorkflow: vi.fn(),
  askDomainExpert: vi.fn(),
  listSources: vi.fn(),
  getSource: vi.fn(),
  submitForReview: vi.fn(),
}))
vi.mock('@/api/aiDrafts', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiDrafts')>()),
  listReviews: (...a: unknown[]) => api.listReviews(...a),
  getReview: (...a: unknown[]) => api.getReview(...a),
  decideDrafts: (...a: unknown[]) => api.decideDrafts(...a),
  startBrdWorkflow: (...a: unknown[]) => api.startBrdWorkflow(...a),
  askDomainExpert: (...a: unknown[]) => api.askDomainExpert(...a),
}))
vi.mock('@/api/aiKnowledge', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiKnowledge')>()),
  listSources: (...a: unknown[]) => api.listSources(...a),
  getSource: (...a: unknown[]) => api.getSource(...a),
}))
vi.mock('@/api/testCases', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testCases')>()),
  submitForReview: (...a: unknown[]) => api.submitForReview(...a),
}))

const batch: DraftBatch = {
  execution_id: 'e1',
  agent_key: 'test_architect',
  capability: 'brd_to_drafts',
  status: 'completed',
  project_id: 'p1',
  project_name: 'Motor Claims',
  source_title: 'Renewal BRD',
  started_by_name: 'Lee Lead',
  created_at: '2026-12-28T10:00:00Z',
  finished_at: '2026-12-28T10:40:00Z',
  counts: { requirements: 1, test_cases: 2, pending: 2, kept: 1, discarded: 0 },
}

function record(over: Partial<DraftRecord>): DraftRecord {
  return {
    id: 'x',
    entity_type: 'test_case',
    entity_id: 'tc',
    display_id: null,
    title: 'Case',
    record_status: 'draft',
    review_status: 'pending',
    source_ref: null,
    citation: null,
    findings: null,
    duplicates: null,
    meta: null,
    scenario_type: null,
    missing_for_review: [],
    decided_by_name: null,
    decided_at: null,
    can_discard: true,
    children: [],
    ...over,
  }
}

const detail: DraftBatchDetail = {
  ...batch,
  warnings: ['Page 3 could not be read.'],
  records: [
    record({
      id: 'd1',
      entity_type: 'requirement',
      entity_id: 'r1',
      display_id: 'REQ_000010',
      title: 'NCB resets after a claim',
      source_ref: 'BR-4',
      citation: { source_id: 's1', title: 'Renewal BRD', version_label: 'v1', doc_type: 'brd', page: 2, section: null, chunk_id: 'c1' },
      findings: [
        {
          kind: 'conflict',
          message: 'The rule resets the bonus.',
          rule: { key: 'ncb.reset', name: 'NCB reset', version: 1, citation: null },
          passage: null,
          by: 'model',
        },
      ],
      duplicates: [{ id: 'r9', display_id: 'REQ_000002', title: 'NCB is lost after a claim', score: 82 }],
      children: [
        record({ id: 'd2', entity_id: 'tc1', title: 'Claim in year resets NCB', scenario_type: 'Negative' }),
        record({
          id: 'd3',
          entity_id: 'tc2',
          title: 'No claim keeps NCB',
          scenario_type: 'Positive',
          review_status: 'kept',
        }),
      ],
    }),
  ],
}

const brd: KnowledgeSource = {
  id: 's1',
  project_id: null,
  project_name: null,
  title: 'Renewal BRD',
  doc_type: 'brd',
  version_label: 'v1',
  effective_from: null,
  effective_to: null,
  status: 'draft',
  supersedes_id: null,
  superseded_by_id: null,
  file_name: 'brd.pdf',
  mime_type: 'application/pdf',
  size_bytes: 1000,
  extraction_status: 'extracted',
  extraction_error: null,
  page_count: 3,
  unreadable_pages: [],
  chunk_count: 1,
  char_count: 100,
  uploaded_by: 'u2',
  uploaded_by_name: 'Mia',
  approved_by: null,
  approved_by_name: null,
  approved_at: null,
  retired_at: null,
  created_at: '2026-12-28T10:00:00Z',
  updated_at: '2026-12-28T10:00:00Z',
  can_approve: false,
}
const brdDetail: KnowledgeSourceDetail = { ...brd, chunks: [], chunks_total: 0 }

function setup(path: string) {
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
  permissions = ['ai.agent.run', 'ai.knowledge.view', 'requirement.manage', 'testcase.create']
  for (const fn of Object.values(api)) fn.mockReset()
  api.listReviews.mockResolvedValue([batch])
  api.getReview.mockResolvedValue(detail)
  api.listSources.mockResolvedValue({ items: [brd], total: 1 })
  api.getSource.mockResolvedValue(brdDetail)
})

describe('AI drafts (ADR-231)', () => {
  it('lists runs with drafts and shows a run nested, with citations, findings and duplicates', async () => {
    setup('/ai?tab=reviews')
    const table = await screen.findByTestId('ai-reviews-table')
    expect(within(table).getByText('2 of 3')).toBeInTheDocument()
    await userEvent.click(within(table).getByRole('button', { name: 'Renewal BRD' }))
    const records = await screen.findByTestId('ai-review-records')
    expect(screen.getByText('Page 3 could not be read.')).toBeInTheDocument()
    expect(records).toHaveTextContent('BRD BR-4')
    expect(records).toHaveTextContent('Renewal BRD v1, page 2')
    expect(records).toHaveTextContent('Conflicts with rule')
    expect(records).toHaveTextContent('(82% similar)')
    const cases = within(records).getByRole('list', { name: 'Test cases for NCB resets after a claim' })
    expect(within(cases).getByText('Negative')).toBeInTheDocument()
  })

  it('keeps the selected drafts and reports the ones skipped', async () => {
    api.decideDrafts.mockResolvedValue({ decided: ['d2'], skipped: [{ id: 'd1', reason: 'It is no longer a draft' }] })
    setup('/ai?tab=reviews')
    await userEvent.click(await screen.findByRole('button', { name: 'Renewal BRD' }))
    await userEvent.click(await screen.findByLabelText('Select requirement NCB resets after a claim'))
    await userEvent.click(screen.getByLabelText('Select test case Claim in year resets NCB'))
    await userEvent.click(screen.getByRole('button', { name: 'Keep' }))
    await waitFor(() => expect(api.decideDrafts).toHaveBeenCalledWith(['d1', 'd2'], 'keep'))
    expect(await screen.findByRole('alert')).toHaveTextContent('NCB resets after a claim: It is no longer a draft')
  })

  it('submits kept test cases that have what a review needs', async () => {
    api.submitForReview.mockResolvedValue({})
    setup('/ai?tab=reviews')
    await userEvent.click(await screen.findByRole('button', { name: 'Renewal BRD' }))
    await userEvent.click(await screen.findByRole('button', { name: /Submit 1 kept test case for review/ }))
    await waitFor(() => expect(api.submitForReview).toHaveBeenCalledWith('tc2'))
    expect(api.submitForReview).toHaveBeenCalledTimes(1)
  })

  it('starts the BRD workflow from a BRD, asking for a project when the BRD is organization-wide', async () => {
    api.startBrdWorkflow.mockResolvedValue({ id: 'e2', status: 'queued' })
    setup('/ai?tab=knowledge')
    await userEvent.click(await screen.findByRole('button', { name: 'Renewal BRD' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Create drafts' }))
    const dialog = await screen.findByRole('dialog', { name: 'Create drafts from this BRD' })
    const submit = within(dialog).getByRole('button', { name: 'Create drafts' })
    expect(submit).toBeDisabled()
    await userEvent.click(within(dialog).getByRole('combobox', { name: /Project for the drafts/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Motor Claims' }))
    await userEvent.click(submit)
    await waitFor(() =>
      expect(api.startBrdWorkflow).toHaveBeenCalledWith({
        knowledge_source_id: 's1',
        project_id: 'p1',
        generate_test_cases: true,
        cases_per_requirement: 2,
      }),
    )
  })

  it('offers Create drafts only to those who may manage requirements', async () => {
    permissions = ['ai.agent.run', 'ai.knowledge.view']
    setup('/ai?tab=knowledge')
    await userEvent.click(await screen.findByRole('button', { name: 'Renewal BRD' }))
    await screen.findByText('Extracted text (0 passages)')
    expect(screen.queryByRole('button', { name: 'Create drafts' })).not.toBeInTheDocument()
  })

  it('asks the domain expert and shows when the documents do not cover the question', async () => {
    api.askDomainExpert.mockResolvedValue({
      answer: 'The approved documents do not cover this.',
      covered: false,
      citations: [],
      rules: [],
      total_tokens: 0,
      warnings: [],
    })
    setup('/ai?tab=knowledge')
    await userEvent.type(await screen.findByLabelText('Question about motor insurance'), 'Is flood damage covered?')
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
    const answer = await screen.findByTestId('ai-domain-answer')
    expect(answer).toHaveTextContent('Not covered by approved documents')
    expect(api.askDomainExpert).toHaveBeenCalledWith('Is flood damage covered?', null, expect.anything())
  })
})
