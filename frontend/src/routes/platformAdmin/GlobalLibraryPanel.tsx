import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'

import { ApiError } from '@/api/client'
import {
  createGlobalCase,
  getGlobalCase,
  listGlobalCases,
  listPlans,
  publishGlobalCase,
  restoreGlobalCase,
  retireGlobalCase,
  updateGlobalCase,
  updatePlan,
  type GlobalAutomation,
  type GlobalCaseDetail,
  type GlobalCaseInput,
  type GlobalCaseStatus,
  type GlobalCaseSummary,
  type GlobalPriority,
  type Plan,
} from '@/api/platformAdmin'
import { FilterBar } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Pagination } from '@/components/ui/pagination'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useToast } from '@/lib/toast'

// ADR-163: the Platform Admin side of the global test case library. Tenants only read what
// is published here; they copy a case into their own repository, they never change it.

const PAGE_SIZE = 25
const PRIORITIES: GlobalPriority[] = ['Low', 'Medium', 'High', 'Critical']
const AUTOMATION: GlobalAutomation[] = ['Manual', 'Automated', 'Candidate for Automation']
// Suggestions only (mirrors the tenant defaults in backend/app/core/field_standards.py).
const TEST_TYPE_SUGGESTIONS = [
  'Functional', 'UI', 'Smoke', 'Regression', 'Integration', 'System', 'End-to-End',
  'Security', 'Performance', 'Compatibility', 'Usability', 'API',
] as const
const SEVERITY_SUGGESTIONS = ['Critical', 'Major', 'Minor'] as const
const ENVIRONMENT_SUGGESTIONS = ['Dev', 'QA', 'Staging', 'UAT', 'Production'] as const
const STATUS_TONE: Record<GlobalCaseStatus, BadgeTone> = {
  draft: 'warning',
  published: 'positive',
  retired: 'neutral',
}

interface FormState {
  domain: string
  product: string
  sub_product: string
  module: string
  submodule: string
  title: string
  description: string
  priority: GlobalPriority
  test_type: string
  severity: string
  automation_status: GlobalAutomation
  environment: string
  requirement_ref: string
  scenario_id: string
  scenario_description: string
  prerequisite: string
  test_data: string
  postconditions: string
  expected_result: string
  steps: { action: string; expected: string; test_data: string }[]
}

const EMPTY_FORM: FormState = {
  domain: '',
  product: '',
  sub_product: '',
  module: '',
  submodule: '',
  title: '',
  description: '',
  priority: 'Medium',
  test_type: '',
  severity: '',
  automation_status: 'Manual',
  environment: '',
  requirement_ref: '',
  scenario_id: '',
  scenario_description: '',
  prerequisite: '',
  test_data: '',
  postconditions: '',
  expected_result: '',
  steps: [{ action: '', expected: '', test_data: '' }],
}

function formFromCase(detail: GlobalCaseDetail): FormState {
  // Editing always works on the draft; a published case with no draft starts from the
  // published content (the server then opens the next version as a draft).
  const v = detail.draft_version ?? detail.current_version
  if (!v) return { ...EMPTY_FORM, domain: detail.domain }
  return {
    domain: detail.domain,
    product: detail.product ?? '',
    sub_product: detail.sub_product ?? '',
    module: detail.module ?? '',
    submodule: detail.submodule ?? '',
    title: v.title,
    description: v.description,
    priority: v.priority,
    test_type: v.test_type ?? '',
    severity: v.severity ?? '',
    automation_status: v.automation_status ?? 'Manual',
    environment: v.environment ?? '',
    requirement_ref: v.requirement_ref ?? '',
    scenario_id: v.scenario_id ?? '',
    scenario_description: v.scenario_description ?? '',
    prerequisite: v.prerequisite ?? '',
    test_data: v.test_data ?? '',
    postconditions: v.postconditions ?? '',
    expected_result: v.expected_result ?? '',
    steps: v.steps.map((s) => ({
      action: s.action,
      expected: s.expected,
      test_data: s.test_data ?? '',
    })),
  }
}

const orNull = (value: string): string | null => value.trim() || null

