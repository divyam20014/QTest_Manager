import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  Calculation,
  DocumentValidationResult,
  PremiumPlan,
  PremiumPlanDetail,
  PremiumPlanVersion,
  PremiumValidationResult,
} from '@/api/aiInsurance'
import type { KnowledgeSource } from '@/api/aiKnowledge'
import { ToastProvider } from '@/lib/toast'

import { AIHub } from './AIHub'
import { parseLines, parseReference } from './checkParsing'

let permissions: string[] = []
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { user_id: 'u1', permissions } }) }))
vi.mock('@/api/ai', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/ai')>()),
  listAgents: () => Promise.resolve([]),
}))
vi.mock('@/api/projects', () => ({ listProjects: () => Promise.resolve({ items: [], total: 0 }) }))

const api = vi.hoisted(() => ({
  listPremiumPlans: vi.fn(),
  getPremiumPlan: vi.fn(),
  planVersionAction: vi.fn(),
  tryPlanVersion: vi.fn(),
  checkPlanDefinition: vi.fn(),
  validatePremium: vi.fn(),
  compareInsurerQuotes: vi.fn(),
  listDocumentFields: vi.fn(),
  validateDocuments: vi.fn(),
  listSources: vi.fn(),
}))
function wrap(names: (keyof typeof api)[]) {
  return Object.fromEntries(names.map((name) => [name, (...args: unknown[]) => api[name](...args)]))
}
vi.mock('@/api/aiInsurance', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiInsurance')>()),
  ...wrap([
    'listPremiumPlans',
    'getPremiumPlan',
    'planVersionAction',
    'tryPlanVersion',
    'checkPlanDefinition',
    'validatePremium',
    'compareInsurerQuotes',
    'listDocumentFields',
    'validateDocuments',
  ]),
}))
vi.mock('@/api/aiKnowledge', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/aiKnowledge')>()),
  ...wrap(['listSources']),
}))

const plan: PremiumPlan = {
  id: 'pl1',
  key: 'acme_private_car',
  name: 'Acme private car',
  insurer: 'Acme General',
  product: 'Private car package',
  description: null,
  created_at: '2026-12-28T10:00:00Z',
  updated_at: '2026-12-28T10:00:00Z',
  current_version: null,
  current_effective_to: null,
  open_version: 1,
  open_status: 'pending_approval',
  versions_count: 1,
}
const version: PremiumPlanVersion = {
  id: 'pv1',
  plan_id: 'pl1',
  version: 1,
  status: 'pending_approval',
  applicability: null,
  applicability_text: null,
  definition: {},
  steps: [
    { key: 'od', label: 'Own damage premium', component: 'od', formula: 'vehicle.idv × 3.1%' },
    { key: 'total', label: 'Total premium', component: 'total', formula: 'od' },
  ],
  summary: { inputs: ['vehicle.idv'], tables: 0, steps: 2, components: ['od', 'total'] },
  effective_from: '2026-01-01',
  effective_to: null,
  knowledge_source_id: null,
  knowledge_source_title: null,
  source_page: null,
  change_note: null,
  created_by: 'u2',
  created_by_name: 'Lee Lead',
  created_at: '2026-12-28T10:00:00Z',
  submitted_at: '2026-12-28T10:00:00Z',
  decided_by: null,
  decided_by_name: null,
  decided_at: null,
  decision_note: null,
  retired_at: null,
  can_decide: true,
}
const detail: PremiumPlanDetail = { ...plan, versions: [version] }
const calculation: Calculation = {
  status: 'complete',
  steps: [
    { key: 'od', label: 'Own damage premium', component: 'od', value: '15500.00', status: 'ok', formula: 'vehicle.idv × 3.1%', used: {}, note: null },
    { key: 'total', label: 'Total premium', component: 'total', value: '15500.00', status: 'ok', formula: 'od', used: {}, note: null },
  ],
  components: { od: '15500.00', total: '15500.00' },
  total: '15500.00',
  missing_inputs: [],
  invalid_inputs: [],
  problems: [],
}
const validationDoc = {
  id: 'd1',
  title: 'Schedule MH12AB1234',
  doc_type: 'policy_schedule',
  status: 'draft',
} as KnowledgeSource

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
  permissions = ['ai.agent.run', 'ai.knowledge.view', 'ai.rules.view', 'ai.rules.approve']
  for (const fn of Object.values(api)) fn.mockReset()
  api.listPremiumPlans.mockResolvedValue([plan])
  api.getPremiumPlan.mockResolvedValue(detail)
  api.planVersionAction.mockResolvedValue({ ...version, status: 'approved' })
  api.tryPlanVersion.mockResolvedValue(calculation)
  api.listSources.mockResolvedValue({ items: [validationDoc, { ...validationDoc, id: 'k1', title: 'Wording', doc_type: 'policy_wording' }], total: 2 })
  api.listDocumentFields.mockResolvedValue([{ key: 'insured.name', label: 'Insured name', group: 'insured', type: 'name', labels: [] }])
})

