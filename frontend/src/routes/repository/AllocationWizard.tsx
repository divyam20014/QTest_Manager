import { useState } from 'react'
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { listProjects } from '@/api/projects'
import { getHierarchy, listRepoCases, type RepoPriority } from '@/api/repository'
import {
  createAllocation,
  createAllocationTemplate,
  getSuite,
  listEligibleTesters,
  listSuites,
  previewAllocation,
  type AllocationCreate,
  type AllocationDetail,
  type AllocationPreview,
  type Strategy,
} from '@/api/repositoryAllocation'
import type { Hierarchy } from '@/api/repository'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useDebouncedValue } from '@/lib/useDebouncedValue'
import { useToast } from '@/lib/toast'

interface Scope {
  level: 'domain' | 'product' | 'module'
  id: string
  label: string
}
type Step = 'source' | 'plan' | 'testers' | 'review' | 'done'
const PRIORITIES: RepoPriority[] = ['Low', 'Medium', 'High', 'Critical']
const STRATEGIES: { value: Strategy; label: string; help: string }[] = [
  { value: 'none', label: 'Leave unassigned', help: 'Assign testers later.' },
  { value: 'round_robin', label: 'Share equally, in turn', help: 'Each chosen tester gets the next test case in turn.' },
  { value: 'least_loaded', label: 'Give to whoever has the least open work', help: 'Counts the open test cases each tester already holds.' },
  { value: 'manual', label: 'Choose a tester for each test case', help: 'Test cases left without a tester stay unassigned.' },
  {
    value: 'each',
    label: 'Everyone does all of them',
    help: 'Each chosen tester gets the whole set, in their own test run, with their own results.',
  },
]
const needsTesters = (s: Strategy) => s === 'round_robin' || s === 'least_loaded' || s === 'each'

/** Allocate suites (whole or in part) and individual repository test cases to a project, then
 * give them to testers. The review step shows exactly what will happen before anything is saved. */