function toInput(f: FormState): GlobalCaseInput {
  return {
    domain: f.domain.trim(),
    product: orNull(f.product),
    sub_product: orNull(f.sub_product),
    module: orNull(f.module),
    submodule: orNull(f.submodule),
    title: f.title.trim(),
    description: f.description,
    priority: f.priority,
    test_type: orNull(f.test_type),
    severity: orNull(f.severity),
    automation_status: f.automation_status,
    environment: orNull(f.environment),
    requirement_ref: orNull(f.requirement_ref),
    scenario_id: orNull(f.scenario_id),
    scenario_description: orNull(f.scenario_description),
    prerequisite: orNull(f.prerequisite),
    test_data: orNull(f.test_data),
    postconditions: orNull(f.postconditions),
    expected_result: orNull(f.expected_result),
    steps: f.steps.map((s) => ({
      action: s.action.trim(),
      expected: s.expected.trim(),
      test_data: orNull(s.test_data),
    })),
  }
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback
}

export function GlobalLibraryPanel() {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<GlobalCaseStatus | ''>('')
  const [page, setPage] = useState(1)
  const [editor, setEditor] = useState<{ id: string | null } | null>(null)
  const [confirm, setConfirm] = useState<{
    kind: 'publish' | 'retire' | 'restore'
    row: GlobalCaseSummary
  } | null>(null)

  const listQuery = useQuery({
    queryKey: ['platform-global-library', search, status, page],
    queryFn: () => listGlobalCases({ search, status, page, page_size: PAGE_SIZE }),
  })
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['platform-global-library'] })

  const actionMutation = useMutation({
    mutationFn: ({ kind, id }: { kind: 'publish' | 'retire' | 'restore'; id: string }) =>
      kind === 'publish'
        ? publishGlobalCase(id)
        : kind === 'retire'
          ? retireGlobalCase(id)
          : restoreGlobalCase(id),
    onSuccess: (_data, vars) => {
      refresh()
      setConfirm(null)
      showToast(
        'success',
        vars.kind === 'publish'
          ? 'Published. Tenants on an entitled plan can now see it.'
          : vars.kind === 'retire'
            ? 'Retired. Tenants no longer see it; copies they made are unaffected.'
            : 'Restored',
      )
    },
    onError: (err) => {
      setConfirm(null)
      showToast('error', errorText(err, 'That action failed'))
    },
  })

  const total = listQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  const columns: ResponsiveColumn<GlobalCaseSummary>[] = [
    {
      key: 'id',
      header: 'ID',
      tdClassName: 'whitespace-nowrap font-mono text-xs',
      card: 'meta',
      cell: (r) => r.display_id,
    },
    {
      key: 'title',
      header: 'Title',
      card: 'title',
      cell: (r) => (
        <>
          <div className="font-medium">{r.title}</div>
          <div className="text-xs text-[var(--muted-foreground)]">
            {[r.domain, r.product, r.sub_product, r.module, r.submodule]
              .filter(Boolean)
              .join(' › ')}
          </div>
        </>
      ),
    },
    { key: 'priority', header: 'Priority', cell: (r) => r.priority },
    {
      key: 'version',
      header: 'Version',
      cell: (r) => (r.version_number ? `v${r.version_number}` : '—'),
    },
    {
      key: 'status',
      header: 'Status',
      card: 'badge',
      cell: (r) => <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>,
    },
    {
      key: 'actions',
      header: 'Actions',
      cell: (r) => (
        <div className="flex flex-wrap gap-2">
          {r.status !== 'retired' && (
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setEditor({ id: r.id })}
            >
              Edit
            </Button>
          )}
          {r.status === 'draft' && (
            <Button size="sm" className="max-md:min-h-11" onClick={() => setConfirm({ kind: 'publish', row: r })}>
              Publish
            </Button>
          )}
          {r.status === 'published' && (
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setConfirm({ kind: 'retire', row: r })}
            >
              Retire
            </Button>
          )}
          {r.status === 'retired' && (
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setConfirm({ kind: 'restore', row: r })}
            >
              Restore
            </Button>
          )}
        </div>
      ),
    },
  ]

  return (
    <div className="flex flex-col gap-6">
      <PlanAccessCard />

      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="max-w-xl text-sm text-[var(--muted-foreground)]">
            Test cases shared with every organization whose plan includes the library. A published
            version never changes: editing a published case prepares a new version that tenants see
            once you publish it.
          </p>
          <Button size="sm" className="max-md:min-h-11" onClick={() => setEditor({ id: null })}>
            <Plus aria-hidden="true" className="size-4" /> New library case
          </Button>
        </div>

        <FilterBar
          activeCount={status ? 1 : 0}
          onClear={() => {
            setStatus('')
            setPage(1)
          }}
          desktopClear={false}
          primary={
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="global-search">Search</Label>
              <Input
                id="global-search"
                className="w-64 max-md:w-full"
                placeholder="ID, title, domain, product or module"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value)
                  setPage(1)
                }}
              />
            </div>
          }
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="global-status">Status</Label>
            <Select
              id="global-status"
              className="w-40"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value as GlobalCaseStatus | '')
                setPage(1)
              }}
            >
              <option value="">All statuses</option>
              <option value="draft">Draft</option>
              <option value="published">Published</option>
              <option value="retired">Retired</option>
            </Select>
          </div>
        </FilterBar>

        <ResponsiveTable
          label="Global library test cases"
          rows={listQuery.data?.items ?? []}
          rowKey={(r) => r.id}
          columns={columns}
          stateCellClassName="px-4"
          state={
            listQuery.isLoading ? (
              <LoadingBlock label="Loading…" />
            ) : listQuery.isError ? (
              <p className="py-6 text-center text-sm text-[var(--status-serious)]">
                Could not load the library.
              </p>
            ) : listQuery.data && listQuery.data.items.length === 0 ? (
              <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">
                {search || status
                  ? 'No library cases match these filters.'
                  : 'The library is empty. Create the first case.'}
              </p>
            ) : undefined
          }
        />
        <Pagination
          page={page}
          totalPages={totalPages}
          total={total}
          noun="case"
          pageSize={PAGE_SIZE}
          onPageChange={setPage}
        />
      </div>

      {editor && (
        <CaseEditorDialog
          id={editor.id}
          onClose={() => setEditor(null)}
          onSaved={() => {
            refresh()
            setEditor(null)
          }}
        />
      )}

      <ConfirmDialog
        open={confirm !== null}
        title={
          confirm?.kind === 'publish'
            ? 'Publish this case?'
            : confirm?.kind === 'retire'
              ? 'Retire this case?'
              : 'Restore this case?'
        }
        description={
          confirm?.kind === 'publish'
            ? `${confirm.row.display_id} becomes visible to tenants on an entitled plan. A published version cannot be changed afterwards; later edits create a new version.`
            : confirm?.kind === 'retire'
              ? `${confirm?.row.display_id} disappears from tenants' library. Copies tenants already made are not affected.`
              : `${confirm?.row.display_id} becomes visible to tenants again.`
        }
        confirmLabel={
          confirm?.kind === 'publish' ? 'Publish' : confirm?.kind === 'retire' ? 'Retire' : 'Restore'
        }
        destructive={confirm?.kind === 'retire'}
        pending={actionMutation.isPending}
        onConfirm={() => confirm && actionMutation.mutate({ kind: confirm.kind, id: confirm.row.id })}
        onClose={() => setConfirm(null)}
      />
    </div>
  )
}