describe('premium plans', () => {
  it('lists plans, lets an approver decide and tries a version with inputs', async () => {
    setup('/ai?tab=rules')
    expect(screen.getByRole('tab', { name: 'Insurance' })).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Premium plans' }))
    const table = await screen.findByTestId('ai-premium-plans-table')
    expect(within(table).getByText('v1 waiting for approval')).toBeInTheDocument()
    await userEvent.click(within(table).getByRole('button', { name: 'Acme private car' }))

    const versions = await screen.findByTestId('ai-plan-versions')
    expect(within(versions).getByText('vehicle.idv × 3.1%')).toBeInTheDocument()
    await userEvent.click(within(versions).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(api.planVersionAction).toHaveBeenCalledWith('pl1', 'pv1', 'approve', undefined))

    await userEvent.click(within(versions).getByRole('button', { name: 'Try with inputs' }))
    const tryDialog = await screen.findByRole('dialog', { name: 'Try version 1' })
    await userEvent.click(within(tryDialog).getByRole('button', { name: 'Calculate' }))
    await waitFor(() => expect(api.tryPlanVersion).toHaveBeenCalledWith('pl1', 'pv1', { 'vehicle.idv': null }))
    expect(await within(tryDialog).findByTestId('ai-plan-calculation')).toHaveTextContent('Total premium 15500.00')
  })
})

