import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { InsuranceRule, InsuranceRuleDetail, KnowledgeSource, KnowledgeSourceDetail, RuleVersion } from '@/api/aiKnowledge'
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
  listSources: vi.fn(),
  getSource: vi.fn(),
  uploadSource: vi.fn(),
  sourceAction: vi.fn(),
  searchKnowledge: vi.fn(),
  listRules: vi.fn(),
  getRule: vi.fn(),
  ruleVersionAction: vi.fn(),
  checkCondition: vi.fn(),
  evaluateRules: vi.fn(),
  listSuggestedFacts: vi.fn(),
  createRuleVersion: vi.fn(),
}))
vi.mock('@/api/aiKnowledge', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/aiKnowledge')>()
  const wrapped = Object.fromEntries(
    Object.keys(api).map((name) => [name, (...args: unknown[]) => api[name as keyof typeof api](...args)]),
  )
  return { ...actual, ...wrapped }
})

const source: KnowledgeSource = {
  id: 's1',
  project_id: null,
  project_name: null,
  title: 'Private car wording',
  doc_type: 'policy_wording',
  version_label: '2026',
  effective_from: null,
  effective_to: null,
  status: 'draft',
  supersedes_id: null,
  superseded_by_id: null,
  file_name: 'wording.pdf',
  mime_type: 'application/pdf',
  size_bytes: 204800,
  extraction_status: 'partial',
  extraction_error: null,
  page_count: 12,
  unreadable_pages: [4, 5],
  chunk_count: 1,
  char_count: 120,
  uploaded_by: 'u2',
  uploaded_by_name: 'Mia Manager',
  approved_by: null,
  approved_by_name: null,
  approved_at: null,
  retired_at: null,
  created_at: '2026-12-27T10:00:00Z',
  updated_at: '2026-12-27T10:00:00Z',
  can_approve: true,
}
const sourceDetail: KnowledgeSourceDetail = {
  ...source,
  chunks: [{ id: 'c1', seq: 1, page: 3, section: 'Depreciation on parts', text: 'Plastic parts carry fifty percent.', char_count: 34 }],
  chunks_total: 1,
}
const rule: InsuranceRule = {
  id: 'r1',
  key: 'cpa.owner_driver',
  name: 'Compulsory PA for owner-driver',
  category: 'eligibility',
  description: null,
  created_at: '2026-12-27T10:00:00Z',
  updated_at: '2026-12-27T10:00:00Z',
  current_version: null,
  current_effective_to: null,
  open_version: 1,
  open_status: 'pending_approval',
  versions_count: 1,
}
const version: RuleVersion = {
  id: 'v1',
  rule_id: 'r1',
  version: 1,
  status: 'pending_approval',
  applicability: { fact: 'owner.type', op: 'eq', value: 'individual' },
  requirement: { fact: 'driver.has_valid_licence', op: 'eq', value: true },
  applicability_text: 'owner.type = "individual"',
  requirement_text: 'driver.has_valid_licence = yes',
  facts: ['owner.type', 'driver.has_valid_licence'],
  outcome_on_fail: 'refer',
  message: 'Owner-driver needs a valid licence',
  effective_from: '2026-01-01',
  effective_to: null,
  knowledge_source_id: null,
  knowledge_source_title: null,
  source_page: null,
  change_note: null,
  created_by: 'u2',
  created_by_name: 'Lee Lead',
  created_at: '2026-12-27T10:00:00Z',
  submitted_at: '2026-12-27T10:00:00Z',
  decided_by: null,
  decided_by_name: null,
  decided_at: null,
  decision_note: null,
  retired_at: null,
  can_decide: true,
}
const ruleDetail: InsuranceRuleDetail = { ...rule, versions: [version] }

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
  permissions = ['ai.agent.run', 'ai.knowledge.view', 'ai.rules.view']
  for (const fn of Object.values(api)) fn.mockReset()
  api.listSources.mockResolvedValue({ items: [source], total: 1 })
  api.getSource.mockResolvedValue(sourceDetail)
  api.searchKnowledge.mockResolvedValue([
    {
      citation: { source_id: 's1', title: 'Private car wording', version_label: '2026', doc_type: 'policy_wording', page: 3, section: 'Depreciation on parts', chunk_id: 'c1' },
      text: 'Plastic parts carry fifty percent.',
      rank: 0.4,
    },
  ])
  api.listRules.mockResolvedValue([rule])
  api.getRule.mockResolvedValue(ruleDetail)
  api.listSuggestedFacts.mockResolvedValue([{ name: 'vehicle.age_years', type: 'number', description: 'Age of the vehicle' }])
  api.checkCondition.mockResolvedValue({ valid: true, error: null, path: null, text: 'vehicle.age_years ≤ 15', facts: ['vehicle.age_years'] })
})

