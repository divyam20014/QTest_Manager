import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'

import {
  COMPONENT_LABEL,
  type Calculation,
  type PlanVersionDraft,
  type PremiumPlan,
  type PremiumPlanDetail,
  type PremiumPlanVersion,
  checkPlanDefinition,
  createPlanVersion,
  createPremiumPlan,
  deletePlanVersion,
  getPremiumPlan,
  listPremiumPlans,
  planVersionAction,
  tryPlanVersion,
  updatePlanVersion,
} from '@/api/aiInsurance'
import { type Condition, listSources } from '@/api/aiKnowledge'
import { hasPermission } from '@/api/auth'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'

import { VERSION_STATUS_LABEL, VERSION_STATUS_TONE, errorText, parseJson, useDebounced } from './ruleHelpers'
import { ConditionField } from './ruleShared'

// ADR-232: premium plans. A version holds the rate tables, formula steps and rounding the
// premium engine calculates from, and is approved like an insurance rule. Agents calculate
// only from approved versions; a missing input or rate makes the result "incomplete".

const STARTER_DEFINITION = JSON.stringify(
  {
    rounding: { places: 2, mode: 'half_up' },
    inputs: [
      { name: 'vehicle.idv', type: 'money', label: 'IDV' },
      { name: 'vehicle.cubic_capacity', type: 'number', label: 'Engine capacity (cc)' },
    ],
    tables: [
      {
        key: 'tp_premium',
        label: 'TP premium by engine capacity',
        columns: [{ input: 'vehicle.cubic_capacity', match: 'range' }],
        rows: [
          { keys: [['0', '1000']], value: '2094' },
          { keys: [['1000', null]], value: '3416' },
        ],
      },
    ],
    steps: [
      { key: 'od', label: 'Own damage premium', component: 'od', expr: { mul: [{ input: 'vehicle.idv' }, { pct: { num: '3.1' } }] } },
      { key: 'tp', label: 'Third party premium', component: 'tp', expr: { table: 'tp_premium' } },
      { key: 'net', label: 'Net premium', expr: { add: [{ step: 'od' }, { step: 'tp' }] } },
      { key: 'gst', label: 'GST at 18%', component: 'gst', expr: { mul: [{ step: 'net' }, { pct: { num: '18' } }] } },
      { key: 'total', label: 'Total premium', component: 'total', expr: { add: [{ step: 'net' }, { step: 'gst' }] }, round: { places: 0, mode: 'half_up' } },
    ],
  },
  null,
  2,
)