describe('insurance checks', () => {
  it('validates a premium and shows the calculated report with the AI explanation marked', async () => {
    const result: PremiumValidationResult & { warnings: string[] } = {
      as_of: '2026-12-28',
      plan: { key: 'acme_private_car', name: 'Acme private car', insurer: 'Acme General', product: null, version: 1, effective_from: '2026-01-01', effective_to: null, citation: null },
      calculation,
      stages: [
        {
          stage: 'policy',
          issues: [],
          comparison: [{ component: 'od', label: 'Own damage', expected: '15500.00', actual: '15600.00', difference: '100.00', status: 'mismatch' }],
        },
      ],
      lifecycle: [],
      conclusion: 'discrepancies_found',
      summary: { mismatch: 1 },
      follow_ups: ['Check the OD rate used on the policy.'],
      explanation: 'The policy OD is 100.00 higher than the plan.',
      tolerance: '1.00',
      warnings: [],
    }
    api.validatePremium.mockResolvedValue(result)
    permissions = ['ai.agent.run', 'ai.rules.view']
    setup('/ai?tab=checks')

    await userEvent.type(await screen.findByLabelText('Policy premium lines'), 'od, Basic OD, 15600.00')
    await userEvent.click(screen.getByRole('button', { name: 'Validate premium' }))
    await waitFor(() => expect(api.validatePremium).toHaveBeenCalled())
    const body = api.validatePremium.mock.calls[0][0]
    expect(body.stages).toEqual([{ stage: 'policy', lines: [{ component: 'od', label: 'Basic OD', amount: '15600.00' }], total: null }])
    expect(body.facts).toEqual({ vehicle: { idv: '500000', cubic_capacity: 1197 } })

    const report = await screen.findByTestId('ai-premium-report')
    expect(within(report).getByText('Discrepancies found')).toBeInTheDocument()
    expect(within(report).getByText('Mismatch')).toBeInTheDocument()
    expect(within(report).getByText(/amounts above are calculated, not written by the AI/)).toBeInTheDocument()
    expect(within(report).getByText('Check the OD rate used on the policy.')).toBeInTheDocument()
  })

  it('refuses a badly written premium line before anything is sent', async () => {
    permissions = ['ai.agent.run', 'ai.rules.view']
    setup('/ai?tab=checks')
    await userEvent.type(await screen.findByLabelText('Policy premium lines'), 'own damage 15600')
    expect(screen.getByText(/Policy: Line 1: the component must be one of/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Validate premium' })).toBeDisabled()
  })

  it('validates documents against authorized values and filters the field results', async () => {
    const result: DocumentValidationResult & { warnings: string[] } = {
      overall: 'failed',
      documents: [{ source_id: 'd1', title: 'Schedule MH12AB1234', file_name: 's.pdf', role: 'policy_schedule', pages: 2, unreadable_pages: [], fields_found: 9 }],
      fields: [
        { field: 'insured.name', label: 'Insured name', group: 'insured', source_id: 'd1', document: 'Schedule MH12AB1234', role: 'policy_schedule', result: 'match', found: 'Ramesh Kumar Sharma', expected: 'Ramesh Kumar Sharma', page: 1, evidence: 'Insured Name: Ramesh Kumar Sharma', method: 'label', confidence: 'high', difference: null, note: null },
        { field: 'vehicle.registration_number', label: 'Registration number', group: 'vehicle', source_id: 'd1', document: 'Schedule MH12AB1234', role: 'policy_schedule', result: 'mismatch', found: 'MH12AB1243', expected: 'MH12AB1234', page: 1, evidence: 'Registration No: MH12AB1243', method: 'label', confidence: 'high', difference: null, note: null },
      ],
      inconsistencies: [],
      summary: { match: 1, mismatch: 1, missing_in_document: 0, missing_in_source: 0, unable_to_extract: 0, not_applicable: 0, requires_manual_review: 0 },
      warnings: [],
    }
    api.validateDocuments.mockResolvedValue(result)
    permissions = ['ai.agent.run', 'ai.knowledge.view']
    setup('/ai?tab=checks')

    // Knowledge documents are not offered: only those uploaded to be validated.
    expect(await screen.findByLabelText(/Schedule MH12AB1234/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/Wording/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByLabelText(/Schedule MH12AB1234/))
    await userEvent.type(screen.getByLabelText('Authorized values'), 'insured.name: Ramesh Kumar Sharma')
    await userEvent.click(screen.getByRole('button', { name: 'Validate documents' }))
    await waitFor(() =>
      expect(api.validateDocuments.mock.calls[0][0]).toMatchObject({
        documents: [{ source_id: 'd1' }],
        reference: { 'insured.name': 'Ramesh Kumar Sharma' },
        use_model: true,
      }),
    )

    const report = await screen.findByTestId('ai-document-report')
    expect(within(report).getByText('Failed')).toBeInTheDocument()
    const fields = within(report).getByTestId('ai-document-fields')
    expect(within(fields).getAllByRole('row')).toHaveLength(3)
    await userEvent.click(within(report).getByRole('combobox', { name: 'Show results' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Mismatch' }))
    expect(within(fields).getAllByRole('row')).toHaveLength(2)
    expect(within(fields).getByText('MH12AB1243')).toBeInTheDocument()
  })
})

describe('check parsing', () => {
  it('reads premium lines and reports the first bad one', () => {
    expect(parseLines('od, Basic OD, ₹ 16,415.00\n\ngst, GST, 3258.41')).toEqual({
      lines: [
        { component: 'od', label: 'Basic OD', amount: '16415.00' },
        { component: 'gst', label: 'GST', amount: '3258.41' },
      ],
    })
    expect(parseLines('od, Basic OD').error).toMatch(/Line 1/)
    expect(parseLines('od, A, 1\nfee, B, 2').error).toMatch(/Line 2: the component must be one of/)
  })

  it('reads authorized values as key lines or JSON', () => {
    expect(parseReference('insured.name: Ramesh\npolicy.number: 3001/MC:1')).toEqual({
      value: { 'insured.name': 'Ramesh', 'policy.number': '3001/MC:1' },
    })
    expect(parseReference('{"a": 1}')).toEqual({ value: { a: 1 } })
    expect(parseReference('no colon here').error).toMatch(/Line 1/)
    expect(parseReference('{bad').error).toBeDefined()
  })
})
