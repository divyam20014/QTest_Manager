import { ArrowLeft } from 'lucide-react'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import {
  addChecklistItem,
  deleteChecklistItem,
  getReleaseReadiness,
  getReleaseScope,
  listSignOffs,
  signOffRelease,
  updateChecklistItem,
  type ReleaseReadiness,
  type ScopeKind,
} from '@/api/releaseMgmt'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { ErrorState } from '@/components/ui/empty-state'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { PageHeader } from '@/components/ui/PageHeader'
import { DetailSkeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { SCOPE_LABEL, scopePath, signOffProblems } from '@/lib/releaseMgmt'
import { useToast } from '@/lib/toast'
import { formatDay, formatWhen } from '@/lib/formatWhen'

/** ADR-157: one release: what is in it, how ready it is, its checklist and who signed it off. */
export function ReleaseDetail() {
  const { projectId = '', releaseId = '' } = useParams<{ projectId: string; releaseId: string }>()
  const { user } = useAuth()
  const [open, setOpen] = useState<ScopeKind | null>(null)
  const [signing, setSigning] = useState(false)
  const readiness = useQuery({ queryKey: ['release', releaseId, 'readiness'], queryFn: () => getReleaseReadiness(releaseId) })
  const history = useQuery({ queryKey: ['release', releaseId, 'sign-offs'], queryFn: () => listSignOffs(releaseId) })
  const canPlan = hasPermission(user, 'planning.manage')

  if (readiness.isLoading) return <DetailSkeleton />
  if (readiness.isError || !readiness.data)
    return <ErrorState message="Could not load this release." error={readiness.error} onRetry={() => readiness.refetch()} />
  const r = readiness.data
  const f = r.figures
  const cases = f.cases
  const caseTotal = cases.passed + cases.failed + cases.blocked + cases.not_run + cases.not_applicable
  const figures: { kind: ScopeKind; label: string; value: string; detail?: string }[] = [
    { kind: 'tasks', label: 'Work items', value: `${f.tasks_done} of ${f.scope.tasks} done` },
    { kind: 'requirements', label: 'Requirements', value: `${f.requirements_covered} of ${f.scope.requirements} covered by a test` },
    {
      kind: 'cases',
      label: 'Test cases',
      value: `${cases.passed} of ${caseTotal} passed`,
      detail: `${cases.failed} failed · ${cases.blocked} blocked · ${cases.not_run} not run · ${cases.not_applicable} N/A`,
    },
    { kind: 'runs', label: 'Test runs', value: String(f.scope.runs) },
    { kind: 'plans', label: 'Test plans', value: String(f.scope.plans) },
    {
      kind: 'defects',
      label: 'Defects',
      value: `${f.defects.open_total} open of ${f.scope.defects}`,
      detail: [
        ...Object.entries(f.defects.open_by_severity).map(([severity, n]) => `${n} ${severity}`),
        ...(f.defects.awaiting_verification ? [`${f.defects.awaiting_verification} awaiting verification`] : []),
        ...(f.defects.deferred ? [`${f.defects.deferred} deferred`] : []),
      ].join(' · '),
    },
  ]

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        back={
          <Link to={`/projects/${projectId}/test-plans?section=releases`} className="text-sm text-[var(--muted-foreground)] underline-offset-2 hover:underline">
            <ArrowLeft aria-hidden="true" className="mr-1 inline size-3.5" />Releases &amp; builds
          </Link>
        }
        title={r.release_name}
        meta={<>{r.status && <Badge tone="neutral">{r.status}</Badge>}</>}
        actions={
          r.can_sign_off && (
            <Button size="sm" onClick={() => setSigning(true)}>
              Sign off
            </Button>
          )
        }
      />
      {r.last_sign_off?.scope_changed_since && (
        <p role="note" className="rounded-[var(--radius-control)] bg-[var(--status-warning-bg)] px-3 py-2 text-sm">
          What is in this release has changed since it was signed off on {formatDay(r.last_sign_off.signed_at)}.
        </p>
      )}

      <section aria-label="Readiness" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {figures.map((fig) => (
          <button
            key={fig.kind}
            type="button"
            aria-expanded={open === fig.kind}
            aria-label={`${fig.label}: ${fig.value}. Show the records`}
            className="rounded-[var(--radius-panel)] border border-[var(--border)] p-3 text-left hover:bg-[var(--muted)] aria-expanded:border-[var(--ring)]"
            onClick={() => setOpen(open === fig.kind ? null : fig.kind)}
          >
            <span className="block text-xs text-[var(--muted-foreground)]">{fig.label}</span>
            <span className="block text-sm font-medium">{fig.value}</span>
            {fig.detail && <span className="block text-xs text-[var(--muted-foreground)]">{fig.detail}</span>}
          </button>
        ))}
      </section>
      <p role="note" aria-label="How defects are counted" className="text-xs text-[var(--muted-foreground)]">
        Defects are counted when they target this release, are fixed in it, or were found in its runs and tasks. A defect
        that is fixed and waiting for a retest, or deferred, is shown but not counted as open. A requirement is covered
        only by an approved test case.
      </p>
      {open && <ScopePanel releaseId={releaseId} projectId={projectId} kind={open} />}

      <Checklist readiness={r} canEdit={canPlan} />

      <Card>
        <CardHeader>
          <CardTitle>Sign-offs</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 text-sm">
          {(history.data ?? []).length === 0 && <p className="text-[var(--muted-foreground)]">Not signed off yet.</p>}
          {history.data?.map((s) => (
            <div key={s.id} className="rounded-[var(--radius-card)] border border-[var(--border)] p-3">
              <p className="font-medium">
                {s.signed_by_name ?? 'Someone'} · {formatWhen(s.signed_at)}
                {s.scope_changed_since && <Badge tone="warning" className="ml-2">Changed since</Badge>}
              </p>
              {s.note && <p className="whitespace-pre-wrap">{s.note}</p>}
              {s.override_reason && (
                <p className="text-[var(--muted-foreground)]">
                  Signed with: {s.snapshot.overridden.join('; ')}. Reason: {s.override_reason}
                </p>
              )}
              <p className="text-xs text-[var(--muted-foreground)]">
                As signed: {s.snapshot.figures.tasks_done} of {s.snapshot.figures.scope.tasks} tasks done,{' '}
                {s.snapshot.figures.cases.passed} test cases passed, {s.snapshot.figures.defects.open_total} defects open.
              </p>
            </div>
          ))}
        </CardContent>
      </Card>
      <SignOffDialog open={signing} onClose={() => setSigning(false)} releaseId={releaseId} readiness={r} />
    </div>
  )
}

