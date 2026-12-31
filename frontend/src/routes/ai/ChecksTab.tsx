import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import type { AIExecution } from '@/api/ai'
import {
  type ComparisonRow,
  type ComparisonStatus,
  type DocumentRole,
  type DocumentValidationResult,
  FIELD_RESULT_LABEL,
  FIELD_RESULT_TONE,
  type FieldResult,
  type LifecycleStatus,
  type PremiumValidationResult,
  type QuoteComparisonResult,
  STAGE_LABEL,
  type Stage,
  type StageInput,
  compareInsurerQuotes,
  listDocumentFields,
  listPremiumPlans,
  validateDocuments,
  validatePremium,
} from '@/api/aiInsurance'
import { DOC_TYPE_LABEL, VALIDATION_DOC_TYPES, listSources } from '@/api/aiKnowledge'
import { hasPermission } from '@/api/auth'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { SegmentedToggle } from '@/components/ui/segmented'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'

import { CalculationView } from './PremiumPlansPanel'
import { LINE_COMPONENTS, parseLines, parseReference } from './checkParsing'
import { errorText, parseJson } from './ruleHelpers'

// ADR-232: insurance checks. The server calculates and compares; the AI only explains a
// finished reconciliation, or looks for a document field the labels missed (its answer is
// used only when its quote is on the page). Results also appear under Activity > Tasks.

type Tone = 'neutral' | 'positive' | 'warning' | 'critical' | 'info'
const STATUS_LABEL: Record<ComparisonStatus, string> = {
  match: 'Match',
  rounding_difference: 'Rounding difference',
  mismatch: 'Mismatch',
  missing: 'Missing',
  unexpected: 'Unexpected',
  incomplete: 'Incomplete',
  not_applicable: 'Not applicable',
}
const STATUS_TONE: Record<ComparisonStatus, Tone> = {
  match: 'positive',
  rounding_difference: 'info',
  mismatch: 'critical',
  missing: 'critical',
  unexpected: 'warning',
  incomplete: 'warning',
  not_applicable: 'neutral',
}
const LIFECYCLE_LABEL: Record<LifecycleStatus, string> = {
  unchanged: 'Unchanged',
  rounding_difference: 'Rounding difference',
  changed: 'Changed',
  dropped: 'Dropped',
  added: 'Added',
}
const CONCLUSION: Record<PremiumValidationResult['conclusion'], { label: string; tone: Tone }> = {
  reconciled: { label: 'Reconciled', tone: 'positive' },
  discrepancies_found: { label: 'Discrepancies found', tone: 'critical' },
  incomplete: { label: 'Incomplete', tone: 'warning' },
}
const OVERALL: Record<DocumentValidationResult['overall'], { label: string; tone: Tone }> = {
  passed: { label: 'Passed', tone: 'positive' },
  failed: { label: 'Failed', tone: 'critical' },
  needs_review: { label: 'Needs review', tone: 'warning' },
}
const STAGES: Stage[] = ['quotation', 'proposal', 'policy', 'ledger']

function Progress({ execution }: { execution: AIExecution | null }) {
  if (!execution) return null
  return (
    <p className="text-xs text-[var(--muted-foreground)]" aria-live="polite">
      {execution.progress ?? (execution.status === 'queued' ? 'Waiting in the AI queue…' : 'Working…')}
    </p>
  )
}

function Warnings({ warnings }: { warnings?: string[] }) {
  if (!warnings?.length) return null
  return (
    <ul className="list-disc pl-5 text-xs text-[var(--muted-foreground)]" aria-label="Warnings">
      {warnings.map((w) => (
        <li key={w}>{w}</li>
      ))}
    </ul>
  )
}

function Explanation({ text }: { text: string | null }) {
  if (!text) return null
  return (
    <div className="rounded-[var(--radius-control)] bg-[var(--muted)] p-3 text-sm">
      <p className="text-xs font-medium text-[var(--muted-foreground)]">AI explanation (the amounts above are calculated, not written by the AI)</p>
      <p className="mt-1">{text}</p>
    </div>
  )
}

