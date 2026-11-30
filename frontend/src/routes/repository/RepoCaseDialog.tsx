import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'

import { ApiError } from '@/api/client'
import {
  createRepoCase,
  getRepoCase,
  updateRepoCase,
  type Hierarchy,
  type RepoAutomation,
  type RepoCase,
  type RepoCaseInput,
  type RepoPriority,
} from '@/api/repository'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useToast } from '@/lib/toast'

import { CaseActions } from './CaseActions'
import { CaseHistoryDialog } from './CaseHistoryDialog'
import { PositionPicker } from './PositionPicker'
import { NO_POSITION, type Position } from './scope'

const PRIORITIES: RepoPriority[] = ['Low', 'Medium', 'High', 'Critical']
const AUTOMATION: RepoAutomation[] = ['Manual', 'Automated', 'Candidate for Automation']

interface FormState {
  title: string
  priority: RepoPriority
  description: string
  preconditions: string
  test_data: string
  expected_result: string
  postconditions: string
  scenario_id: string
  scenario_description: string
  test_type: string
  severity: string
  automation_status: RepoAutomation
  environment: string
  requirement_ref: string
  position: Position
  steps: { action: string; expected: string; test_data: string }[]
}

const EMPTY: FormState = {
  title: '',
  priority: 'Medium',
  description: '',
  preconditions: '',
  test_data: '',
  expected_result: '',
  postconditions: '',
  scenario_id: '',
  scenario_description: '',
  test_type: '',
  severity: '',
  automation_status: 'Manual',
  environment: '',
  requirement_ref: '',
  position: NO_POSITION,
  steps: [{ action: '', expected: '', test_data: '' }],
}

function fromCase(c: RepoCase): FormState {
  return {
    title: c.title,
    priority: c.priority,
    description: c.description,
    preconditions: c.preconditions ?? '',
    test_data: c.test_data ?? '',
    expected_result: c.expected_result ?? '',
    postconditions: c.postconditions ?? '',
    scenario_id: c.scenario_id ?? '',
    scenario_description: c.scenario_description ?? '',
    test_type: c.test_type ?? '',
    severity: c.severity ?? '',
    automation_status: (c.automation_status as RepoAutomation) ?? 'Manual',
    environment: c.environment ?? '',
    requirement_ref: c.requirement_ref ?? '',
    position: {
      domainId: c.domain?.id ?? '',
      productId: c.product?.id ?? '',
      moduleId: c.module?.id ?? '',
    },
    steps: c.steps.map((s) => ({ action: s.action, expected: s.expected, test_data: s.test_data ?? '' })),
  }
}

const orNull = (v: string): string | null => v.trim() || null

function toInput(f: FormState): RepoCaseInput {
  return {
    title: f.title.trim(),
    priority: f.priority,
    description: f.description,
    preconditions: orNull(f.preconditions),
    test_data: orNull(f.test_data),
    expected_result: orNull(f.expected_result),
    postconditions: orNull(f.postconditions),
    scenario_id: orNull(f.scenario_id),
    scenario_description: orNull(f.scenario_description),
    test_type: orNull(f.test_type),
    severity: orNull(f.severity),
    automation_status: f.automation_status,
    environment: orNull(f.environment),
    requirement_ref: orNull(f.requirement_ref),
    repo_domain_id: f.position.domainId || null,
    repo_product_id: f.position.productId || null,
    repo_module_id: f.position.moduleId || null,
    steps: f.steps.map((s) => ({
      action: s.action.trim(),
      expected: s.expected.trim(),
      test_data: orNull(s.test_data),
    })),
  }
}