export function AllocationWizard({
  onClose,
  onCreated,
  initialSuites,
}: {
  onClose: () => void
  onCreated: (a: AllocationDetail) => void
  /** Suites already chosen (allocating from a suite): the wizard opens on the next step. */
  initialSuites?: { id: string; name: string }[]
}) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show } = useToast()
  const canAssign = hasPermission(user, 'allocation.assign')

  const [step, setStep] = useState<Step>(initialSuites?.length ? 'plan' : 'source')
  const [chosenSuites, setChosenSuites] = useState<Record<string, { name: string; subset: Set<string> | null }>>(
    Object.fromEntries((initialSuites ?? []).map((s) => [s.id, { name: s.name, subset: null }])),
  )
  const [expanded, setExpanded] = useState<string | null>(null)
  const [scopes, setScopes] = useState<Scope[]>([])
  const [looseCases, setLooseCases] = useState<{ id: string; label: string }[]>([])
  const [caseSearch, setCaseSearch] = useState('')
  const [projectId, setProjectId] = useState('')
  const [name, setName] = useState('')
  const [priority, setPriority] = useState<RepoPriority>('Medium')
  const [startDate, setStartDate] = useState('')
  const [dueDate, setDueDate] = useState('')
  const [note, setNote] = useState('')
  const [strategy, setStrategy] = useState<Strategy>('none')
  const [testers, setTesters] = useState<Set<string>>(new Set())
  const [manual, setManual] = useState<Record<string, string>>({})
  const [skipUnavailable, setSkipUnavailable] = useState(false)
  const [skipDuplicates, setSkipDuplicates] = useState(false)
  const [allowClaim, setAllowClaim] = useState(false)
  const [claimCap, setClaimCap] = useState('')
  const [templateName, setTemplateName] = useState('')
  const [preview, setPreview] = useState<AllocationPreview | null>(null)
  const debouncedCase = useDebouncedValue(caseSearch)

  const suites = useQuery({ queryKey: ['repo-suites', '', '', false], queryFn: () => listSuites({}) })
  const caseResults = useQuery({
    queryKey: ['repo-alloc-cases', debouncedCase],
    queryFn: () => listRepoCases({ search: debouncedCase, status: 'approved', page_size: 20, sort: 'id' }),
  })
  const hierarchy = useQuery({ queryKey: ['repo-hierarchy'], queryFn: getHierarchy })
  const projects = useQuery({ queryKey: ['alloc-projects'], queryFn: () => listProjects({ page_size: 100 }) })
  const eligible = useQuery({
    queryKey: ['alloc-testers', projectId],
    queryFn: () => listEligibleTesters(projectId),
    enabled: projectId !== '',
  })
  const suiteDetails = useQueries({
    queries: Object.keys(chosenSuites).map((id) => ({ queryKey: ['repo-suite', id], queryFn: () => getSuite(id) })),
  })

  const request = (): AllocationCreate => ({
    project_id: projectId,
    name,
    priority,
    start_date: startDate || null,
    due_date: dueDate || null,
    note: note || null,
    suites: Object.entries(chosenSuites).map(([suite_id, s]) => ({
      suite_id,
      ...(s.subset ? { test_case_ids: [...s.subset] } : {}),
    })),
    ...(scopes.length ? { scopes: scopes.map(({ level, id }) => ({ level, id })) } : {}),
    test_case_ids: looseCases.map((c) => c.id),
    assignment: {
      strategy: canAssign ? strategy : 'none',
      assignee_ids: needsTesters(strategy) ? [...testers] : [],
      manual: strategy === 'manual' ? Object.fromEntries(Object.entries(manual).filter(([, u]) => u)) : {},
    },
    skip_unavailable: skipUnavailable,
    duplicates: skipDuplicates ? 'skip' : 'block',
    allow_claim: allowClaim,
    claim_cap: allowClaim && claimCap !== '' ? Number(claimCap) : null,
  })

  const previewMutation = useMutation({
    mutationFn: () => previewAllocation(request()),
    onSuccess: (data) => {
      setPreview(data)
      setStep('review')
    },
  })
  const create = useMutation({
    mutationFn: async () => {
      const req = request()
      const made = await createAllocation(req)
      if (templateName.trim().length >= 3) {
        const { name: _name, start_date: _start, due_date: _due, ...body } = req
        try {
          await createAllocationTemplate({ name: templateName.trim(), body })
          void queryClient.invalidateQueries({ queryKey: ['repo-alloc-templates'] })
        } catch (err) {
          show('error', `Allocated, but the template was not saved: ${err instanceof ApiError ? err.message : 'error'}`)
        }
      }
      return made
    },
    onSuccess: (data) => {
      for (const key of ['repo-allocations', 'repo-workload', 'repo-alloc-testers']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      show(
        'success',
        data.group_size > 1
          ? `Allocated ${data.progress.total} test cases to each of ${data.group_size} testers`
          : `Allocated ${data.progress.total} test cases`,
      )
      onCreated(data)
    },
  })
  const error =
    previewMutation.error instanceof ApiError
      ? previewMutation.error.message
      : create.error instanceof ApiError
        ? create.error.message
        : null

  const sourceCount =
    Object.values(chosenSuites).length + scopes.length + looseCases.length
  const resolved = new Map<string, string>()
  suiteDetails.forEach((q, i) => {
    const id = Object.keys(chosenSuites)[i]
    const subset = chosenSuites[id]?.subset
    for (const c of q.data?.cases ?? []) {
      if (!subset || subset.has(c.test_case_id)) resolved.set(c.test_case_id, `${c.display_id ?? ''} ${c.title ?? ''}`.trim())
    }
  })
  const scopeCases = useQueries({
    queries: scopes.map((sc) => ({
      queryKey: ['repo-alloc-scope-cases', sc.level, sc.id],
      queryFn: () =>
        listRepoCases({
          [`${sc.level}_id`]: sc.id,
          status: 'approved',
          page_size: 100,
          sort: 'id',
        }),
      enabled: strategy === 'manual',
    })),
  })
  scopeCases.forEach((q) => {
    for (const c of q.data?.items ?? []) resolved.set(c.id, `${c.display_id ?? ''} ${c.title}`.trim())
  })
  for (const c of looseCases) resolved.set(c.id, c.label)

  const toggleSuite = (id: string, suiteName: string) =>
    setChosenSuites((cur) => {
      const next = { ...cur }
      if (next[id]) delete next[id]
      else next[id] = { name: suiteName, subset: null }
      return next
    })

  const planOk = projectId !== '' && name.trim().length >= 3
  const testersOk =
    strategy === 'none' ||
    (needsTesters(strategy) && testers.size > 0) ||
    (strategy === 'manual' && Object.values(manual).some(Boolean))

  return (
    <Dialog open onClose={onClose} title="Allocate test cases" className="max-w-3xl">
      <div className="flex flex-col gap-4 overflow-y-auto text-sm">
        <ol className="flex flex-wrap gap-2 text-xs" aria-label="Steps">
          {(['source', 'plan', 'testers', 'review'] as const).map((s, i) => (
            <li key={s}>
              <Badge tone={step === s ? 'info' : 'neutral'}>
                {i + 1}. {{ source: 'What', plan: 'Where and when', testers: 'Who', review: 'Review' }[s]}
              </Badge>
            </li>
          ))}
        </ol>

        {step === 'source' && (
          <div className="flex flex-col gap-4">
            <section aria-labelledby="alloc-scopes-h" className="flex flex-col gap-2">
              <h3 id="alloc-scopes-h" className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                Domains, products and modules
              </h3>
              <p className="text-xs text-[var(--muted-foreground)]">
                Choosing one allocates all its approved test cases, including those in the products and modules under it. The counts include test cases that are not approved yet; those are left out.
              </p>
              <ScopePicker
                hierarchy={hierarchy.data}
                loading={hierarchy.isLoading}
                chosen={scopes}
                onToggle={(sc) =>
                  setScopes((cur) =>
                    cur.some((x) => x.id === sc.id) ? cur.filter((x) => x.id !== sc.id) : [...cur, sc],
                  )
                }
              />
            </section>

            <section aria-labelledby="alloc-suites-h" className="flex flex-col gap-2">
              <h3 id="alloc-suites-h" className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                Suites
              </h3>
              {(suites.data?.items ?? []).length === 0 && <p className="text-[var(--muted-foreground)]">There are no suites yet.</p>}
              <ul className="flex flex-col gap-1">
                {(suites.data?.items ?? []).map((s) => {
                  const chosen = chosenSuites[s.id]
                  return (
                    <li key={s.id} className="rounded-md border border-[var(--border)] p-2">
                      <label className="flex min-h-11 items-center gap-2 md:min-h-0">
                        <input type="checkbox" className="size-4 accent-[var(--brand)]" checked={!!chosen} onChange={() => toggleSuite(s.id, s.name)} />
                        <span className="font-medium">{s.name}</span>
                        <span className="text-xs text-[var(--muted-foreground)]">
                          {s.allocatable_count} of {s.case_count} can be allocated
                        </span>
                      </label>
                      {chosen && (
                        <div className="mt-1 pl-6">
                          <button
                            type="button"
                            className="text-xs text-[var(--brand)] hover:underline"
                            onClick={() => setExpanded(expanded === s.id ? null : s.id)}
                          >
                            {chosen.subset ? `${chosen.subset.size} chosen` : 'Whole suite'} · choose test cases
                          </button>
                          {expanded === s.id && (
                            <SuiteSubset
                              suiteId={s.id}
                              subset={chosen.subset}
                              onChange={(subset) => setChosenSuites((cur) => ({ ...cur, [s.id]: { ...cur[s.id], subset } }))}
                            />
                          )}
                        </div>
                      )}
                    </li>
                  )
                })}
              </ul>
            </section>

            <section aria-labelledby="alloc-cases-h" className="flex flex-col gap-2">
              <h3 id="alloc-cases-h" className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                Individual test cases
              </h3>
              <Label htmlFor="alloc-case-search">Search approved repository test cases</Label>
              <Input id="alloc-case-search" value={caseSearch} onChange={(e) => setCaseSearch(e.target.value)} placeholder="ID, title or requirement" />
              <ul className="flex max-h-40 flex-col gap-1 overflow-y-auto">
                {(caseResults.data?.items ?? [])
                  .filter((c) => !looseCases.some((l) => l.id === c.id))
                  .map((c) => (
                    <li key={c.id} className="flex items-center justify-between gap-2">
                      <span className="min-w-0 truncate">
                        <span className="font-mono text-xs">{c.display_id}</span> {c.title}
                      </span>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="max-md:min-h-11"
                        aria-label={`Add ${c.title}`}
                        onClick={() => setLooseCases([...looseCases, { id: c.id, label: `${c.display_id ?? ''} ${c.title}`.trim() }])}
                      >
                        Add
                      </Button>
                    </li>
                  ))}
              </ul>
              {looseCases.length > 0 && (
                <ul className="flex flex-wrap gap-2">
                  {looseCases.map((c) => (
                    <li key={c.id}>
                      <button
                        type="button"
                        className="rounded-full bg-[var(--muted)] px-2 py-0.5 text-xs"
                        aria-label={`Remove ${c.label}`}
                        onClick={() => setLooseCases(looseCases.filter((x) => x.id !== c.id))}
                      >
                        {c.label} ✕
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}

        {step === 'plan' && (
          <div className="grid gap-3 md:grid-cols-2">
            <div className="flex flex-col gap-1.5 md:col-span-2">
              <Label htmlFor="alloc-project">Project</Label>
              <Select id="alloc-project" value={projectId} onChange={(e) => { setProjectId(e.target.value); setTesters(new Set()); setManual({}) }}>
                <option value="">Choose a project…</option>
                {(projects.data?.items ?? []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
              </Select>
            </div>
            <div className="flex flex-col gap-1.5 md:col-span-2">
              <Label htmlFor="alloc-name">Allocation name (also the name of the test run)</Label>
              <Input id="alloc-name" required minLength={3} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="alloc-priority">Priority</Label>
              <Select id="alloc-priority" value={priority} onChange={(e) => setPriority(e.target.value as RepoPriority)}>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </Select>
            </div>
            <div />
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="alloc-start">Start date</Label>
              <Input id="alloc-start" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="alloc-due">Due date</Label>
              <Input id="alloc-due" type="date" value={dueDate} min={startDate || undefined} onChange={(e) => setDueDate(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5 md:col-span-2">
              <Label htmlFor="alloc-note">Note (optional)</Label>
              <Textarea id="alloc-note" value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
            <div className="flex flex-col gap-2 md:col-span-2">
              <label className="flex min-h-11 items-center gap-2 md:min-h-0">
                <input type="checkbox" className="size-4 accent-[var(--brand)]" checked={allowClaim} onChange={(e) => setAllowClaim(e.target.checked)} />
                Let testers of the project claim unassigned test cases themselves
              </label>
              {allowClaim && (
                <div className="flex flex-col gap-1.5 pl-6">
                  <Label htmlFor="alloc-claim-cap">Most open test cases one tester may hold (optional)</Label>
                  <Input id="alloc-claim-cap" type="number" min={1} max={1000} className="w-32" value={claimCap} onChange={(e) => setClaimCap(e.target.value)} />
                </div>
              )}
            </div>
          </div>
        )}

        {step === 'testers' && (
          <div className="flex flex-col gap-3">
            {!canAssign && (
              <p className="text-xs text-[var(--muted-foreground)]">You can allocate but not assign testers; someone with that permission can assign them afterwards.</p>
            )}
            <fieldset className="flex flex-col gap-2" disabled={!canAssign}>
              <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">How to give them out</legend>
              {STRATEGIES.map((s) => (
                <label key={s.value} className="flex min-h-11 items-start gap-2 md:min-h-0">
                  <input type="radio" name="alloc-strategy" className="mt-1 size-4 accent-[var(--brand)]" checked={strategy === s.value} onChange={() => setStrategy(s.value)} />
                  <span>
                    {s.label}
                    <span className="block text-xs text-[var(--muted-foreground)]">{s.help}</span>
                  </span>
                </label>
              ))}
            </fieldset>
            {needsTesters(strategy) && (
              <fieldset className="flex flex-col gap-1">
                <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">Testers of this project</legend>
                {(eligible.data ?? []).length === 0 && <p className="text-[var(--muted-foreground)]">No tester in this project can execute tests.</p>}
                {(eligible.data ?? []).map((t) => (
                  <label key={t.user_id} className="flex min-h-11 items-center gap-2 md:min-h-0">
                    <input
                      type="checkbox"
                      className="size-4 accent-[var(--brand)]"
                      checked={testers.has(t.user_id)}
                      onChange={(e) =>
                        setTesters((cur) => {
                          const next = new Set(cur)
                          if (e.target.checked) next.add(t.user_id)
                          else next.delete(t.user_id)
                          return next
                        })
                      }
                    />
                    {t.name}
                    <span className="text-xs text-[var(--muted-foreground)]">
                      {t.open_cases} open{t.overdue ? `, ${t.overdue} overdue` : ''}
                    </span>
                  </label>
                ))}
              </fieldset>
            )}
            {strategy === 'manual' && (
              <div className="flex flex-col gap-2">
                {[...resolved.entries()].map(([id, label]) => (
                  <div key={id} className="grid items-center gap-2 md:grid-cols-[1fr_14rem]">
                    <span className="truncate">{label}</span>
                    <Select aria-label={`Tester for ${label}`} value={manual[id] ?? ''} onChange={(e) => setManual({ ...manual, [id]: e.target.value })}>
                      <option value="">Nobody yet</option>
                      {(eligible.data ?? []).map((t) => (
                        <option key={t.user_id} value={t.user_id}>
                          {t.name}
                        </option>
                      ))}
                    </Select>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {step === 'review' && preview && (
          <div className="flex flex-col gap-3" aria-label="What will happen">
            <p className="text-base font-medium">
              {preview.allocations > 1
                ? `${preview.case_count / preview.allocations} test case${preview.case_count / preview.allocations === 1 ? '' : 's'} will be allocated to the project and given in full to each of ${preview.allocations} testers.`
                : `${preview.case_count} test case${preview.case_count === 1 ? '' : 's'} will be allocated to the project.`}
            </p>
            <ul className="list-disc pl-5 text-xs text-[var(--muted-foreground)]">
              <li>
                {preview.copies_to_create} new copies in the project, {preview.copies_to_refresh} updated to a newer version, {preview.copies_reused} already
                there.
              </li>
              {preview.modules_to_create > 0 && <li>{preview.modules_to_create} module(s) created in the project.</li>}
              {preview.allocations > 1 ? (
                <li>
                  {preview.allocations} test runs are created, one per tester (“{name} - tester”), tied together as a group.
                </li>
              ) : (
                <li>A test run called “{name}” is created with these test cases.</li>
              )}
            </ul>
            {preview.testers.length > 0 && (
              <table className="text-xs" aria-label="Testers">
                <thead>
                  <tr className="text-left">
                    <th className="pr-4">Tester</th>
                    <th className="pr-4">Gets</th>
                    <th>Open after</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.testers.map((t) => (
                    <tr key={t.user_id}>
                      <td className="pr-4">{t.name}</td>
                      <td className="pr-4">{t.given}</td>
                      <td>{t.open_after}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {preview.unassigned > 0 && (
              <p className="text-xs">
                {preview.unassigned} will be left without a tester{allowClaim ? ', open for testers to claim' : ''}.
              </p>
            )}
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="alloc-template-name">Save this setup as a template (optional)</Label>
              <Input id="alloc-template-name" className="max-w-sm" placeholder="Template name" maxLength={120} value={templateName} onChange={(e) => setTemplateName(e.target.value)} />
            </div>
            {preview.warnings.map((w) => (
              <p key={w} className="text-xs text-[var(--status-warning)]">
                {w}
              </p>
            ))}
            {preview.excluded.length > 0 && (
              <div className="text-xs">
                <p className="font-medium">Left out:</p>
                <ul className="list-disc pl-5">
                  {preview.excluded.map((p) => (
                    <li key={p.test_case_id}>
                      {p.display_id}: {p.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {error && (
          <div role="alert" className="flex flex-col gap-1 text-xs text-[var(--destructive)]">
            <p>{error}</p>
            {error.includes('would duplicate open work') && (
              <label className="flex items-center gap-2 text-[var(--foreground)]">
                <input type="checkbox" className="size-4 accent-[var(--brand)]" checked={skipDuplicates} onChange={(e) => setSkipDuplicates(e.target.checked)} />
                Leave out what a tester already has open, and check again
              </label>
            )}
            {error.includes('cannot be allocated') && (
              <label className="flex items-center gap-2 text-[var(--foreground)]">
                <input type="checkbox" className="size-4 accent-[var(--brand)]" checked={skipUnavailable} onChange={(e) => setSkipUnavailable(e.target.checked)} />
                Leave out test cases that cannot be allocated, and check again
              </label>
            )}
          </div>
        )}
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          Cancel
        </Button>
        {step !== 'source' && (
          <Button type="button" variant="outline" size="sm" onClick={() => setStep(step === 'review' ? 'testers' : step === 'testers' ? 'plan' : 'source')}>
            Back
          </Button>
        )}
        {step === 'source' && (
          <Button size="sm" disabled={sourceCount === 0} onClick={() => setStep('plan')}>
            Next
          </Button>
        )}
        {step === 'plan' && (
          <Button size="sm" disabled={!planOk} onClick={() => setStep('testers')}>
            Next
          </Button>
        )}
        {step === 'testers' && (
          <Button size="sm" disabled={!testersOk || previewMutation.isPending} onClick={() => previewMutation.mutate()}>
            {previewMutation.isPending ? 'Checking…' : 'Review'}
          </Button>
        )}
        {step === 'review' && (
          <Button size="sm" disabled={create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? 'Allocating…' : 'Allocate'}
          </Button>
        )}
      </DialogFooter>
    </Dialog>
  )
}

function SuiteSubset({
  suiteId,
  subset,
  onChange,
}: {
  suiteId: string
  subset: Set<string> | null
  onChange: (subset: Set<string> | null) => void
}) {
  const detail = useQuery({ queryKey: ['repo-suite', suiteId], queryFn: () => getSuite(suiteId) })
  const cases = detail.data?.cases ?? []
  const all = new Set(cases.map((c) => c.test_case_id))
  const current = subset ?? all
  return (
    <ul className="mt-1 flex max-h-40 flex-col gap-1 overflow-y-auto">
      {cases.map((c) => (
        <li key={c.test_case_id}>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              className="size-4 accent-[var(--brand)]"
              checked={current.has(c.test_case_id)}
              onChange={(e) => {
                const next = new Set(current)
                if (e.target.checked) next.add(c.test_case_id)
                else next.delete(c.test_case_id)
                onChange(next.size === all.size ? null : next)
              }}
            />
            <span className="font-mono text-xs">{c.display_id}</span> {c.title}
            {c.problem && <span className="text-xs text-[var(--status-warning)]">({c.problem})</span>}
          </label>
        </li>
      ))}
    </ul>
  )
}

/** The repository structure as a checklist: a domain, its products and their modules, indented. */
function ScopePicker({
  hierarchy,
  loading,
  chosen,
  onToggle,
}: {
  hierarchy: Hierarchy | undefined
  loading: boolean
  chosen: Scope[]
  onToggle: (scope: Scope) => void
}) {
  if (loading) return <p className="text-[var(--muted-foreground)]">Loading…</p>
  if (!hierarchy || hierarchy.domains.length === 0) {
    return <p className="text-[var(--muted-foreground)]">The repository has no domains yet.</p>
  }
  const rows: { scope: Scope; depth: number; count: number; ancestors: string[] }[] = []
  const walkModules = (productId: string, parentId: string | null, depth: number, anc: string[]) => {
    for (const m of hierarchy.modules.filter((x) => x.product_id === productId && x.parent_id === parentId)) {
      rows.push({ scope: { level: 'module', id: m.id, label: m.name }, depth, count: m.case_count, ancestors: anc })
      walkModules(productId, m.id, depth + 1, [...anc, m.id])
    }
  }
  const walkProducts = (domainId: string, parentId: string | null, depth: number, anc: string[]) => {
    for (const p of hierarchy.products.filter((x) => x.domain_id === domainId && x.parent_id === parentId)) {
      rows.push({ scope: { level: 'product', id: p.id, label: p.name }, depth, count: p.case_count, ancestors: anc })
      walkProducts(domainId, p.id, depth + 1, [...anc, p.id])
      walkModules(p.id, null, depth + 1, [...anc, p.id])
    }
  }
  for (const d of hierarchy.domains) {
    rows.push({ scope: { level: 'domain', id: d.id, label: d.name }, depth: 0, count: d.case_count, ancestors: [] })
    walkProducts(d.id, null, 1, [d.id])
  }
  return (
    <ul aria-label="Repository structure" className="flex max-h-48 flex-col gap-0.5 overflow-y-auto rounded-md border border-[var(--border)] p-2">
      {rows.map(({ scope, depth, count, ancestors }) => {
        // A chosen parent already covers everything under it, so its children show as ticked and locked.
        const covered = ancestors.some((a) => chosen.some((c) => c.id === a))
        return (
        <li key={scope.id} style={{ paddingLeft: `${depth * 1.25}rem` }}>
          <label className="flex min-h-11 items-center gap-2 md:min-h-0">
            <input
              type="checkbox"
              className="size-4 accent-[var(--brand)]"
              checked={covered || chosen.some((c) => c.id === scope.id)}
              disabled={covered}
              onChange={() => onToggle(scope)}
              aria-label={`${scope.level} ${scope.label}`}
            />
            <span>{scope.label}</span>
            <span className="text-xs text-[var(--muted-foreground)]">
              {scope.level} · {count} test case{count === 1 ? '' : 's'}
            </span>
          </label>
        </li>
        )
      })}
    </ul>
  )
}