export function ChecksTab() {
  const { user } = useAuth()
  const canRules = hasPermission(user, 'ai.rules.view')
  const canDocs = hasPermission(user, 'ai.knowledge.view')
  const [view, setView] = useState<'premium' | 'quotes' | 'documents'>(canRules ? 'premium' : 'documents')
  const options = [
    canRules && { key: 'premium' as const, label: 'Premium' },
    canRules && { key: 'quotes' as const, label: 'Insurer quotes' },
    canDocs && { key: 'documents' as const, label: 'Documents' },
  ].filter(Boolean) as { key: 'premium' | 'quotes' | 'documents'; label: string }[]

  return (
    <div className="flex flex-col gap-4">
      {options.length > 1 && (
        // The caption tells this switch apart from the section switch right above it.
        <div className="flex flex-col gap-1.5">
          <span aria-hidden="true" className="text-sm font-medium">
            What to check
          </span>
          <SegmentedToggle
            label="What to check"
            value={view}
            onChange={setView}
            options={options.map((o) => ({ value: o.key, label: o.label }))}
            className="self-start"
          />
        </div>
      )}
      {view === 'premium' ? <PremiumCheck /> : view === 'quotes' ? <QuoteCheck /> : <DocumentCheck />}
    </div>
  )
}

// --- premium -------------------------------------------------------------------------------

interface StageDraft {
  mode: 'none' | 'amounts' | 'document'
  lines: string
  total: string
  sourceId: string
}

function useValidationDocuments() {
  return useQuery({
    queryKey: ['ai-knowledge-sources', 'validation-docs'],
    queryFn: async () => (await listSources({ page_size: 200 })).items.filter((s) => VALIDATION_DOC_TYPES.includes(s.doc_type)),
  })
}