export function PremiumPlansPanel() {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'ai.rules.manage')
  const [awaiting, setAwaiting] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const plansQuery = useQuery({
    queryKey: ['ai-premium-plans', awaiting],
    queryFn: () => listPremiumPlans({ awaiting_approval: awaiting }),
  })
  const plans = plansQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <p className="max-w-3xl text-sm text-[var(--muted-foreground)]">
        A premium plan holds one insurer product's rate tables, formula and rounding. The premium validation agent calculates
        expected premiums only from approved plans, so it never estimates a rate.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={awaiting} onChange={(e) => setAwaiting(e.target.checked)} />
          Waiting for approval
        </label>
        {canManage && (
          <Button className="ml-auto" onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" className="size-4" /> New premium plan
          </Button>
        )}
      </div>
      {plansQuery.isError ? (
        <ErrorState error={plansQuery.error} onRetry={() => plansQuery.refetch()} />
      ) : plansQuery.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading premium plans…</p>
      ) : plans.length === 0 ? (
        <EmptyState
          title={awaiting ? 'No plans match' : 'No premium plans yet'}
          description={
            awaiting
              ? 'Try another filter.'
              : 'Plans are written and approved by your team. Until a plan is approved, premium checks report the expected premium as incomplete.'
          }
          variant={awaiting ? 'filtered' : 'empty'}
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-[var(--border)]">
          <table className="w-full text-sm" data-testid="ai-premium-plans-table">
            <thead className="bg-[var(--muted)] text-left text-xs text-[var(--muted-foreground)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Plan</th>
                <th scope="col" className="px-3 py-2 font-medium">Insurer and product</th>
                <th scope="col" className="px-3 py-2 font-medium">In force today</th>
                <th scope="col" className="px-3 py-2 font-medium">Being changed</th>
              </tr>
            </thead>
            <tbody>
              {plans.map((p) => (
                <tr key={p.id} className="border-t border-[var(--border)]">
                  <td className="px-3 py-2">
                    <button type="button" className="text-left text-[var(--link)] hover:underline" onClick={() => setOpenId(p.id)}>
                      {p.name}
                    </button>
                    <p className="font-mono text-xs text-[var(--muted-foreground)]">{p.key}</p>
                  </td>
                  <td className="px-3 py-2 text-xs">{[p.insurer, p.product].filter(Boolean).join(' · ') || '—'}</td>
                  <td className="px-3 py-2 text-xs">
                    {p.current_version ? `Version ${p.current_version}` : <span className="text-[var(--muted-foreground)]">None</span>}
                  </td>
                  <td className="px-3 py-2">
                    {p.open_status ? (
                      <Badge tone={VERSION_STATUS_TONE[p.open_status]}>
                        v{p.open_version} {VERSION_STATUS_LABEL[p.open_status].toLowerCase()}
                      </Badge>
                    ) : (
                      <span className="text-xs text-[var(--muted-foreground)]">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <NewPlanDialog open={creating} onClose={() => setCreating(false)} onCreated={(id) => setOpenId(id)} />
      <PlanDialog planId={openId} onClose={() => setOpenId(null)} />
    </div>
  )
}

function NewPlanDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: string) => void }) {
  const queryClient = useQueryClient()
  const [key, setKey] = useState('')
  const [name, setName] = useState('')
  const [insurer, setInsurer] = useState('')
  const [product, setProduct] = useState('')
  const save = useMutation({
    mutationFn: () =>
      createPremiumPlan({ key: key.trim(), name: name.trim(), insurer: insurer.trim() || undefined, product: product.trim() || undefined }),
    onSuccess: (plan) => {
      void queryClient.invalidateQueries({ queryKey: ['ai-premium-plans'] })
      close()
      onCreated(plan.id)
    },
  })
  function close() {
    setKey('')
    setName('')
    setInsurer('')
    setProduct('')
    save.reset()
    onClose()
  }
  return (
    <Dialog open={open} onClose={close} title="New premium plan">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        <FormField id="ai-plan-key" label="Key" required helper="Lower case, for example acme_private_car. Agents and checks use it.">
          {(field) => <Input {...field} value={key} maxLength={80} onChange={(e) => setKey(e.target.value)} />}
        </FormField>
        <FormField id="ai-plan-name" label="Name" required>
          {(field) => <Input {...field} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField id="ai-plan-insurer" label="Insurer">
            {(field) => <Input {...field} value={insurer} maxLength={120} onChange={(e) => setInsurer(e.target.value)} />}
          </FormField>
          <FormField id="ai-plan-product" label="Product">
            {(field) => <Input {...field} value={product} maxLength={120} onChange={(e) => setProduct(e.target.value)} />}
          </FormField>
        </div>
        <FormError>{save.isError ? errorText(save.error, 'The plan could not be created') : null}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" disabled={!/^[a-z][a-z0-9_.-]+$/.test(key.trim()) || !name.trim() || save.isPending}>
            Create plan
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

function PlanDialog({ planId, onClose }: { planId: string | null; onClose: () => void }) {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'ai.rules.manage')
  const canApprove = hasPermission(user, 'ai.rules.approve')
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [editing, setEditing] = useState<{ version?: PremiumPlanVersion; copyFrom?: PremiumPlanVersion } | null>(null)
  const [trying, setTrying] = useState<PremiumPlanVersion | null>(null)
  const [rejecting, setRejecting] = useState<PremiumPlanVersion | null>(null)
  const [note, setNote] = useState('')
  const detailQuery = useQuery({ queryKey: ['ai-premium-plan', planId], queryFn: () => getPremiumPlan(planId!), enabled: !!planId })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['ai-premium-plans'] })
    void queryClient.invalidateQueries({ queryKey: ['ai-premium-plan', planId] })
  }
  const act = useMutation({
    mutationFn: ({ version, action, note }: { version: PremiumPlanVersion; action: 'submit' | 'approve' | 'reject' | 'retire'; note?: string }) =>
      planVersionAction(planId!, version.id, action, note),
    onSuccess: (_data, { action }) => {
      refresh()
      setRejecting(null)
      setNote('')
      showToast(
        'success',
        { submit: 'Submitted for approval', approve: 'Version approved', reject: 'Version rejected', retire: 'Version retired' }[action],
      )
    },
  })
  const remove = useMutation({
    mutationFn: (version: PremiumPlanVersion) => deletePlanVersion(planId!, version.id),
    onSuccess: () => {
      refresh()
      showToast('success', 'Draft deleted')
    },
  })
  const plan = detailQuery.data
  const hasOpen = plan?.versions.some((v) => v.status === 'draft' || v.status === 'pending_approval')

  return (
    <Dialog open={!!planId} onClose={onClose} title={plan?.name ?? 'Premium plan'} className="max-w-4xl">
      {detailQuery.isError ? (
        <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
      ) : !plan ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : (
        <div className="flex flex-col gap-4 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            <span className="font-mono">{plan.key}</span>
            {plan.insurer ? ` · ${plan.insurer}` : ''}
            {plan.product ? ` · ${plan.product}` : ''}
          </p>
          {canManage && !hasOpen && (
            <div>
              <Button variant="outline" onClick={() => setEditing({ copyFrom: plan.versions[0] })}>
                <Plus aria-hidden="true" className="size-4" /> {plan.versions.length ? 'New version' : 'Write the first version'}
              </Button>
            </div>
          )}
          {plan.versions.length === 0 ? (
            <p className="text-xs text-[var(--muted-foreground)]">No versions yet.</p>
          ) : (
            <ol className="flex flex-col gap-3" data-testid="ai-plan-versions">
              {plan.versions.map((v) => (
                <li key={v.id} className="rounded-[var(--radius-control)] border border-[var(--border)] p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">Version {v.version}</span>
                    <Badge tone={VERSION_STATUS_TONE[v.status]}>{VERSION_STATUS_LABEL[v.status]}</Badge>
                    <span className="text-xs text-[var(--muted-foreground)]">
                      {v.effective_from} to {v.effective_to ?? 'no end date'}
                    </span>
                  </div>
                  <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-xs">
                    <dt className="text-[var(--muted-foreground)]">Applies when</dt>
                    <dd className="font-mono">{v.applicability_text ?? 'always'}</dd>
                    <dt className="text-[var(--muted-foreground)]">Calculates</dt>
                    <dd>{v.summary.components.map((c) => COMPONENT_LABEL[c]).join(', ')}</dd>
                    <dt className="text-[var(--muted-foreground)]">Inputs</dt>
                    <dd className="font-mono">{v.summary.inputs.join(', ') || '—'}</dd>
                    {v.knowledge_source_title && (
                      <>
                        <dt className="text-[var(--muted-foreground)]">Source</dt>
                        <dd>
                          {v.knowledge_source_title}
                          {v.source_page ? `, page ${v.source_page}` : ''}
                        </dd>
                      </>
                    )}
                    <dt className="text-[var(--muted-foreground)]">Written by</dt>
                    <dd>{v.created_by_name ?? '—'}</dd>
                    {v.decided_by_name && (
                      <>
                        <dt className="text-[var(--muted-foreground)]">Decided by</dt>
                        <dd>
                          {v.decided_by_name}
                          {v.decision_note ? ` — ${v.decision_note}` : ''}
                        </dd>
                      </>
                    )}
                  </dl>
                  <details className="mt-2 text-xs">
                    <summary className="cursor-pointer text-[var(--muted-foreground)]">Formula steps ({v.steps.length})</summary>
                    <StepsTable steps={v.steps.map((s) => ({ ...s }))} />
                  </details>
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button size="sm" variant="ghost" onClick={() => setTrying(v)}>
                      Try with inputs
                    </Button>
                    {canManage && v.status === 'draft' && (
                      <>
                        <Button size="sm" variant="ghost" onClick={() => setEditing({ version: v })}>
                          Edit
                        </Button>
                        <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate(v)}>
                          Delete
                        </Button>
                        <Button size="sm" disabled={act.isPending} onClick={() => act.mutate({ version: v, action: 'submit' })}>
                          Submit for approval
                        </Button>
                      </>
                    )}
                    {v.can_decide && (
                      <>
                        <Button size="sm" variant="outline" onClick={() => setRejecting(v)}>
                          Reject
                        </Button>
                        <Button size="sm" disabled={act.isPending} onClick={() => act.mutate({ version: v, action: 'approve' })}>
                          Approve
                        </Button>
                      </>
                    )}
                    {canApprove && v.status === 'approved' && (
                      <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => act.mutate({ version: v, action: 'retire' })}>
                        Retire
                      </Button>
                    )}
                  </div>
                  {rejecting?.id === v.id && (
                    <form
                      className="mt-2 flex flex-col gap-2"
                      onSubmit={(e) => {
                        e.preventDefault()
                        act.mutate({ version: v, action: 'reject', note })
                      }}
                    >
                      <FormField id={`ai-plan-reject-${v.id}`} label="Why is it rejected?" required>
                        {(field) => <Textarea {...field} value={note} onChange={(e) => setNote(e.target.value)} />}
                      </FormField>
                      <div className="flex gap-2">
                        <Button size="sm" type="submit" disabled={!note.trim() || act.isPending}>
                          Reject version
                        </Button>
                        <Button size="sm" type="button" variant="ghost" onClick={() => setRejecting(null)}>
                          Cancel
                        </Button>
                      </div>
                    </form>
                  )}
                </li>
              ))}
            </ol>
          )}
          <FormError>{act.isError || remove.isError ? errorText(act.error ?? remove.error, 'That did not work') : null}</FormError>
        </div>
      )}
      {plan && editing && (
        <PlanVersionEditor
          plan={plan}
          version={editing.version}
          copyFrom={editing.copyFrom}
          onClose={() => setEditing(null)}
          onSaved={() => {
            refresh()
            setEditing(null)
          }}
        />
      )}
      {plan && trying && <TryPlanDialog plan={plan} version={trying} onClose={() => setTrying(null)} />}
    </Dialog>
  )
}