describe('AI knowledge and insurance rules (ADR-230)', () => {
  it('shows the Knowledge and Insurance rules tabs only to those who may view them', async () => {
    permissions = ['ai.agent.run']
    setup('/ai?tab=knowledge')
    expect(await screen.findByRole('tab', { name: 'Agents' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('tab', { name: 'Knowledge' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Insurance rules' })).not.toBeInTheDocument()
  })

  it('lists documents, searches them with citations and opens one to approve', async () => {
    api.sourceAction.mockResolvedValue({ ...source, status: 'approved' })
    setup('/ai?tab=knowledge')
    const table = await screen.findByTestId('ai-knowledge-table')
    expect(within(table).getByText('Private car wording')).toBeInTheDocument()
    expect(within(table).getByText('Some pages unreadable')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add document' })).not.toBeInTheDocument()

    await userEvent.type(screen.getByLabelText('Words or question to search for'), 'plastic parts')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    const hits = await screen.findByTestId('ai-knowledge-hits')
    expect(within(hits).getByText('Private car wording 2026 · page 3 · Depreciation on parts')).toBeInTheDocument()
    expect(api.searchKnowledge).toHaveBeenCalledWith('plastic parts')

    await userEvent.click(within(table).getByRole('button', { name: 'Private car wording' }))
    expect(await screen.findByText(/No text could be read on pages 4, 5/)).toBeInTheDocument()
    expect(screen.getByTestId('ai-doc-chunks')).toHaveTextContent('Page 3 · Depreciation on parts')
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(api.sourceAction).toHaveBeenCalledWith('s1', 'approve')
  })

  it('lets a knowledge manager upload a document', async () => {
    permissions.push('ai.knowledge.manage')
    api.uploadSource.mockResolvedValue(source)
    setup('/ai?tab=knowledge')
    await userEvent.click(await screen.findByRole('button', { name: 'Add document' }))
    const file = new File(['%PDF-1.4'], 'wording.pdf', { type: 'application/pdf' })
    await userEvent.upload(screen.getByLabelText(/^File/), file)
    await userEvent.type(screen.getByLabelText(/^Version/), 'v2')
    await userEvent.click(screen.getByRole('combobox', { name: /^Scope/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Motor Claims' }))
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Add document' }))
    await waitFor(() => expect(api.uploadSource).toHaveBeenCalled())
    expect(api.uploadSource.mock.calls[0][0]).toMatchObject({
      file,
      doc_type: 'policy_wording',
      version_label: 'v2',
      project_id: 'p1',
    })
  })

  it('lists rules, checks facts and lets an approver decide a submitted version', async () => {
    permissions.push('ai.rules.approve')
    api.evaluateRules.mockResolvedValue({
      as_of: '2026-12-27',
      summary: { incomplete: 1 },
      results: [
        {
          rule_key: 'cpa.owner_driver',
          rule_name: 'Compulsory PA for owner-driver',
          category: 'eligibility',
          version: 1,
          result: 'incomplete',
          message: 'Cannot decide: these facts are missing or of the wrong type: driver.has_valid_licence',
          missing_facts: ['driver.has_valid_licence'],
          invalid_facts: [],
          citation: null,
          trace: {},
        },
      ],
    })
    api.ruleVersionAction.mockResolvedValue({ ...version, status: 'approved' })
    setup('/ai?tab=rules')
    const table = await screen.findByTestId('ai-rules-table')
    expect(within(table).getByText('v1 waiting for approval')).toBeInTheDocument()

    await userEvent.click(screen.getByText('Check facts against the approved rules'))
    await userEvent.click(screen.getByRole('button', { name: 'Check' }))
    const results = await screen.findByTestId('ai-rules-results')
    expect(within(results).getByText('Incomplete')).toBeInTheDocument()
    expect(within(results).getByText(/facts are missing/)).toBeInTheDocument()

    await userEvent.click(within(table).getByRole('button', { name: 'Compulsory PA for owner-driver' }))
    const versions = await screen.findByTestId('ai-rule-versions')
    expect(within(versions).getByText('driver.has_valid_licence = yes')).toBeInTheDocument()
    await userEvent.click(within(versions).getByRole('button', { name: 'Reject' }))
    expect(within(versions).getByRole('button', { name: 'Reject version' })).toBeDisabled()
    await userEvent.click(within(versions).getByRole('button', { name: 'Approve' }))
    expect(api.ruleVersionAction).toHaveBeenCalledWith('r1', 'v1', 'approve', undefined)
  })

  it('shows how a condition reads while a version is written', async () => {
    permissions.push('ai.rules.manage')
    api.getRule.mockResolvedValue({ ...rule, open_version: null, open_status: null, versions: [] })
    setup('/ai?tab=rules')
    await userEvent.click(await screen.findByRole('button', { name: 'Compulsory PA for owner-driver' }))
    await userEvent.click(await screen.findByRole('button', { name: /Write the first version/ }))
    const requirement = await screen.findByLabelText(/^Requires/)
    await userEvent.clear(requirement)
    await userEvent.click(requirement)
    await userEvent.paste('{"fact": "vehicle.age_years", "op": "lte", "value": 15}')
    expect(await screen.findByTestId('ai-rule-requirement-reads', undefined, { timeout: 3000 })).toHaveTextContent(
      'Reads: vehicle.age_years ≤ 15',
    )
    await userEvent.clear(requirement)
    await userEvent.paste('{not json')
    expect(await screen.findByText('This is not valid JSON')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save draft' })).toBeDisabled()
  })
})