function ScopePanel({ releaseId, projectId, kind }: { releaseId: string; projectId: string; kind: ScopeKind }) {
  const query = useQuery({ queryKey: ['release', releaseId, 'scope', kind], queryFn: () => getReleaseScope(releaseId, kind) })
  return (
    <Card>
      <CardHeader>
        <CardTitle>{SCOPE_LABEL[kind]} in this release</CardTitle>
      </CardHeader>
      <CardContent className="text-sm">
        {query.isLoading ? (
          <DetailSkeleton />
        ) : query.isError ? (
          <ErrorState message="Could not load the list." error={query.error} onRetry={() => query.refetch()} />
        ) : query.data?.items.length === 0 ? (
          <p className="text-[var(--muted-foreground)]">None.</p>
        ) : (
          <>
            <ul aria-label={`${SCOPE_LABEL[kind]} in this release`} className="flex flex-col gap-1">
              {query.data?.items.map((item) => (
                <li key={item.id} className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs">{item.display_id}</span>
                  <Link to={scopePath(kind, projectId, item.id)} className="underline-offset-2 hover:underline">
                    {item.title}
                  </Link>
                  {item.status && <Badge tone="neutral">{item.status}</Badge>}
                </li>
              ))}
            </ul>
            {(query.data?.total ?? 0) > (query.data?.items.length ?? 0) && (
              <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                Showing the first {query.data?.items.length} of {query.data?.total}.
              </p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  )
}

function Checklist({ readiness, canEdit }: { readiness: ReleaseReadiness; canEdit: boolean }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [text, setText] = useState('')
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['release', readiness.release_id] })
  const fail = (err: unknown) => showToast('error', err instanceof ApiError ? err.message : 'Could not change the checklist')
  const add = useMutation({ mutationFn: () => addChecklistItem(readiness.release_id, text), onSuccess: () => { setText(''); void refresh() }, onError: fail })
  const toggle = useMutation({ mutationFn: (v: { id: string; done: boolean }) => updateChecklistItem(v.id, { done: v.done }), onSuccess: refresh, onError: fail })
  const remove = useMutation({ mutationFn: (id: string) => deleteChecklistItem(id), onSuccess: refresh, onError: fail })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Checklist ({readiness.checklist.length - readiness.checklist_open} of {readiness.checklist.length} done)</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {readiness.checklist.length === 0 && <p className="text-[var(--muted-foreground)]">Nothing to check yet.</p>}
        <ul aria-label="Checklist" className="flex flex-col gap-1.5">
          {readiness.checklist.map((item) => (
            <li key={item.id} className="flex flex-wrap items-center gap-2">
              <label className="flex flex-1 items-center gap-2">
                <input
                  type="checkbox"
                  checked={item.done}
                  disabled={!canEdit || toggle.isPending}
                  onChange={(e) => toggle.mutate({ id: item.id, done: e.target.checked })}
                />
                <span className={item.done ? 'line-through' : undefined}>{item.text}</span>
              </label>
              {item.done && item.done_by_name && (
                <span className="text-xs text-[var(--muted-foreground)]">
                  {item.done_by_name}, {item.done_at ? formatDay(item.done_at) : ''}
                </span>
              )}
              {canEdit && (
                <Button variant="ghost" size="sm" aria-label={`Remove “${item.text}”`} onClick={() => remove.mutate(item.id)}>
                  Remove
                </Button>
              )}
            </li>
          ))}
        </ul>
        {canEdit && (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              if (text.trim()) add.mutate()
            }}
          >
            <Input aria-label="New checklist item" className="flex-1" value={text} maxLength={500} onChange={(e) => setText(e.target.value)} />
            <Button type="submit" size="sm" disabled={!text.trim() || add.isPending}>
              Add
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  )
}

function SignOffDialog({ open, onClose, releaseId, readiness }: { open: boolean; onClose: () => void; releaseId: string; readiness: ReleaseReadiness }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [note, setNote] = useState('')
  const [reason, setReason] = useState('')
  const problems = signOffProblems(readiness)
  const save = useMutation({
    mutationFn: () => signOffRelease(releaseId, { note: note.trim() || null, override_reason: problems.length ? reason.trim() || null : null }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['release', releaseId] })
      showToast('success', 'Release signed off')
      setNote('')
      setReason('')
      onClose()
    },
  })
  const error = save.error instanceof ApiError ? save.error : null
  return (
    <Dialog open={open} onClose={onClose} title={`Sign off ${readiness.release_name}`} className="max-w-lg">
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        <p>
          This records who signed, when, and the figures, scope and checklist as they are now. It cannot be changed or removed
          afterwards.
        </p>
        {problems.length > 0 && (
          <p role="note" className="rounded-[var(--radius-control)] bg-[var(--status-warning-bg)] px-3 py-2">
            {problems.join('; ')}. You can still sign off, with a reason.
          </p>
        )}
        <FormField id="signoff-note" label="Note">
          {(f) => <Textarea {...f} rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />}
        </FormField>
        {problems.length > 0 && (
          <FormField id="signoff-reason" label="Reason for signing off anyway" required error={error?.fields?.override_reason}>
            {(f) => <Textarea {...f} rows={2} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />}
          </FormField>
        )}
        <FormError>{error && !error.fields ? error.message : null}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" loading={save.isPending} disabled={problems.length > 0 && !reason.trim()}>
            Sign off
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}
