import { LoadingBlock } from '@/components/ui/skeleton'
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, ChevronDown, ChevronUp, Plus, Trash2 } from 'lucide-react'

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
import { listFieldOptions } from '@/api/fieldCustomization'
import { listEnvironments } from '@/api/testAssets'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { useReportDirty } from '@/components/ui/dirtyForm'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useToast } from '@/lib/toast'
import { cn } from '@/lib/utils'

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

interface ComboOption {
  value: string
  label: string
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
const TITLE_MAX = 255

type SectionKey = 'details' | 'location' | 'content' | 'steps'

// Details come first: the title is what a draft needs most. `need` says what the section is
// required for, shown as a hint under its name in the side rail.
const SECTIONS: { key: SectionKey; id: string; label: string; need: string }[] = [
  { key: 'details', id: 'rc-sec-details', label: 'Details', need: 'Required' },
  { key: 'location', id: 'rc-sec-location', label: 'Location', need: 'For review' },
  { key: 'content', id: 'rc-sec-content', label: 'Content', need: 'For review' },
  { key: 'steps', id: 'rc-sec-steps', label: 'Steps', need: 'Required' },
]

function sectionDone(f: FormState): Record<SectionKey, boolean> {
  return {
    details: f.title.trim().length >= 5,
    location: f.position.domainId !== '',
    content: [f.preconditions, f.test_data, f.expected_result].every((v) => v.trim() !== ''),
    steps: f.steps.length > 0 && f.steps.every((s) => s.action.trim() !== '' && s.expected.trim() !== ''),
  }
}

/** A red star after the label of a field that must be filled, drawn by CSS so the label's
 * accessible name stays its plain text (the input itself is `required`). */
const REQUIRED_LABEL = "after:ml-0.5 after:text-[var(--destructive)] after:content-['*']"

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
        <LoadingBlock label="Loading…" />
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
  const [initial] = useState(form)
  // Closing with the X, Escape or the backdrop asks first when something was typed.
  useReportDirty(JSON.stringify(form) !== JSON.stringify(initial))
  // A case under review, archived or deprecated cannot have its content edited here; the
  // server refuses it too, this just does not offer it.
  const frozen =
    existing !== null &&
    (existing.archived_at !== null || ['ready_for_review', 'deprecated'].includes(existing.status))
  const readOnly = existing !== null && (!canEdit || frozen)
  const [active, setActive] = useState<SectionKey>('details')
  const bodyRef = useRef<HTMLDivElement>(null)
  const done = sectionDone(form)
  const goTo = (key: SectionKey, id: string) => {
    setActive(key)
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
  // Highlight the section being read: the last one whose top has scrolled past the top edge
  // of the dialog body. Bottom of the scroll pins the last section.
  useEffect(() => {
    const scroller = bodyRef.current?.parentElement?.closest<HTMLElement>('.overflow-y-auto')
    if (!scroller) return
    const onScroll = () => {
      const top = scroller.getBoundingClientRect().top + 96
      let current: SectionKey = SECTIONS[0].key
      for (const s of SECTIONS) {
        const el = document.getElementById(s.id)
        if (el && el.getBoundingClientRect().top <= top) current = s.key
      }
      if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 4 && scroller.scrollTop > 0) {
        current = SECTIONS[SECTIONS.length - 1].key
      }
      setActive(current)
    }
    scroller.addEventListener('scroll', onScroll, { passive: true })
    return () => scroller.removeEventListener('scroll', onScroll)
  }, [])
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [key]: value }))
  const setStep = (i: number, key: 'action' | 'expected' | 'test_data', value: string) =>
    setForm((f) => ({ ...f, steps: f.steps.map((s, n) => (n === i ? { ...s, [key]: value } : s)) }))

  const moveStep = (i: number, by: -1 | 1) =>
    setForm((f) => {
      const steps = [...f.steps]
      const [moved] = steps.splice(i, 1)
      steps.splice(i + by, 0, moved)
      return { ...f, steps }
    })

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

  const typesQuery = useQuery({ queryKey: ['field-options', 'test_type'], queryFn: () => listFieldOptions('test_type') })
  const severitiesQuery = useQuery({
    queryKey: ['field-options', 'test_case_severity'],
    queryFn: () => listFieldOptions('test_case_severity'),
  })
  const environmentsQuery = useQuery({ queryKey: ['environments'], queryFn: listEnvironments })
  const typeOptions = (typesQuery.data ?? []).map((o) => ({ value: o.code, label: o.label }))
  const severityOptions = (severitiesQuery.data ?? []).map((o) => ({ value: o.code, label: o.label }))
  const environmentOptions = (environmentsQuery.data ?? []).map((e) => ({ value: e.name, label: e.name }))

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
  // A combobox: the configured values are offered as suggestions, but a value that is not in
  // the list (an imported case, a one-off) can still be typed and an existing one is kept.
  const combo = (label: string, key: 'test_type' | 'severity' | 'environment', options: ComboOption[]) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`rc-${key}`}>{label}</Label>
      <Input
        id={`rc-${key}`}
        list={`rc-${key}-options`}
        maxLength={100}
        autoComplete="off"
        placeholder="Select or type"
        readOnly={readOnly}
        value={form[key]}
        onChange={(e) => set(key, e.target.value)}
      />
      <datalist id={`rc-${key}-options`}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label !== o.value ? o.label : undefined}
          </option>
        ))}
      </datalist>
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
    <Dialog open onClose={onClose} title={title} className="max-w-4xl">
      <form
        className="flex flex-col gap-5 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (!readOnly) save.mutate()
        }}
      >
        {existing && <CaseActions c={existing} onChanged={onClose} />}
        {!existing && (
          <p className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)]/40 px-3 py-2 text-xs text-[var(--muted-foreground)]">
            Fields marked <span className="text-[var(--destructive)]">*</span> are needed to save a draft. The location,
            preconditions, test data and expected result can be added later, but are needed before the test case can be
            submitted for review.
          </p>
        )}
        <div ref={bodyRef} className="grid gap-5 md:grid-cols-[10.5rem_minmax(0,1fr)] md:gap-6">
        <nav
          aria-label="Sections of the form"
          className="sticky -top-5 z-10 -mx-6 flex gap-1.5 overflow-x-auto border-b border-[var(--border)] bg-[var(--surface-raised)] px-6 py-2 max-md:-mx-4 max-md:px-4 md:top-0 md:mx-0 md:flex-col md:gap-1 md:self-start md:overflow-visible md:border-b-0 md:p-0"
        >
          {SECTIONS.map((s) => {
            const isActive = active === s.key
            return (
              <button
                key={s.id}
                type="button"
                aria-current={isActive ? 'true' : undefined}
                className={cn(
                  'flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 text-xs transition-colors max-md:min-h-11 md:min-h-11 md:w-full md:rounded-[var(--radius-control)] md:border-transparent md:px-2.5 md:text-sm',
                  isActive
                    ? 'border-[var(--primary)] bg-[var(--muted)] font-medium text-[var(--foreground)]'
                    : 'border-[var(--border)] text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)]',
                )}
                onClick={() => goTo(s.key, s.id)}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    'flex size-4 shrink-0 items-center justify-center rounded-full border',
                    done[s.key]
                      ? 'border-[var(--primary)] bg-[var(--primary)] text-[var(--primary-foreground)]'
                      : 'border-[var(--border)]',
                  )}
                >
                  {done[s.key] && <Check className="size-3" />}
                </span>
                {s.label}
              </button>
            )
          })}
        </nav>
        <div className="flex min-w-0 flex-col gap-5">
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
                {existing.library_current_version != null &&
                  existing.source_global_version != null &&
                  existing.library_current_version > existing.source_global_version && (
                    <span className="ml-1 text-[var(--status-warning)]">
                      — version {existing.library_current_version} is now available in the library
                    </span>
                  )}
              </span>
            )}
          </div>
        )}

        <fieldset id="rc-sec-details" className="flex min-w-0 scroll-mt-16 md:scroll-mt-4 flex-col gap-3">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Details
          </legend>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="rc-title" className={REQUIRED_LABEL}>
              Title
            </Label>
            <Input
              id="rc-title"
              required
              autoFocus={!existing}
              minLength={5}
              maxLength={TITLE_MAX}
              aria-describedby="rc-title-hint"
              readOnly={readOnly}
              value={form.title}
              onChange={(e) => set('title', e.target.value)}
            />
            {!readOnly && (
              <p id="rc-title-hint" className="flex justify-between gap-2 text-xs text-[var(--muted-foreground)]">
                <span>At least 5 characters.</span>
                <span className={form.title.length >= TITLE_MAX ? 'text-[var(--destructive)]' : undefined}>
                  {form.title.length}/{TITLE_MAX}
                </span>
              </p>
            )}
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
            {combo('Test type', 'test_type', typeOptions)}
            {combo('Severity', 'severity', severityOptions)}
            {combo('Environment', 'environment', environmentOptions)}
            {text('Requirement / user story ID', 'requirement_ref')}
            {text('Scenario ID', 'scenario_id')}
          </div>
        </fieldset>

        <fieldset id="rc-sec-location" className="flex min-w-0 scroll-mt-16 md:scroll-mt-4 flex-col gap-3 border-t border-[var(--border)] pt-4">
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

        <fieldset id="rc-sec-content" className="flex min-w-0 scroll-mt-16 md:scroll-mt-4 flex-col gap-3 border-t border-[var(--border)] pt-4">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Content
          </legend>
          {area('Scenario description', 'scenario_description')}
          {area('Preconditions', 'preconditions')}
          {area('Test data', 'test_data')}
          {area('Expected result', 'expected_result')}
          {area('Postconditions', 'postconditions')}
        </fieldset>

        <fieldset id="rc-sec-steps" className="flex min-w-0 scroll-mt-16 md:scroll-mt-4 flex-col gap-3 border-t border-[var(--border)] pt-4">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Steps ({form.steps.length})
          </legend>
          {form.steps.map((step, i) => (
            <div key={i} className="flex flex-col gap-2 rounded-[var(--radius-control)] border border-[var(--border)] p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium">Step {i + 1}</span>
                {!readOnly && (
                  <div className="flex items-center">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="max-md:min-h-11"
                      aria-label={`Move step ${i + 1} up`}
                      disabled={i === 0}
                      onClick={() => moveStep(i, -1)}
                    >
                      <ChevronUp aria-hidden="true" className="size-4" />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="max-md:min-h-11"
                      aria-label={`Move step ${i + 1} down`}
                      disabled={i === form.steps.length - 1}
                      onClick={() => moveStep(i, 1)}
                    >
                      <ChevronDown aria-hidden="true" className="size-4" />
                    </Button>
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
                  </div>
                )}
              </div>
              <Label htmlFor={`rc-step-action-${i}`} className={REQUIRED_LABEL}>
                Action
              </Label>
              <Textarea
                id={`rc-step-action-${i}`}
                required
                readOnly={readOnly}
                value={step.action}
                onChange={(e) => setStep(i, 'action', e.target.value)}
              />
              <Label htmlFor={`rc-step-expected-${i}`} className={REQUIRED_LABEL}>
                Expected result
              </Label>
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
        </div>
        </div>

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
