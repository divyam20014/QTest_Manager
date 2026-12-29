import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import {
  type Condition,
  type InsuranceRule,
  type OutcomeOnFail,
  RULE_CATEGORY_LABEL,
  type RuleCategory,
  type RuleResult,
  type RuleResultItem,
  type RuleVersion,
  type RuleVersionDraft,
  createRule,
  createRuleVersion,
  deleteRuleVersion,
  evaluateRules,
  getRule,
  listRules,
  listSources,
  listSuggestedFacts,
  ruleVersionAction,
  tryRuleVersion,
  updateRuleVersion,
} from '@/api/aiKnowledge'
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

import { PremiumPlansPanel } from './PremiumPlansPanel'
import { VERSION_STATUS_LABEL, VERSION_STATUS_TONE, errorText, parseJson } from './ruleHelpers'
import { ConditionField } from './ruleShared'

// ADR-230: insurance rules. Each rule has versions; a version says when the rule applies and
// what must hold, is tested on sample facts, submitted, and approved by someone other than its
// author. Evaluation is deterministic: a missing fact makes a result "incomplete", never a guess.

const RESULT_LABEL: Record<RuleResult, string> = {
  pass: 'Pass',
  fail: 'Fail',
  refer: 'Refer to underwriter',
  warn: 'Warning',
  not_applicable: 'Does not apply',
  incomplete: 'Incomplete',
  no_approved_version: 'No approved version',
}
const RESULT_TONE: Record<RuleResult, 'neutral' | 'positive' | 'warning' | 'critical' | 'info'> = {
  pass: 'positive',
  fail: 'critical',
  refer: 'warning',
  warn: 'warning',
  not_applicable: 'neutral',
  incomplete: 'info',
  no_approved_version: 'neutral',
}
const OUTCOME_LABEL: Record<OutcomeOnFail, string> = {
  fail: 'Fail',
  refer: 'Refer to underwriter',
  warn: 'Warning',
}
const EXAMPLE_REQUIREMENT = JSON.stringify(
  { all: [{ fact: 'driver.has_valid_licence', op: 'eq', value: true }] },
  null,
  2,
)

export function RulesTab() {
  const [view, setView] = useState<'rules' | 'plans'>('rules')
  return (
    <div className="flex flex-col gap-4">
      <div role="group" aria-label="Show" className="flex gap-1">
        <Button size="sm" variant={view === 'rules' ? 'default' : 'ghost'} aria-pressed={view === 'rules'} onClick={() => setView('rules')}>
          Insurance rules
        </Button>
        <Button size="sm" variant={view === 'plans' ? 'default' : 'ghost'} aria-pressed={view === 'plans'} onClick={() => setView('plans')}>
          Premium plans
        </Button>
      </div>
      {view === 'rules' ? <RulesView /> : <PremiumPlansPanel />}
    </div>
  )
}