function StepsTable({ steps }: { steps: { key: string; label: string; component: string | null; formula: string }[] }) {
  return (
    <table className="mt-1 w-full text-xs">
      <thead className="text-left text-[var(--muted-foreground)]">
        <tr>
          <th scope="col" className="py-1 pr-2 font-medium">Step</th>
          <th scope="col" className="py-1 pr-2 font-medium">Component</th>
          <th scope="col" className="py-1 font-medium">Formula</th>
        </tr>
      </thead>
      <tbody>
        {steps.map((s) => (
          <tr key={s.key} className="border-t border-[var(--border)] align-top">
            <td className="py-1 pr-2">{s.label}</td>
            <td className="py-1 pr-2">{s.component ? COMPONENT_LABEL[s.component as keyof typeof COMPONENT_LABEL] : '—'}</td>
            <td className="py-1 font-mono">{s.formula}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function PlanVersionEditor({
  plan,
  version,
  copyFrom,
  onClose,
  onSaved,
}: {
  plan: PremiumPlanDetail
  version?: PremiumPlanVersion
  copyFrom?: PremiumPlanVersion
  onClose: () => void
  onSaved: () => void
}) {
  const base = version ?? copyFrom
  const [definition, setDefinition] = useState(base ? JSON.stringify(base.definition, null, 2) : STARTER_DEFINITION)
  const [applicability, setApplicability] = useState(base?.applicability ? JSON.stringify(base.applicability, null, 2) : '')
  const [from, setFrom] = useState(() => version?.effective_from ?? new Date().toISOString().slice(0, 10))
  const [to, setTo] = useState(version?.effective_to ?? '')
  const [sourceId, setSourceId] = useState(base?.knowledge_source_id ?? '')
  const [page, setPage] = useState(base?.source_page ? String(base.source_page) : '')
  const [changeNote, setChangeNote] = useState(version?.change_note ?? '')
  const parsed = parseJson(definition)
  const debounced = useDebounced(definition)
  const debouncedParsed = parseJson(debounced)
  const check = useQuery({
    queryKey: ['ai-plan-definition-check', debounced],
    queryFn: () => checkPlanDefinition(debouncedParsed.value),
    enabled: !!debounced.trim() && !debouncedParsed.error,
  })
  const sourcesQuery = useQuery({
    queryKey: ['ai-knowledge-sources', 'approved-picker'],
    queryFn: () => listSources({ status: 'approved', page_size: 200 }),
  })
  const save = useMutation({
    mutationFn: () => {
      const body: PlanVersionDraft = {
        definition: JSON.parse(definition) as Record<string, unknown>,
        applicability: applicability.trim() ? (JSON.parse(applicability) as Condition) : null,
        effective_from: from,
        effective_to: to || null,
        knowledge_source_id: sourceId || null,
        source_page: page ? Number(page) : null,
        change_note: changeNote.trim() || null,
      }
      return version ? updatePlanVersion(plan.id, version.id, body) : createPlanVersion(plan.id, body)
    },
    onSuccess: onSaved,
  })
  const definitionError =
    parsed.error ?? (check.data && !check.data.valid ? `${check.data.error} (at ${check.data.path})` : undefined)
  const invalid = !definition.trim() || !!parsed.error || !!parseJson(applicability).error

  return (
    <Dialog open onClose={onClose} title={version ? `Edit version ${version.version}` : `New version of ${plan.name}`} className="max-w-4xl">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (!invalid) save.mutate()
        }}
      >
        <FormField
          id="ai-plan-definition"
          label="Plan definition"
          required
          error={definitionError}
          helper='JSON with "rounding", "inputs", "tables" and ordered "steps". Expressions: num, input, step, table, add, sub, mul, div, neg, pct, min, max, round, if. Exactly one step has the component "total".'
        >
          {(field) => (
            <Textarea {...field} rows={16} className="font-mono text-xs" value={definition} onChange={(e) => setDefinition(e.target.value)} />
          )}
        </FormField>
        {check.data?.valid && !parsed.error && (
          <div className="rounded-[var(--radius-control)] bg-[var(--muted)] p-2" data-testid="ai-plan-definition-reads">
            <p className="text-xs font-medium">
              Reads: {check.data.summary?.steps} step(s), {check.data.summary?.tables} table(s)
            </p>
            <StepsTable steps={check.data.steps} />
          </div>
        )}
        <ConditionField
          id="ai-plan-applicability"
          label="Applies when"
          helper="Optional. Used to choose this plan when a check does not name one."
          value={applicability}
          onChange={setApplicability}
        />
        <div className="grid gap-3 sm:grid-cols-4">
          <FormField id="ai-plan-from" label="In force from" required>
            {(field) => <Input {...field} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
          </FormField>
          <FormField id="ai-plan-to" label="Until">
            {(field) => <Input {...field} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
          </FormField>
          <FormField id="ai-plan-source" label="Source document" helper="It must be approved first.">
            {(field) => (
              <Select {...field} value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
                <option value="">None</option>
                {(sourcesQuery.data?.items ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField id="ai-plan-page" label="Page">
            {(field) => <Input {...field} type="number" min={1} value={page} onChange={(e) => setPage(e.target.value)} />}
          </FormField>
        </div>
        <FormField id="ai-plan-note" label="What changed">
          {(field) => <Input {...field} value={changeNote} maxLength={2000} onChange={(e) => setChangeNote(e.target.value)} />}
        </FormField>
        <FormError>{save.isError ? errorText(save.error, 'The version could not be saved') : null}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={invalid || !from || save.isPending}>
            Save draft
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

export function CalculationView({ calculation }: { calculation: Calculation }) {
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="ai-plan-calculation">
      <p className="text-sm">
        {calculation.status === 'complete' ? (
          <>
            Total premium <span className="font-semibold">{calculation.total}</span>
          </>
        ) : (
          <span className="text-[var(--warning-foreground,inherit)]">
            Incomplete: no expected total.
            {calculation.missing_inputs.length > 0 && ` Missing: ${calculation.missing_inputs.join(', ')}.`}
            {calculation.invalid_inputs.length > 0 && ` Not valid: ${calculation.invalid_inputs.join(', ')}.`}
          </span>
        )}
      </p>
      <table className="w-full">
        <thead className="text-left text-[var(--muted-foreground)]">
          <tr>
            <th scope="col" className="py-1 pr-2 font-medium">Step</th>
            <th scope="col" className="py-1 pr-2 text-right font-medium">Value</th>
            <th scope="col" className="py-1 font-medium">Formula</th>
          </tr>
        </thead>
        <tbody>
          {calculation.steps.map((s) => (
            <tr key={s.key} className="border-t border-[var(--border)] align-top">
              <td className="py-1 pr-2">{s.label}</td>
              <td className="py-1 pr-2 text-right font-mono">
                {s.status === 'ok' ? s.value : s.status === 'not_applicable' ? 'n/a' : '—'}
              </td>
              <td className="py-1">
                <span className="font-mono">{s.formula}</span>
                {s.note && <p className="text-[var(--muted-foreground)]">{s.note}</p>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TryPlanDialog({ plan, version, onClose }: { plan: PremiumPlan; version: PremiumPlanVersion; onClose: () => void }) {
  const [inputs, setInputs] = useState(JSON.stringify(Object.fromEntries(version.summary.inputs.map((n) => [n, null])), null, 2))
  const parsed = parseJson(inputs)
  const run = useMutation({
    mutationFn: () => tryPlanVersion(plan.id, version.id, (parsed.value ?? {}) as Record<string, unknown>),
  })
  return (
    <Dialog open onClose={onClose} title={`Try version ${version.version}`} className="max-w-2xl">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (!parsed.error) run.mutate()
        }}
      >
        <FormField id="ai-plan-try-inputs" label="Inputs (JSON)" error={parsed.error} helper="An input left null counts as not given. Write amounts as text.">
          {(field) => <Textarea {...field} rows={8} className="font-mono text-xs" value={inputs} onChange={(e) => setInputs(e.target.value)} />}
        </FormField>
        <FormError>{run.isError ? errorText(run.error, 'The version could not be tried') : null}</FormError>
        {run.data && (
          <div aria-live="polite">
            <CalculationView calculation={run.data} />
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button type="submit" disabled={!!parsed.error || run.isPending}>
            Calculate
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}