/** Create (`id` null) or open a repository case. Read-only unless `canEdit`. */
export function RepoCaseDialog({
  id,
  hierarchy,
  canEdit,
  defaultPosition,
  onClose,
}: {
  id: string | null
  hierarchy: Hierarchy
  canEdit: boolean
  defaultPosition?: Position
  onClose: () => void
}) {
  const detail = useQuery({
    queryKey: ['repo-case', id],
    queryFn: () => getRepoCase(id as string),
    enabled: id !== null,
  })
  const title = id === null ? 'New repository test case' : 'Test case'
  if (id !== null && detail.isLoading) {
    return (
      <Dialog open onClose={onClose} title={title}>
        <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">Loading…</p>
      </Dialog>
    )
  }
  if (id !== null && !detail.data) {
    return (
      <Dialog open onClose={onClose} title={title}>
        <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
          Could not load this test case. It may have been deleted.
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
      existing={detail.data ?? null}
      hierarchy={hierarchy}
      canEdit={canEdit}
      defaultPosition={defaultPosition}
      onClose={onClose}
    />
  )
}

function CaseForm({
  title,
  existing,
  hierarchy,
  canEdit,
  defaultPosition,
  onClose,
}: {
  title: string
  existing: RepoCase | null
  hierarchy: Hierarchy
  canEdit: boolean
  defaultPosition?: Position
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [form, setForm] = useState<FormState>(
    existing ? fromCase(existing) : { ...EMPTY, position: defaultPosition ?? NO_POSITION },
  )
  const [showHistory, setShowHistory] = useState(false)
  // A case under review, archived or deprecated cannot have its content edited here; the
  // server refuses it too, this just does not offer it.
  const frozen =
    existing !== null &&
    (existing.archived_at !== null || ['ready_for_review', 'deprecated'].includes(existing.status))
  const readOnly = existing !== null && (!canEdit || frozen)
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [key]: value }))
  const setStep = (i: number, key: 'action' | 'expected' | 'test_data', value: string) =>
    setForm((f) => ({ ...f, steps: f.steps.map((s, n) => (n === i ? { ...s, [key]: value } : s)) }))

  const save = useMutation({
    mutationFn: () =>
      existing === null
        ? createRepoCase(toInput(form))
        : updateRepoCase(existing.id, { ...toInput(form), expected_version: existing.row_version }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['repo-cases'] })
      queryClient.invalidateQueries({ queryKey: ['repo-hierarchy'] })
      queryClient.invalidateQueries({ queryKey: ['repo-case'] })
      showToast('success', existing === null ? 'Test case created as a draft' : 'Saved')
      onClose()
    },
  })
  const error = save.error instanceof ApiError ? save.error : null

  const text = (label: string, key: keyof FormState, extra: { required?: boolean } = {}) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`rc-${key}`}>{label}</Label>
      <Input
        id={`rc-${key}`}
        required={extra.required}
        readOnly={readOnly}
        value={form[key] as string}
        onChange={(e) => set(key, e.target.value as never)}
      />
    </div>
  )
  const area = (label: string, key: keyof FormState) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`rc-${key}`}>{label}</Label>
      <Textarea
        id={`rc-${key}`}
        readOnly={readOnly}
        value={form[key] as string}
        onChange={(e) => set(key, e.target.value as never)}
      />
    </div>
  )

  return (
    <Dialog open onClose={onClose} title={title} className="max-w-3xl">
      <form
        className="flex flex-col gap-5 overflow-y-auto text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (!readOnly) save.mutate()
        }}
      >
        {existing && <CaseActions c={existing} onChanged={onClose} />}
        {existing && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
            <span className="font-mono">{existing.display_id}</span>
            <Button type="button" variant="outline" size="sm" className="max-md:min-h-11" onClick={() => setShowHistory(true)}>
              History and versions
            </Button>
            {existing.source_global_display_id && (
              <span>
                Copied from library case {existing.source_global_display_id} (version{' '}
                {existing.source_global_version})
              </span>
            )}
          </div>
        )}

        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Location
          </legend>
          <fieldset disabled={readOnly} className="contents">
            <PositionPicker
              hierarchy={hierarchy}
              value={form.position}
              onChange={(p) => set('position', p)}
              idPrefix="rc-pos"
            />
          </fieldset>
        </fieldset>

        <fieldset className="flex flex-col gap-3 border-t border-[var(--border)] pt-4">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Test case
          </legend>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="rc-title">Title</Label>
            <Input
              id="rc-title"
              required
              minLength={5}
              maxLength={255}
              readOnly={readOnly}
              value={form.title}
              onChange={(e) => set('title', e.target.value)}
            />
          </div>
          {area('Description', 'description')}
          <div className="grid gap-3 md:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="rc-priority">Priority</Label>
              <Select
                id="rc-priority"
                disabled={readOnly}
                value={form.priority}
                onChange={(e) => set('priority', e.target.value as RepoPriority)}
              >
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="rc-automation_status">Automation status</Label>
              <Select
                id="rc-automation_status"
                disabled={readOnly}
                value={form.automation_status}
                onChange={(e) => set('automation_status', e.target.value as RepoAutomation)}
              >
                {AUTOMATION.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </Select>
            </div>
            {text('Test type', 'test_type')}
            {text('Severity', 'severity')}
            {text('Environment', 'environment')}
            {text('Requirement / user story ID', 'requirement_ref')}
            {text('Scenario ID', 'scenario_id')}
          </div>
          {area('Scenario description', 'scenario_description')}
          {area('Preconditions', 'preconditions')}
          {area('Test data', 'test_data')}
          {area('Expected result', 'expected_result')}
          {area('Postconditions', 'postconditions')}
        </fieldset>

        <fieldset className="flex flex-col gap-3 border-t border-[var(--border)] pt-4">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Steps
          </legend>
          {form.steps.map((step, i) => (
            <div key={i} className="flex flex-col gap-2 rounded-md border border-[var(--border)] p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium">Step {i + 1}</span>
                {!readOnly && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="max-md:min-h-11"
                    aria-label={`Remove step ${i + 1}`}
                    disabled={form.steps.length === 1}
                    onClick={() => setForm((f) => ({ ...f, steps: f.steps.filter((_, n) => n !== i) }))}
                  >
                    <Trash2 aria-hidden="true" className="size-4" />
                  </Button>
                )}
              </div>
              <Label htmlFor={`rc-step-action-${i}`}>Action</Label>
              <Textarea
                id={`rc-step-action-${i}`}
                required
                readOnly={readOnly}
                value={step.action}
                onChange={(e) => setStep(i, 'action', e.target.value)}
              />
              <Label htmlFor={`rc-step-expected-${i}`}>Expected result</Label>
              <Textarea
                id={`rc-step-expected-${i}`}
                required
                readOnly={readOnly}
                value={step.expected}
                onChange={(e) => setStep(i, 'expected', e.target.value)}
              />
              <Label htmlFor={`rc-step-data-${i}`}>Step data (optional)</Label>
              <Input
                id={`rc-step-data-${i}`}
                readOnly={readOnly}
                value={step.test_data}
                onChange={(e) => setStep(i, 'test_data', e.target.value)}
              />
            </div>
          ))}
          {!readOnly && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="self-start max-md:min-h-11"
              onClick={() =>
                setForm((f) => ({ ...f, steps: [...f.steps, { action: '', expected: '', test_data: '' }] }))
              }
            >
              <Plus aria-hidden="true" className="size-4" /> Add step
            </Button>
          )}
        </fieldset>

        {error && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {error.message}
            {error.status === 409 && error.code === 'stale_write' ? ' Close and reopen it to see the latest.' : ''}
          </p>
        )}
        {existing && showHistory && <CaseHistoryDialog id={existing.id} onClose={() => setShowHistory(false)} />}
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            {readOnly ? 'Close' : 'Cancel'}
          </Button>
          {!readOnly && (
            <Button type="submit" size="sm" disabled={save.isPending}>
              {save.isPending ? 'Saving…' : existing ? 'Save changes' : 'Create test case'}
            </Button>
          )}
        </DialogFooter>
      </form>
    </Dialog>
  )
}