// --- who may use the library: a per-plan switch --------------------------------------------

function PlanAccessCard() {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const plansQuery = useQuery({ queryKey: ['platform-plans'], queryFn: () => listPlans() })
  const toggle = useMutation({
    mutationFn: ({ plan, enabled }: { plan: Plan; enabled: boolean }) =>
      updatePlan(plan.code, { global_library_enabled: enabled }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['platform-plans'] })
      showToast('success', 'Plan updated')
    },
    onError: (err) => showToast('error', errorText(err, 'Could not update the plan')),
  })

  return (
    <section
      aria-labelledby="library-plans-heading"
      className="rounded-[var(--radius-card)] border border-[var(--border)] p-4"
    >
      <h2 id="library-plans-heading" className="text-sm font-semibold">
        Plans that include the library
      </h2>
      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
        Organizations on a plan with this switched off cannot see the library at all.
      </p>
      {plansQuery.isError ? (
        <p role="alert" className="mt-3 text-sm text-[var(--status-serious)]">
          Could not load the plans.
        </p>
      ) : (
        <ul className="mt-3 flex flex-col gap-2">
          {(plansQuery.data ?? []).map((plan) => (
            <li key={plan.id}>
              <label className="flex min-h-11 items-center gap-3 text-sm md:min-h-6">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--brand)]"
                  checked={plan.global_library_enabled}
                  disabled={toggle.isPending}
                  onChange={(e) => toggle.mutate({ plan, enabled: e.target.checked })}
                />
                <span>{plan.name}</span>
                <span className="text-xs text-[var(--muted-foreground)]">{plan.code}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

// --- create / edit ----------------------------------------------------------------------------

function CaseEditorDialog({
  id,
  onClose,
  onSaved,
}: {
  id: string | null
  onClose: () => void
  onSaved: () => void
}) {
  const { show: showToast } = useToast()
  const detailQuery = useQuery({
    queryKey: ['platform-global-case', id],
    queryFn: () => getGlobalCase(id as string),
    enabled: id !== null,
  })

  const title = id === null ? 'New library case' : 'Edit library case'
  if (id !== null && detailQuery.isLoading) {
    return (
      <Dialog open onClose={onClose} title={title}>
        <LoadingBlock label="Loading…" />
      </Dialog>
    )
  }
  if (id !== null && (detailQuery.isError || !detailQuery.data)) {
    return (
      <Dialog open onClose={onClose} title={title}>
        <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
          Could not load this case.
        </p>
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </Dialog>
    )
  }
  return (
    <CaseForm
      key={id ?? 'new'}
      title={title}
      id={id}
      detail={detailQuery.data ?? null}
      onClose={onClose}
      onSaved={() => {
        showToast('success', id === null ? 'Saved as a draft' : 'Saved')
        onSaved()
      }}
    />
  )
}

function CaseForm({
  title,
  id,
  detail,
  onClose,
  onSaved,
}: {
  title: string
  id: string | null
  detail: GlobalCaseDetail | null
  onClose: () => void
  onSaved: () => void
}) {
  const [form, setForm] = useState<FormState>(detail ? formFromCase(detail) : EMPTY_FORM)
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [key]: value }))
  const setStep = (index: number, key: 'action' | 'expected' | 'test_data', value: string) =>
    setForm((f) => ({
      ...f,
      steps: f.steps.map((s, i) => (i === index ? { ...s, [key]: value } : s)),
    }))

  const save = useMutation({
    mutationFn: () =>
      id === null ? createGlobalCase(toInput(form)) : updateGlobalCase(id, toInput(form)),
    onSuccess: onSaved,
  })
  const serverError = save.error ? errorText(save.error, 'Could not save') : null

  const field = (label: string, key: keyof FormState, props: { required?: boolean } = {}) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`gl-${key}`}>{label}</Label>
      <Input
        id={`gl-${key}`}
        required={props.required}
        value={form[key] as string}
        onChange={(e) => set(key, e.target.value as never)}
      />
    </div>
  )
  // A combobox: the platform's standard values are suggested, but any other value can be
  // typed and an existing one is kept (the library is shared, so tenant lists do not apply).
  const combo = (label: string, key: 'test_type' | 'severity' | 'environment', options: readonly string[]) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`gl-${key}`}>{label}</Label>
      <Input
        id={`gl-${key}`}
        list={`gl-${key}-options`}
        maxLength={100}
        autoComplete="off"
        placeholder="Select or type"
        value={form[key]}
        onChange={(e) => set(key, e.target.value)}
      />
      <datalist id={`gl-${key}-options`}>
        {options.map((o) => (
          <option key={o} value={o} />
        ))}
      </datalist>
    </div>
  )
  const area = (label: string, key: keyof FormState) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`gl-${key}`}>{label}</Label>
      <Textarea
        id={`gl-${key}`}
        value={form[key] as string}
        onChange={(e) => set(key, e.target.value as never)}
      />
    </div>
  )

  return (
    <Dialog open onClose={onClose} title={title} className="max-w-2xl">
      <form
        className="flex flex-col gap-5 overflow-y-auto text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        {detail?.status === 'published' && !detail.draft_version && (
          <p className="rounded-[var(--radius-control)] bg-[var(--status-info-bg)] p-3 text-xs text-[var(--status-info)]">
            This case is published and cannot change. Saving prepares version{' '}
            {(detail.current_version?.version_number ?? 0) + 1} as a draft; tenants keep seeing
            version {detail.current_version?.version_number} until you publish it.
          </p>
        )}

        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Position in the library
          </legend>
          {field('Domain', 'domain', { required: true })}
          <div className="grid gap-3 md:grid-cols-2">
            {field('Product', 'product')}
            {field('Sub-product', 'sub_product')}
            {field('Module', 'module')}
            {field('Submodule', 'submodule')}
          </div>
        </fieldset>

        <fieldset className="flex flex-col gap-3 border-t border-[var(--border)] pt-4">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Test case
          </legend>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="gl-title">Title</Label>
            <Input
              id="gl-title"
              required
              minLength={5}
              maxLength={255}
              value={form.title}
              onChange={(e) => set('title', e.target.value)}
            />
          </div>
          {area('Description', 'description')}
          <div className="grid gap-3 md:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="gl-priority">Priority</Label>
              <Select
                id="gl-priority"
                value={form.priority}
                onChange={(e) => set('priority', e.target.value as GlobalPriority)}
              >
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="gl-automation_status">Automation status</Label>
              <Select
                id="gl-automation_status"
                value={form.automation_status}
                onChange={(e) => set('automation_status', e.target.value as GlobalAutomation)}
              >
                {AUTOMATION.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </Select>
            </div>
            {combo('Test type', 'test_type', TEST_TYPE_SUGGESTIONS)}
            {combo('Severity', 'severity', SEVERITY_SUGGESTIONS)}
            {combo('Environment', 'environment', ENVIRONMENT_SUGGESTIONS)}
            {field('Requirement / user story ID', 'requirement_ref')}
            {field('Scenario ID', 'scenario_id')}
          </div>
          {area('Scenario description', 'scenario_description')}
          {area('Preconditions', 'prerequisite')}
          {area('Test data', 'test_data')}
          {area('Postconditions', 'postconditions')}
          {area('Expected result', 'expected_result')}
        </fieldset>

        <fieldset className="flex flex-col gap-3 border-t border-[var(--border)] pt-4">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Steps
          </legend>
          {form.steps.map((step, index) => (
            <div key={index} className="flex flex-col gap-2 rounded-[var(--radius-control)] border border-[var(--border)] p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium">Step {index + 1}</span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="max-md:min-h-11"
                  aria-label={`Remove step ${index + 1}`}
                  disabled={form.steps.length === 1}
                  onClick={() =>
                    setForm((f) => ({ ...f, steps: f.steps.filter((_, i) => i !== index) }))
                  }
                >
                  <Trash2 aria-hidden="true" className="size-4" />
                </Button>
              </div>
              <Label htmlFor={`gl-step-action-${index}`}>Action</Label>
              <Textarea
                id={`gl-step-action-${index}`}
                required
                value={step.action}
                onChange={(e) => setStep(index, 'action', e.target.value)}
              />
              <Label htmlFor={`gl-step-expected-${index}`}>Expected result</Label>
              <Textarea
                id={`gl-step-expected-${index}`}
                required
                value={step.expected}
                onChange={(e) => setStep(index, 'expected', e.target.value)}
              />
              <Label htmlFor={`gl-step-data-${index}`}>Step data (optional)</Label>
              <Input
                id={`gl-step-data-${index}`}
                value={step.test_data}
                onChange={(e) => setStep(index, 'test_data', e.target.value)}
              />
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="self-start max-md:min-h-11"
            onClick={() =>
              setForm((f) => ({
                ...f,
                steps: [...f.steps, { action: '', expected: '', test_data: '' }],
              }))
            }
          >
            <Plus aria-hidden="true" className="size-4" /> Add step
          </Button>
        </fieldset>

        {serverError && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {serverError}
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={save.isPending}>
            {save.isPending ? 'Saving…' : 'Save draft'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}