function PremiumCheck() {
  const plansQuery = useQuery({ queryKey: ['ai-premium-plans', false], queryFn: () => listPremiumPlans() })
  const docsQuery = useValidationDocuments()
  const [planKey, setPlanKey] = useState('')
  const [asOf, setAsOf] = useState('')
  const [facts, setFacts] = useState('{\n  "vehicle": {"idv": "500000", "cubic_capacity": 1197}\n}')
  const [tolerance, setTolerance] = useState('1.00')
  const [explain, setExplain] = useState(true)
  const [stages, setStages] = useState<Record<Stage, StageDraft>>(() =>
    Object.fromEntries(STAGES.map((s) => [s, { mode: s === 'policy' ? 'amounts' : 'none', lines: '', total: '', sourceId: '' }])) as Record<
      Stage,
      StageDraft
    >,
  )
  const [progress, setProgress] = useState<AIExecution | null>(null)
  const parsedFacts = parseJson(facts)
  const stageInputs: { inputs: StageInput[]; error?: string } = (() => {
    const inputs: StageInput[] = []
    for (const stage of STAGES) {
      const d = stages[stage]
      if (d.mode === 'none') continue
      if (d.mode === 'document') {
        if (!d.sourceId) return { inputs, error: `${STAGE_LABEL[stage]}: choose a document` }
        inputs.push({ stage, source_id: d.sourceId })
        continue
      }
      const { lines, error } = parseLines(d.lines)
      if (error) return { inputs, error: `${STAGE_LABEL[stage]}: ${error}` }
      if (!lines.length && !d.total.trim()) return { inputs, error: `${STAGE_LABEL[stage]}: give lines or a total` }
      inputs.push({ stage, lines, total: d.total.trim() || null })
    }
    return { inputs }
  })()
  const run = useMutation({
    mutationFn: () =>
      validatePremium(
        {
          plan_key: planKey || undefined,
          as_of: asOf || undefined,
          facts: (parsedFacts.value ?? {}) as Record<string, unknown>,
          stages: stageInputs.inputs,
          tolerance,
          explain,
        },
        { onProgress: setProgress },
      ),
    onSettled: () => setProgress(null),
  })
  const approvedPlans = (plansQuery.data ?? []).filter((p) => p.current_version)

  return (
    <div className="flex flex-col gap-4">
      <form
        className="flex max-w-4xl flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          run.mutate()
        }}
      >
        <div className="grid gap-3 sm:grid-cols-3">
          <FormField id="ai-check-plan" label="Premium plan" helper="Leave on automatic to use the one approved plan that applies.">
            {(field) => (
              <Select {...field} value={planKey} onChange={(e) => setPlanKey(e.target.value)}>
                <option value="">Automatic</option>
                {approvedPlans.map((p) => (
                  <option key={p.id} value={p.key}>
                    {p.name}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField id="ai-check-as-of" label="Date" helper="Rates in force on this date. Default: today.">
            {(field) => <Input {...field} type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />}
          </FormField>
          <FormField id="ai-check-tolerance" label="Rounding tolerance" helper="Differences up to this are rounding differences.">
            {(field) => <Input {...field} inputMode="decimal" value={tolerance} onChange={(e) => setTolerance(e.target.value)} />}
          </FormField>
        </div>
        <FormField id="ai-check-facts" label="Inputs (JSON)" error={parsedFacts.error} helper="The plan's inputs, for example the IDV and engine capacity. Write amounts as text.">
          {(field) => <Textarea {...field} rows={5} className="font-mono text-xs" value={facts} onChange={(e) => setFacts(e.target.value)} />}
        </FormField>
        <fieldset className="flex flex-col gap-3">
          <legend className="text-sm font-medium">Lifecycle stages</legend>
          <p className="text-xs text-[var(--muted-foreground)]">
            Amounts: one line each, written as "component, label, amount". Components: {LINE_COMPONENTS.join(', ')}. Discounts
            and NCB are positive amounts.
          </p>
          {STAGES.map((stage) => {
            const d = stages[stage]
            const set = (patch: Partial<StageDraft>) => setStages((prev) => ({ ...prev, [stage]: { ...prev[stage], ...patch } }))
            return (
              <div key={stage} className="rounded-[var(--radius-control)] border border-[var(--border)] p-3">
                <div className="flex flex-wrap items-end gap-3">
                  <div className="w-56">
                    <FormField id={`ai-stage-${stage}`} label={STAGE_LABEL[stage]}>
                      {(field) => (
                        <Select {...field} value={d.mode} onChange={(e) => set({ mode: e.target.value as StageDraft['mode'] })}>
                          <option value="none">Not given</option>
                          <option value="amounts">Amounts</option>
                          <option value="document">Read from a document</option>
                        </Select>
                      )}
                    </FormField>
                  </div>
                  {d.mode === 'document' && (
                    <div className="min-w-64 flex-1">
                      <FormField id={`ai-stage-${stage}-doc`} label="Document">
                        {(field) => (
                          <Select {...field} value={d.sourceId} onChange={(e) => set({ sourceId: e.target.value })}>
                            <option value="">Choose…</option>
                            {(docsQuery.data ?? []).map((s) => (
                              <option key={s.id} value={s.id}>
                                {s.title} ({DOC_TYPE_LABEL[s.doc_type]})
                              </option>
                            ))}
                          </Select>
                        )}
                      </FormField>
                    </div>
                  )}
                  {d.mode === 'amounts' && (
                    <div className="w-40">
                      <FormField id={`ai-stage-${stage}-total`} label="Stated total">
                        {(field) => <Input {...field} inputMode="decimal" value={d.total} onChange={(e) => set({ total: e.target.value })} />}
                      </FormField>
                    </div>
                  )}
                </div>
                {d.mode === 'amounts' && (
                  <Textarea
                    aria-label={`${STAGE_LABEL[stage]} premium lines`}
                    className="mt-2 font-mono text-xs"
                    rows={4}
                    placeholder={'od, Basic OD premium, 16415.00\ntp, Third party premium, 3416.00\ngst, GST, 3258.41'}
                    value={d.lines}
                    onChange={(e) => set({ lines: e.target.value })}
                  />
                )}
              </div>
            )
          })}
        </fieldset>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={explain} onChange={(e) => setExplain(e.target.checked)} />
          Ask the AI to explain any discrepancies (adds about a minute)
        </label>
        <FormError>{stageInputs.error ?? (run.isError ? errorText(run.error, 'The check could not be run') : null)}</FormError>
        <div>
          <Button type="submit" disabled={run.isPending || !!parsedFacts.error || !!stageInputs.error}>
            {run.isPending ? 'Checking…' : 'Validate premium'}
          </Button>
        </div>
        <Progress execution={progress} />
      </form>
      {run.data && <PremiumReport result={run.data} />}
    </div>
  )
}

function ComparisonTable({ rows, caption }: { rows: ComparisonRow[]; caption: string }) {
  return (
    <table className="w-full text-sm">
      <caption className="text-left text-sm font-semibold">{caption}</caption>
      <thead className="text-left text-xs text-[var(--muted-foreground)]">
        <tr>
          <th scope="col" className="py-1 pr-2 font-medium">Component</th>
          <th scope="col" className="py-1 pr-2 text-right font-medium">Expected</th>
          <th scope="col" className="py-1 pr-2 text-right font-medium">Actual</th>
          <th scope="col" className="py-1 pr-2 text-right font-medium">Difference</th>
          <th scope="col" className="py-1 font-medium">Status</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.component} className="border-t border-[var(--border)]">
            <td className="py-1 pr-2">{r.label}</td>
            <td className="py-1 pr-2 text-right font-mono">{r.expected ?? '—'}</td>
            <td className="py-1 pr-2 text-right font-mono">{r.actual ?? '—'}</td>
            <td className="py-1 pr-2 text-right font-mono">{r.difference ?? '—'}</td>
            <td className="py-1">
              <Badge tone={STATUS_TONE[r.status]}>{STATUS_LABEL[r.status]}</Badge>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function PremiumReport({ result }: { result: PremiumValidationResult & { warnings?: string[] } }) {
  const conclusion = CONCLUSION[result.conclusion]
  return (
    <section aria-label="Premium validation result" className="flex max-w-4xl flex-col gap-4" data-testid="ai-premium-report">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={conclusion.tone}>{conclusion.label}</Badge>
        <span className="text-sm">
          {result.plan.name}, version {result.plan.version} (in force on {result.as_of})
        </span>
        {result.plan.citation?.title && (
          <span className="text-xs text-[var(--muted-foreground)]">
            Source: {result.plan.citation.title}
            {result.plan.citation.page ? `, page ${result.plan.citation.page}` : ''}
          </span>
        )}
      </div>
      {result.stages.map((s) => (
        <div key={s.stage} className="flex flex-col gap-1">
          <ComparisonTable rows={s.comparison} caption={STAGE_LABEL[s.stage]} />
          {s.document && <p className="text-xs text-[var(--muted-foreground)]">Read from {s.document.title}</p>}
          {s.issues.map((i) => (
            <p key={i.message} className="text-xs text-[var(--critical-foreground,inherit)]">
              {i.message}
            </p>
          ))}
        </div>
      ))}
      {result.lifecycle.map((step) => (
        <table key={`${step.from}-${step.to}`} className="w-full text-sm">
          <caption className="text-left text-sm font-semibold">
            {STAGE_LABEL[step.from]} to {STAGE_LABEL[step.to]}
          </caption>
          <tbody>
            {step.rows.map((r) => (
              <tr key={r.component} className="border-t border-[var(--border)]">
                <td className="py-1 pr-2">{r.label}</td>
                <td className="py-1 pr-2 text-right font-mono">{r.before ?? '—'}</td>
                <td className="py-1 pr-2 text-right font-mono">{r.after ?? '—'}</td>
                <td className="py-1 pr-2 text-right font-mono">{r.difference ?? ''}</td>
                <td className="py-1 text-xs">{LIFECYCLE_LABEL[r.status]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
      {result.follow_ups.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold">Follow-up checks</h4>
          <ul className="list-disc pl-5 text-sm">
            {result.follow_ups.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </div>
      )}
      <Explanation text={result.explanation} />
      <details className="text-sm">
        <summary className="cursor-pointer">How the expected premium was calculated</summary>
        <CalculationView calculation={result.calculation} />
      </details>
      <Warnings warnings={result.warnings} />
    </section>
  )
}

// --- insurer quotes ------------------------------------------------------------------------

interface QuoteDraft {
  insurer: string
  planKey: string
  lines: string
  total: string
}

function QuoteCheck() {
  const plansQuery = useQuery({ queryKey: ['ai-premium-plans', false], queryFn: () => listPremiumPlans() })
  const [quotes, setQuotes] = useState<QuoteDraft[]>([
    { insurer: '', planKey: '', lines: '', total: '' },
    { insurer: '', planKey: '', lines: '', total: '' },
  ])
  const [facts, setFacts] = useState('')
  const [explain, setExplain] = useState(false)
  const [progress, setProgress] = useState<AIExecution | null>(null)
  const parsedFacts = parseJson(facts)
  const parsed = quotes.map((q) => parseLines(q.lines))
  const error =
    parsed.map((p, i) => (p.error ? `Quote ${i + 1}: ${p.error}` : null)).find(Boolean) ??
    (quotes.some((q, i) => !q.insurer.trim() || !parsed[i].lines.length) ? 'Each quote needs an insurer and at least one line' : null)
  const run = useMutation({
    mutationFn: () =>
      compareInsurerQuotes(
        {
          quotes: quotes.map((q, i) => ({
            insurer: q.insurer.trim(),
            plan_key: q.planKey || undefined,
            lines: parsed[i].lines,
            total: q.total.trim() || null,
          })),
          facts: (parsedFacts.value ?? {}) as Record<string, unknown>,
          explain,
        },
        { onProgress: setProgress },
      ),
    onSettled: () => setProgress(null),
  })
  const approvedPlans = (plansQuery.data ?? []).filter((p) => p.current_version)

  return (
    <div className="flex flex-col gap-4">
      <form
        className="flex max-w-4xl flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          run.mutate()
        }}
      >
        <div className="grid gap-3 md:grid-cols-2">
          {quotes.map((q, i) => {
            const set = (patch: Partial<QuoteDraft>) => setQuotes((prev) => prev.map((x, j) => (j === i ? { ...x, ...patch } : x)))
            return (
              <fieldset key={i} className="flex flex-col gap-2 rounded-[var(--radius-control)] border border-[var(--border)] p-3">
                <legend className="px-1 text-sm font-medium">Quote {i + 1}</legend>
                <FormField id={`ai-quote-${i}-insurer`} label="Insurer" required>
                  {(field) => <Input {...field} value={q.insurer} maxLength={120} onChange={(e) => set({ insurer: e.target.value })} />}
                </FormField>
                <div className="grid grid-cols-2 gap-2">
                  <FormField id={`ai-quote-${i}-plan`} label="Check against plan">
                    {(field) => (
                      <Select {...field} value={q.planKey} onChange={(e) => set({ planKey: e.target.value })}>
                        <option value="">None</option>
                        {approvedPlans.map((p) => (
                          <option key={p.id} value={p.key}>
                            {p.name}
                          </option>
                        ))}
                      </Select>
                    )}
                  </FormField>
                  <FormField id={`ai-quote-${i}-total`} label="Stated total">
                    {(field) => <Input {...field} inputMode="decimal" value={q.total} onChange={(e) => set({ total: e.target.value })} />}
                  </FormField>
                </div>
                <Textarea
                  aria-label={`Quote ${i + 1} premium lines`}
                  className="font-mono text-xs"
                  rows={4}
                  placeholder={'od, Own damage, 16415.00\ntp, Third party, 3416.00'}
                  value={q.lines}
                  onChange={(e) => set({ lines: e.target.value })}
                />
                {quotes.length > 2 && (
                  <Button type="button" size="sm" variant="ghost" onClick={() => setQuotes((prev) => prev.filter((_, j) => j !== i))}>
                    Remove quote
                  </Button>
                )}
              </fieldset>
            )
          })}
        </div>
        {quotes.length < 6 && (
          <div>
            <Button type="button" variant="outline" size="sm" onClick={() => setQuotes((prev) => [...prev, { insurer: '', planKey: '', lines: '', total: '' }])}>
              Add a quote
            </Button>
          </div>
        )}
        <FormField id="ai-quote-facts" label="Inputs for plan checks (JSON)" error={parsedFacts.error} helper="Needed only for quotes checked against a plan.">
          {(field) => <Textarea {...field} rows={3} className="font-mono text-xs" value={facts} onChange={(e) => setFacts(e.target.value)} />}
        </FormField>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={explain} onChange={(e) => setExplain(e.target.checked)} />
          Ask the AI to summarise the differences (adds about a minute)
        </label>
        <FormError>{error ?? (run.isError ? errorText(run.error, 'The comparison could not be run') : null)}</FormError>
        <div>
          <Button type="submit" disabled={run.isPending || !!error || !!parsedFacts.error}>
            {run.isPending ? 'Comparing…' : 'Compare quotes'}
          </Button>
        </div>
        <Progress execution={progress} />
      </form>
      {run.data && <QuoteReport result={run.data} />}
    </div>
  )
}

export function QuoteReport({ result }: { result: QuoteComparisonResult & { warnings?: string[] } }) {
  const insurers = result.quotes.map((q) => q.insurer)
  return (
    <section aria-label="Quote comparison result" className="flex max-w-4xl flex-col gap-3" data-testid="ai-quote-report">
      <p className="text-sm">
        Lowest total: <span className="font-semibold">{result.summary.lowest_total.join(', ')}</span>
      </p>
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-[var(--muted-foreground)]">
          <tr>
            <th scope="col" className="py-1 pr-2 font-medium">Component</th>
            {insurers.map((name) => (
              <th key={name} scope="col" className="py-1 pr-2 text-right font-medium">
                {name}
              </th>
            ))}
            <th scope="col" className="py-1 text-right font-medium">Spread</th>
          </tr>
        </thead>
        <tbody>
          {result.matrix.map((row) => (
            <tr key={row.component} className="border-t border-[var(--border)]">
              <td className="py-1 pr-2">{row.label}</td>
              {insurers.map((name) => (
                <td key={name} className={`py-1 pr-2 text-right font-mono ${row.lowest.includes(name) && insurers.length > 1 ? 'font-semibold' : ''}`}>
                  {row.values[name] ?? '—'}
                  {row.lowest.includes(name) && row.values[name] && <span className="sr-only"> (lowest)</span>}
                </td>
              ))}
              <td className="py-1 text-right font-mono">{row.spread ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {result.quotes.map((q) => (
        <div key={q.insurer} className="flex flex-col gap-1">
          {q.issues.map((i) => (
            <p key={i.message} className="text-xs">
              <span className="font-medium">{q.insurer}:</span> {i.message}
            </p>
          ))}
          {q.comparison && <ComparisonTable rows={q.comparison} caption={`${q.insurer} against ${q.plan?.name ?? 'its plan'}`} />}
        </div>
      ))}
      <Explanation text={result.explanation} />
      <Warnings warnings={result.warnings} />
    </section>
  )
}

// --- documents -----------------------------------------------------------------------------

function DocumentCheck() {
  const docsQuery = useValidationDocuments()
  const fieldsQuery = useQuery({ queryKey: ['ai-document-fields'], queryFn: listDocumentFields, staleTime: Infinity })
  const [chosen, setChosen] = useState<Record<string, DocumentRole | ''>>({})
  const [reference, setReference] = useState('')
  const [notApplicable, setNotApplicable] = useState('')
  const [useModel, setUseModel] = useState(true)
  const [progress, setProgress] = useState<AIExecution | null>(null)
  const ref = parseReference(reference)
  const ids = Object.keys(chosen)
  const run = useMutation({
    mutationFn: () =>
      validateDocuments(
        {
          documents: ids.map((id) => ({ source_id: id, role: chosen[id] || undefined })),
          reference: ref.value,
          not_applicable: notApplicable.split(',').map((s) => s.trim()).filter(Boolean),
          use_model: useModel,
        },
        { onProgress: setProgress },
      ),
    onSettled: () => setProgress(null),
  })
  const docs = docsQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <form
        className="flex max-w-4xl flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          run.mutate()
        }}
      >
        <fieldset className="flex flex-col gap-1">
          <legend className="text-sm font-medium">Documents (up to six)</legend>
          {docsQuery.isLoading ? (
            <p className="text-xs text-[var(--muted-foreground)]">Loading…</p>
          ) : docs.length === 0 ? (
            <p className="text-xs text-[var(--muted-foreground)]">
              No documents to validate yet. Upload them in the Knowledge tab with a type such as "Policy schedule (to validate)".
            </p>
          ) : (
            docs.map((s) => (
              <label key={s.id} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={s.id in chosen}
                  disabled={!(s.id in chosen) && ids.length >= 6}
                  onChange={(e) =>
                    setChosen((prev) => {
                      const next = { ...prev }
                      if (e.target.checked) next[s.id] = ''
                      else delete next[s.id]
                      return next
                    })
                  }
                />
                {s.title} <span className="text-xs text-[var(--muted-foreground)]">({DOC_TYPE_LABEL[s.doc_type]})</span>
              </label>
            ))
          )}
        </fieldset>
        <FormField
          id="ai-doc-reference"
          label="Authorized values"
          error={ref.error}
          helper='One per line as "field.key: value" (or a JSON object). These are what the documents should say.'
        >
          {(field) => (
            <Textarea
              {...field}
              rows={8}
              className="font-mono text-xs"
              placeholder={'insured.name: Ramesh Kumar Sharma\nvehicle.registration_number: MH12AB1234\npolicy.number: 3001/MC/2026/000123'}
              value={reference}
              onChange={(e) => setReference(e.target.value)}
            />
          )}
        </FormField>
        <details className="text-xs">
          <summary className="cursor-pointer text-[var(--muted-foreground)]">Field keys</summary>
          <ul className="mt-1 grid gap-1 sm:grid-cols-2">
            {(fieldsQuery.data ?? []).map((f) => (
              <li key={f.key}>
                <span className="font-mono">{f.key}</span> <span className="text-[var(--muted-foreground)]">{f.label}</span>
              </li>
            ))}
          </ul>
        </details>
        <FormField id="ai-doc-not-applicable" label="Fields that do not apply" helper="Comma-separated field keys.">
          {(field) => <Input {...field} value={notApplicable} onChange={(e) => setNotApplicable(e.target.value)} />}
        </FormField>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={useModel} onChange={(e) => setUseModel(e.target.checked)} />
          Let the AI look for fields the labels did not find (slower; its finds are checked against the page)
        </label>
        <FormError>{ref.error ?? (run.isError ? errorText(run.error, 'The check could not be run') : null)}</FormError>
        <div>
          <Button type="submit" disabled={run.isPending || !ids.length || !!ref.error}>
            {run.isPending ? 'Checking…' : 'Validate documents'}
          </Button>
        </div>
        <Progress execution={progress} />
      </form>
      {run.data && <DocumentReport result={run.data} />}
    </div>
  )
}

export function DocumentReport({ result }: { result: DocumentValidationResult & { warnings?: string[] } }) {
  const [filter, setFilter] = useState<FieldResult | ''>('')
  const overall = OVERALL[result.overall]
  const rows = result.fields.filter((r) => !filter || r.result === filter)
  return (
    <section aria-label="Document validation result" className="flex flex-col gap-3" data-testid="ai-document-report">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={overall.tone}>{overall.label}</Badge>
        {(Object.keys(result.summary) as FieldResult[])
          .filter((k) => result.summary[k])
          .map((k) => (
            <span key={k} className="text-xs">
              {FIELD_RESULT_LABEL[k]}: {result.summary[k]}
            </span>
          ))}
      </div>
      <ul className="text-xs text-[var(--muted-foreground)]">
        {result.documents.map((d) => (
          <li key={d.source_id}>
            {d.title}: {d.pages} page(s), {d.fields_found} field(s) found
            {d.unreadable_pages.length > 0 && `, unreadable pages ${d.unreadable_pages.join(', ')}`}
          </li>
        ))}
      </ul>
      {result.inconsistencies.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold">Different across documents</h4>
          <ul className="list-disc pl-5 text-sm">
            {result.inconsistencies.map((x) => (
              <li key={x.field}>
                {x.label}: {x.values.map((v) => `${v.value} (${v.document}${v.page ? `, page ${v.page}` : ''})`).join(' · ')}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="w-60">
        <Select aria-label="Show results" value={filter} onChange={(e) => setFilter(e.target.value as FieldResult | '')}>
          <option value="">All results</option>
          {(Object.keys(FIELD_RESULT_LABEL) as FieldResult[]).map((k) => (
            <option key={k} value={k}>
              {FIELD_RESULT_LABEL[k]}
            </option>
          ))}
        </Select>
      </div>
      <div className="overflow-x-auto rounded-[var(--radius-card)] border border-[var(--border)]">
        <table className="w-full text-sm" data-testid="ai-document-fields">
          <thead className="bg-[var(--muted)] text-left text-xs text-[var(--muted-foreground)]">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">Field</th>
              <th scope="col" className="px-3 py-2 font-medium">Document</th>
              <th scope="col" className="px-3 py-2 font-medium">Found</th>
              <th scope="col" className="px-3 py-2 font-medium">Expected</th>
              <th scope="col" className="px-3 py-2 font-medium">Result</th>
              <th scope="col" className="px-3 py-2 font-medium">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.source_id}-${r.field}`} className="border-t border-[var(--border)] align-top">
                <td className="px-3 py-2">{r.label}</td>
                <td className="px-3 py-2 text-xs">
                  {r.document}
                  {r.page ? `, page ${r.page}` : ''}
                </td>
                <td className="px-3 py-2 font-mono text-xs">{r.found ?? '—'}</td>
                <td className="px-3 py-2 font-mono text-xs">{r.expected ?? '—'}</td>
                <td className="px-3 py-2">
                  <Badge tone={FIELD_RESULT_TONE[r.result]}>{FIELD_RESULT_LABEL[r.result]}</Badge>
                  {r.difference && <p className="mt-1 text-xs">{r.difference}</p>}
                </td>
                <td className="px-3 py-2 text-xs text-[var(--muted-foreground)]">
                  {r.confidence && <p>{r.confidence}</p>}
                  {r.note && <p>{r.note}</p>}
                  {r.evidence && <p className="font-mono">“{r.evidence}”</p>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Warnings warnings={result.warnings} />
    </section>
  )
}