function RulesView() {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'ai.rules.manage')
  const [category, setCategory] = useState('')
  const [awaiting, setAwaiting] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const rulesQuery = useQuery({
    queryKey: ['ai-rules', category, awaiting],
    queryFn: () => listRules({ category: category || undefined, awaiting_approval: awaiting }),
  })
  const rules = rulesQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <EvaluatePanel />
      <div className="flex flex-wrap items-end gap-2">
        <div className="w-48">
          <Select aria-label="Rule category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {Object.entries(RULE_CATEGORY_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={awaiting} onChange={(e) => setAwaiting(e.target.checked)} />
          Waiting for approval
        </label>
        {canManage && (
          <Button className="ml-auto" onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" className="size-4" /> New rule
          </Button>
        )}
      </div>
      {rulesQuery.isError ? (
        <ErrorState error={rulesQuery.error} onRetry={() => rulesQuery.refetch()} />
      ) : rulesQuery.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading rules…</p>
      ) : rules.length === 0 ? (
        <EmptyState
          title={category || awaiting ? 'No rules match' : 'No insurance rules yet'}
          description={
            category || awaiting
              ? 'Try another filter.'
              : 'Rules are entered and approved by your team. Until a rule is approved, agents report it as missing instead of guessing.'
          }
          variant={category || awaiting ? 'filtered' : 'empty'}
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-[var(--border)]">
          <table className="w-full text-sm" data-testid="ai-rules-table">
            <thead className="bg-[var(--muted)] text-left text-xs text-[var(--muted-foreground)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Rule</th>
                <th scope="col" className="px-3 py-2 font-medium">Category</th>
                <th scope="col" className="px-3 py-2 font-medium">In force today</th>
                <th scope="col" className="px-3 py-2 font-medium">Being changed</th>
              </tr>
            </thead>
            <tbody>
              {rules.map((r) => (
                <tr key={r.id} className="border-t border-[var(--border)]">
                  <td className="px-3 py-2">
                    <button type="button" className="text-left text-[var(--link)] hover:underline" onClick={() => setOpenId(r.id)}>
                      {r.name}
                    </button>
                    <p className="font-mono text-xs text-[var(--muted-foreground)]">{r.key}</p>
                  </td>
                  <td className="px-3 py-2 text-xs">{RULE_CATEGORY_LABEL[r.category]}</td>
                  <td className="px-3 py-2 text-xs">
                    {r.current_version ? `Version ${r.current_version}` : <span className="text-[var(--muted-foreground)]">None</span>}
                  </td>
                  <td className="px-3 py-2">
                    {r.open_status ? (
                      <Badge tone={VERSION_STATUS_TONE[r.open_status]}>
                        v{r.open_version} {VERSION_STATUS_LABEL[r.open_status].toLowerCase()}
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
      <NewRuleDialog open={creating} onClose={() => setCreating(false)} onCreated={(id) => setOpenId(id)} />
      <RuleDialog ruleId={openId} onClose={() => setOpenId(null)} />
    </div>
  )
}

// --- evaluate -----------------------------------------------------------------------------

function EvaluatePanel() {
  const [facts, setFacts] = useState('{\n  "owner.type": "individual"\n}')
  const [asOf, setAsOf] = useState('')
  const parsed = parseJson(facts)
  const run = useMutation({
    mutationFn: () => evaluateRules({ facts: (parsed.value ?? {}) as Record<string, unknown>, as_of: asOf || undefined }),
  })

  return (
    <details className="rounded-[var(--radius-card)] border border-[var(--border)] p-3">
      <summary className="cursor-pointer text-sm font-semibold">Check facts against the approved rules</summary>
      <form
        className="mt-3 flex flex-col gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault()
          if (!parsed.error) run.mutate()
        }}
      >
        <FormField id="ai-rules-facts" label="Facts (JSON)" error={parsed.error} helper='For example {"vehicle.age_years": 7, "driver.has_valid_licence": true}'>
          {(field) => <Textarea {...field} rows={5} className="font-mono text-xs" value={facts} onChange={(e) => setFacts(e.target.value)} />}
        </FormField>
        <div className="flex items-end gap-2">
          <FormField id="ai-rules-asof" label="As of" helper="Leave empty for today.">
            {(field) => <Input {...field} type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />}
          </FormField>
          <Button type="submit" variant="outline" disabled={!!parsed.error || run.isPending}>
            {run.isPending ? 'Checking…' : 'Check'}
          </Button>
        </div>
        <FormError>{run.isError ? errorText(run.error, 'The rules could not be checked') : null}</FormError>
      </form>
      {run.data && (
        <ul className="mt-3 flex flex-col gap-2" data-testid="ai-rules-results" aria-live="polite">
          {run.data.results.length === 0 && <li className="text-sm text-[var(--muted-foreground)]">There are no rules yet.</li>}
          {run.data.results.map((r) => (
            <ResultRow key={r.rule_key} result={r} />
          ))}
        </ul>
      )}
    </details>
  )
}

function ResultRow({ result }: { result: RuleResultItem }) {
  return (
    <li className="rounded-[var(--radius-control)] border border-[var(--border)] p-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={RESULT_TONE[result.result]}>{RESULT_LABEL[result.result]}</Badge>
        <span className="font-medium">{result.rule_name}</span>
        {result.version && <span className="text-xs text-[var(--muted-foreground)]">version {result.version}</span>}
      </div>
      {result.message && <p className="mt-1 text-xs">{result.message}</p>}
      {result.citation && (
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
          Source: {result.citation.title ?? 'document'}
          {result.citation.page ? `, page ${result.citation.page}` : ''}
        </p>
      )}
    </li>
  )
}

// --- new rule -----------------------------------------------------------------------------

function NewRuleDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: string) => void }) {
  const queryClient = useQueryClient()
  const [key, setKey] = useState('')
  const [name, setName] = useState('')
  const [category, setCategory] = useState<RuleCategory>('eligibility')
  const [description, setDescription] = useState('')
  const save = useMutation({
    mutationFn: () => createRule({ key: key.trim(), name: name.trim(), category, description: description.trim() || undefined }),
    onSuccess: (rule) => {
      void queryClient.invalidateQueries({ queryKey: ['ai-rules'] })
      close()
      onCreated(rule.id)
    },
  })
  function close() {
    setKey('')
    setName('')
    setDescription('')
    save.reset()
    onClose()
  }
  return (
    <Dialog open={open} onClose={close} title="New insurance rule" className="max-w-lg">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        <FormField id="ai-rule-name" label="Name" required>
          {(field) => <Input {...field} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
        </FormField>
        <FormField id="ai-rule-key" label="Key" required helper="Lower case, for example cpa.owner_driver. Agents and reports refer to the rule by it.">
          {(field) => <Input {...field} className="font-mono" value={key} maxLength={80} onChange={(e) => setKey(e.target.value)} />}
        </FormField>
        <FormField id="ai-rule-category" label="Category" required>
          {(field) => (
            <Select {...field} value={category} onChange={(e) => setCategory(e.target.value as RuleCategory)}>
              {Object.entries(RULE_CATEGORY_LABEL).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField id="ai-rule-description" label="Description">
          {(field) => <Textarea {...field} value={description} onChange={(e) => setDescription(e.target.value)} />}
        </FormField>
        <FormError>{save.isError ? errorText(save.error, 'The rule could not be created') : null}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" disabled={!key.trim() || !name.trim() || save.isPending}>
            Create rule
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

// --- rule detail --------------------------------------------------------------------------

function RuleDialog({ ruleId, onClose }: { ruleId: string | null; onClose: () => void }) {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'ai.rules.manage')
  const canApprove = hasPermission(user, 'ai.rules.approve')
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [editing, setEditing] = useState<{ version?: RuleVersion; copyFrom?: RuleVersion } | null>(null)
  const [testing, setTesting] = useState<RuleVersion | null>(null)
  const [rejecting, setRejecting] = useState<RuleVersion | null>(null)
  const [note, setNote] = useState('')
  const detailQuery = useQuery({ queryKey: ['ai-rule', ruleId], queryFn: () => getRule(ruleId!), enabled: !!ruleId })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['ai-rules'] })
    void queryClient.invalidateQueries({ queryKey: ['ai-rule', ruleId] })
  }
  const act = useMutation({
    mutationFn: ({ version, action, note }: { version: RuleVersion; action: 'submit' | 'approve' | 'reject' | 'retire'; note?: string }) =>
      ruleVersionAction(ruleId!, version.id, action, note),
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
    mutationFn: (version: RuleVersion) => deleteRuleVersion(ruleId!, version.id),
    onSuccess: () => {
      refresh()
      showToast('success', 'Draft deleted')
    },
  })
  const rule = detailQuery.data
  const hasOpen = rule?.versions.some((v) => v.status === 'draft' || v.status === 'pending_approval')

  return (
    <Dialog open={!!ruleId} onClose={onClose} title={rule?.name ?? 'Rule'} className="max-w-3xl">
      {detailQuery.isError ? (
        <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
      ) : !rule ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : (
        <div className="flex flex-col gap-4 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            <span className="font-mono">{rule.key}</span> · {RULE_CATEGORY_LABEL[rule.category]}
          </p>
          {rule.description && <p>{rule.description}</p>}
          {canManage && !hasOpen && (
            <div>
              <Button variant="outline" onClick={() => setEditing({ copyFrom: rule.versions[0] })}>
                <Plus aria-hidden="true" className="size-4" /> {rule.versions.length ? 'New version' : 'Write the first version'}
              </Button>
            </div>
          )}
          {rule.versions.length === 0 ? (
            <p className="text-xs text-[var(--muted-foreground)]">No versions yet.</p>
          ) : (
            <ol className="flex flex-col gap-3" data-testid="ai-rule-versions">
              {rule.versions.map((v) => (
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
                    <dt className="text-[var(--muted-foreground)]">Requires</dt>
                    <dd className="font-mono">{v.requirement_text}</dd>
                    <dt className="text-[var(--muted-foreground)]">Otherwise</dt>
                    <dd>
                      {OUTCOME_LABEL[v.outcome_on_fail]}: {v.message}
                    </dd>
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
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button size="sm" variant="ghost" onClick={() => setTesting(v)}>
                      Try with facts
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
                      <FormField id={`ai-reject-${v.id}`} label="Why is it rejected?" required>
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
      {rule && editing && (
        <VersionEditor
          rule={rule}
          version={editing.version}
          copyFrom={editing.copyFrom}
          onClose={() => setEditing(null)}
          onSaved={() => {
            refresh()
            setEditing(null)
          }}
        />
      )}
      {rule && testing && <TryDialog rule={rule} version={testing} onClose={() => setTesting(null)} />}
    </Dialog>
  )
}

// --- version editor -----------------------------------------------------------------------

function VersionEditor({
  rule,
  version,
  copyFrom,
  onClose,
  onSaved,
}: {
  rule: InsuranceRule
  version?: RuleVersion
  copyFrom?: RuleVersion
  onClose: () => void
  onSaved: () => void
}) {
  const base = version ?? copyFrom
  const [applicability, setApplicability] = useState(base?.applicability ? JSON.stringify(base.applicability, null, 2) : '')
  const [requirement, setRequirement] = useState(base ? JSON.stringify(base.requirement, null, 2) : EXAMPLE_REQUIREMENT)
  const [outcome, setOutcome] = useState<OutcomeOnFail>(base?.outcome_on_fail ?? 'refer')
  const [message, setMessage] = useState(base?.message ?? '')
  const [from, setFrom] = useState(() => version?.effective_from ?? new Date().toISOString().slice(0, 10))
  const [to, setTo] = useState(version?.effective_to ?? '')
  const [sourceId, setSourceId] = useState(base?.knowledge_source_id ?? '')
  const [page, setPage] = useState(base?.source_page ? String(base.source_page) : '')
  const [changeNote, setChangeNote] = useState(version?.change_note ?? '')
  const factsQuery = useQuery({ queryKey: ['ai-rule-facts'], queryFn: listSuggestedFacts, staleTime: Infinity })
  const sourcesQuery = useQuery({
    queryKey: ['ai-knowledge-sources', 'approved-picker'],
    queryFn: () => listSources({ status: 'approved', page_size: 200 }),
  })
  const save = useMutation({
    mutationFn: () => {
      const body: RuleVersionDraft = {
        applicability: applicability.trim() ? (JSON.parse(applicability) as Condition) : null,
        requirement: JSON.parse(requirement) as Condition,
        outcome_on_fail: outcome,
        message: message.trim(),
        effective_from: from,
        effective_to: to || null,
        knowledge_source_id: sourceId || null,
        source_page: page ? Number(page) : null,
        change_note: changeNote.trim() || null,
      }
      return version ? updateRuleVersion(rule.id, version.id, body) : createRuleVersion(rule.id, body)
    },
    onSuccess: onSaved,
  })
  const invalid = !!parseJson(applicability).error || !!parseJson(requirement).error || !requirement.trim()

  return (
    <Dialog open onClose={onClose} title={version ? `Edit version ${version.version}` : `New version of ${rule.name}`} className="max-w-3xl">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (!invalid) save.mutate()
        }}
      >
        <ConditionField
          id="ai-rule-applicability"
          label="Applies when"
          helper="Optional. Leave empty if the rule always applies."
          value={applicability}
          onChange={setApplicability}
        />
        <ConditionField
          id="ai-rule-requirement"
          label="Requires"
          required
          helper='Use "all", "any", "not" and tests like {"fact": "vehicle.age_years", "op": "lte", "value": 15}. Operators: eq, ne, lt, lte, gt, gte, in, not_in, between, exists, not_exists, contains.'
          value={requirement}
          onChange={setRequirement}
        />
        <details className="text-xs">
          <summary className="cursor-pointer text-[var(--muted-foreground)]">Suggested fact names</summary>
          <ul className="mt-1 grid gap-1 sm:grid-cols-2">
            {(factsQuery.data ?? []).map((f) => (
              <li key={f.name}>
                <span className="font-mono">{f.name}</span> <span className="text-[var(--muted-foreground)]">({f.type}) {f.description}</span>
              </li>
            ))}
          </ul>
        </details>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField id="ai-rule-outcome" label="When it does not hold" required>
            {(field) => (
              <Select {...field} value={outcome} onChange={(e) => setOutcome(e.target.value as OutcomeOnFail)}>
                {Object.entries(OUTCOME_LABEL).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
          <div className="grid grid-cols-2 gap-2">
            <FormField id="ai-rule-from" label="In force from" required>
              {(field) => <Input {...field} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
            </FormField>
            <FormField id="ai-rule-to" label="Until">
              {(field) => <Input {...field} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
            </FormField>
          </div>
        </div>
        <FormField id="ai-rule-message" label="Message" required helper="Shown when the rule fails, refers or warns.">
          {(field) => <Textarea {...field} value={message} maxLength={2000} onChange={(e) => setMessage(e.target.value)} />}
        </FormField>
        <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
          <FormField id="ai-rule-source" label="Source document" helper="It must be approved before this version can be.">
            {(field) => (
              <Select {...field} value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
                <option value="">None</option>
                {(sourcesQuery.data?.items ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                    {s.version_label ? ` ${s.version_label}` : ''}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField id="ai-rule-page" label="Page">
            {(field) => <Input {...field} type="number" min={1} value={page} onChange={(e) => setPage(e.target.value)} />}
          </FormField>
        </div>
        <FormField id="ai-rule-note" label="What changed">
          {(field) => <Input {...field} value={changeNote} maxLength={2000} onChange={(e) => setChangeNote(e.target.value)} />}
        </FormField>
        <FormError>{save.isError ? errorText(save.error, 'The version could not be saved') : null}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={invalid || !message.trim() || !from || save.isPending}>
            Save draft
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

// --- try a version ------------------------------------------------------------------------

function TryDialog({ rule, version, onClose }: { rule: InsuranceRule; version: RuleVersion; onClose: () => void }) {
  const [facts, setFacts] = useState(
    JSON.stringify(Object.fromEntries(version.facts.map((f) => [f, null])), null, 2),
  )
  const parsed = parseJson(facts)
  const run = useMutation({
    mutationFn: () => tryRuleVersion(rule.id, version.id, (parsed.value ?? {}) as Record<string, unknown>),
  })
  return (
    <Dialog open onClose={onClose} title={`Try version ${version.version}`} className="max-w-xl">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (!parsed.error) run.mutate()
        }}
      >
        <FormField id="ai-try-facts" label="Facts (JSON)" error={parsed.error} helper="A fact left null counts as not given.">
          {(field) => <Textarea {...field} rows={8} className="font-mono text-xs" value={facts} onChange={(e) => setFacts(e.target.value)} />}
        </FormField>
        <FormError>{run.isError ? errorText(run.error, 'The version could not be tried') : null}</FormError>
        {run.data && (
          <ul aria-live="polite">
            <ResultRow result={run.data} />
          </ul>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button type="submit" disabled={!!parsed.error || run.isPending}>
            Try
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}
