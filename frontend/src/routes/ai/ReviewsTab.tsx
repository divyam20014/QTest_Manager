import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, FileText } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import {
  type DraftBatch,
  type DraftDecisionResult,
  type DraftRecord,
  FINDING_LABEL,
  FINDING_TONE,
  decideDrafts,
  getReview,
  listReviews,
} from '@/api/aiDrafts'
import { ApiError } from '@/api/client'
import { submitForReview } from '@/api/testCases'
import { AIWarnings } from '@/components/ai/AIProgressNote'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FormError } from '@/components/ui/form-field'
import { Select } from '@/components/ui/select'
import { requirementPath, testCasePath } from '@/lib/entityRoutes'
import { useToast } from '@/lib/toast'
import { ApprovalsSection } from './ApprovalsSection'

// ADR-231: what AI runs created as drafts, for people to keep or discard. Keeping changes
// nothing; the record then goes through its usual review. Discarding deletes a draft.

const CAPABILITY_LABEL: Record<string, string> = {
  brd_to_drafts: 'Drafts from a BRD',
  generate_test_cases: 'Generated test cases',
}

const REVIEW_LABEL: Record<DraftRecord['review_status'], string> = {
  pending: 'To review',
  kept: 'Kept',
  discarded: 'Discarded',
}

const REVIEW_TONE: Record<DraftRecord['review_status'], 'info' | 'positive' | 'neutral'> = {
  pending: 'info',
  kept: 'positive',
  discarded: 'neutral',
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function ReviewsTab() {
  const [status, setStatus] = useState<'pending' | 'all'>('pending')
  const [openId, setOpenId] = useState<string | null>(null)
  const listQuery = useQuery({
    queryKey: ['ai-reviews', status],
    queryFn: () => listReviews({ status }),
  })

  if (openId) return <ReviewDetail executionId={openId} onBack={() => setOpenId(null)} />

  const items = listQuery.data ?? []
  return (
    <div className="flex flex-col gap-6">
      <ApprovalsSection />
      <section aria-labelledby="ai-drafts-heading" className="flex flex-col gap-4">
      <h3 id="ai-drafts-heading" className="text-sm font-semibold">
        Drafts
      </h3>
      <p className="max-w-3xl text-sm text-[var(--muted-foreground)]">
        Requirements and test cases the AI created as drafts. Keep the ones worth working on and discard the rest.
        Kept drafts then go through the usual review and approval.
      </p>
      <div className="w-52">
        <Select
          aria-label="Which drafts"
          value={status}
          onChange={(e) => setStatus(e.target.value as 'pending' | 'all')}
        >
          <option value="pending">Waiting for review</option>
          <option value="all">All</option>
        </Select>
      </div>
      {listQuery.isError ? (
        <ErrorState error={listQuery.error} onRetry={() => listQuery.refetch()} />
      ) : listQuery.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : items.length === 0 ? (
        <EmptyState
          title={status === 'pending' ? 'Nothing to review' : 'No AI drafts yet'}
          description="Create drafts from a BRD in the Knowledge tab, or generate test cases from a requirement."
          variant="empty"
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-[var(--border)]">
          <table className="w-full text-sm" data-testid="ai-reviews-table">
            <thead className="bg-[var(--muted)] text-left text-xs text-[var(--muted-foreground)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Drafts</th>
                <th scope="col" className="px-3 py-2 font-medium">Project</th>
                <th scope="col" className="px-3 py-2 font-medium">To review</th>
                <th scope="col" className="px-3 py-2 font-medium">Started</th>
              </tr>
            </thead>
            <tbody>
              {items.map((b) => (
                <BatchRow key={b.execution_id} batch={b} onOpen={() => setOpenId(b.execution_id)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      </section>
    </div>
  )
}

function BatchRow({ batch, onOpen }: { batch: DraftBatch; onOpen: () => void }) {
  const c = batch.counts
  const total = c.requirements + c.test_cases
  return (
    <tr className="border-t border-[var(--border)]">
      <td className="px-3 py-2">
        <button type="button" className="text-left text-[var(--link)] hover:underline" onClick={onOpen}>
          {batch.source_title ?? CAPABILITY_LABEL[batch.capability] ?? batch.capability}
        </button>
        <p className="text-xs text-[var(--muted-foreground)]">
          {CAPABILITY_LABEL[batch.capability] ?? batch.capability} · {c.requirements} requirements, {c.test_cases} test
          cases
        </p>
      </td>
      <td className="px-3 py-2 text-xs">{batch.project_name ?? '—'}</td>
      <td className="px-3 py-2 text-xs">
        {c.pending} of {total}
      </td>
      <td className="px-3 py-2 text-xs">
        {when(batch.created_at)}
        {batch.started_by_name ? ` · ${batch.started_by_name}` : ''}
      </td>
    </tr>
  )
}

function flatten(records: DraftRecord[]): DraftRecord[] {
  return records.flatMap((r) => [r, ...flatten(r.children)])
}

function ReviewDetail({ executionId, onBack }: { executionId: string; onBack: () => void }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [skipped, setSkipped] = useState<DraftDecisionResult['skipped']>([])
  const detailQuery = useQuery({
    queryKey: ['ai-review', executionId],
    queryFn: () => getReview(executionId),
    // A run still working adds drafts as it goes.
    refetchInterval: (query) =>
      query.state.data && ['queued', 'running'].includes(query.state.data.status) ? 10000 : false,
  })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['ai-review', executionId] })
    void queryClient.invalidateQueries({ queryKey: ['ai-reviews'] })
  }
  const decide = useMutation({
    mutationFn: ({ ids, decision }: { ids: string[]; decision: 'keep' | 'discard' }) => decideDrafts(ids, decision),
    onSuccess: (result, { decision }) => {
      setSelected(new Set())
      setSkipped(result.skipped)
      refresh()
      if (result.decided.length)
        showToast('success', `${decision === 'keep' ? 'Kept' : 'Discarded'} ${result.decided.length}`)
    },
  })
  const submit = useMutation({
    mutationFn: async (records: DraftRecord[]) => {
      const failed: { id: string; reason: string }[] = []
      for (const r of records) {
        try {
          await submitForReview(r.entity_id)
        } catch (error) {
          failed.push({ id: r.id, reason: errorText(error, 'Could not submit it') })
        }
      }
      return { submitted: records.length - failed.length, failed }
    },
    onSuccess: ({ submitted, failed }) => {
      setSkipped(failed)
      refresh()
      if (submitted) showToast('success', `Submitted ${submitted} test case${submitted === 1 ? '' : 's'} for review`)
    },
  })

  const batch = detailQuery.data
  if (detailQuery.isError) return <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
  if (!batch) return <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>

  const all = flatten(batch.records)
  const byId = new Map(all.map((r) => [r.id, r]))
  const readyToSubmit = all.filter(
    (r) =>
      r.entity_type === 'test_case' &&
      r.review_status === 'kept' &&
      r.record_status === 'draft' &&
      r.missing_for_review.length === 0,
  )
  const busy = decide.isPending || submit.isPending
  const toggle = (id: string) =>
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const ids = [...selected]

  return (
    <div className="flex flex-col gap-4">
      <div>
        <Button variant="ghost" size="sm" onClick={onBack}>
          <ArrowLeft aria-hidden="true" className="size-4" /> All drafts
        </Button>
      </div>
      <div>
        <h3 className="text-base font-semibold">
          {batch.source_title ?? CAPABILITY_LABEL[batch.capability] ?? batch.capability}
        </h3>
        <p className="text-xs text-[var(--muted-foreground)]">
          {batch.project_name} · {batch.counts.requirements} requirements, {batch.counts.test_cases} test cases ·{' '}
          {batch.counts.pending} to review
          {['queued', 'running'].includes(batch.status) ? ' · still running, more drafts may appear' : ''}
        </p>
      </div>
      <AIWarnings warnings={batch.warnings} />
      <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--card)] p-2">
        <span className="text-xs text-[var(--muted-foreground)]">{selected.size} selected</span>
        <Button size="sm" disabled={busy || !selected.size} onClick={() => decide.mutate({ ids, decision: 'keep' })}>
          Keep
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={busy || !selected.size}
          onClick={() => decide.mutate({ ids, decision: 'discard' })}
        >
          Discard
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={busy || readyToSubmit.length === 0}
          onClick={() => submit.mutate(readyToSubmit)}
          title="Kept test cases that have every field a review needs"
        >
          Submit {readyToSubmit.length || ''} kept test case{readyToSubmit.length === 1 ? '' : 's'} for review
        </Button>
      </div>
      <FormError>{decide.error ? errorText(decide.error, 'That did not work') : null}</FormError>
      {skipped.length > 0 && (
        <ul role="alert" className="flex flex-col gap-1 rounded-[var(--radius-control)] bg-[var(--status-warning-bg)] p-2 text-xs">
          {skipped.map((s) => (
            <li key={s.id}>
              {byId.get(s.id)?.title ?? 'A draft'}: {s.reason}
            </li>
          ))}
        </ul>
      )}
      {batch.records.length === 0 ? (
        <EmptyState title="No drafts yet" description="The run has not created any drafts yet." variant="empty" />
      ) : (
        <ul className="flex flex-col gap-3" data-testid="ai-review-records">
          {batch.records.map((r) => (
            <RecordItem
              key={r.id}
              record={r}
              projectId={batch.project_id}
              selected={selected}
              onToggle={toggle}
              disabled={busy}
            />
          ))}
        </ul>
      )}
    </div>
  )
}

function RecordItem({
  record,
  projectId,
  selected,
  onToggle,
  disabled,
  nested = false,
}: {
  record: DraftRecord
  projectId: string
  selected: Set<string>
  onToggle: (id: string) => void
  disabled: boolean
  nested?: boolean
}) {
  const deleted = record.record_status === 'deleted'
  const decidable = record.review_status !== 'discarded' && !deleted
  const path =
    record.entity_type === 'requirement'
      ? requirementPath(projectId, record.entity_id)
      : testCasePath(projectId, record.entity_id)
  const kind = record.entity_type === 'requirement' ? 'Requirement' : 'Test case'
  const checkboxId = `ai-draft-${record.id}`
  return (
    <li
      className={
        nested
          ? 'rounded-[var(--radius-control)] border border-[var(--border)] p-2'
          : 'rounded-[var(--radius-card)] border border-[var(--border)] p-3'
      }
    >
      <div className="flex items-start gap-2">
        <input
          id={checkboxId}
          type="checkbox"
          className="mt-1"
          checked={selected.has(record.id)}
          disabled={disabled || !decidable}
          onChange={() => onToggle(record.id)}
          aria-label={`Select ${kind.toLowerCase()} ${record.title}`}
        />
        <div className="flex min-w-0 flex-1 flex-col gap-1 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            {deleted ? (
              <span className="font-medium line-through">{record.title}</span>
            ) : (
              <Link to={path} className="font-medium text-[var(--link)] hover:underline">
                {record.display_id ? `${record.display_id} · ` : ''}
                {record.title}
              </Link>
            )}
            <Badge tone={REVIEW_TONE[record.review_status]}>{REVIEW_LABEL[record.review_status]}</Badge>
            {!deleted && record.record_status !== 'draft' && <Badge tone="neutral">{record.record_status}</Badge>}
            {deleted && <Badge tone="neutral">Deleted</Badge>}
            {record.scenario_type && <Badge tone="info">{record.scenario_type}</Badge>}
          </div>
          <p className="flex flex-wrap items-center gap-x-3 text-xs text-[var(--muted-foreground)]">
            {record.entity_type === 'requirement' && (
              <span>{record.source_ref ? `BRD ${record.source_ref}` : 'No ID in the BRD'}</span>
            )}
            {record.citation && record.entity_type === 'requirement' && (
              <span className="inline-flex items-center gap-1">
                <FileText aria-hidden="true" className="size-3" />
                {record.citation.title}
                {record.citation.version_label ? ` ${record.citation.version_label}` : ''}
                {record.citation.page ? `, page ${record.citation.page}` : ''}
              </span>
            )}
            {record.missing_for_review.length > 0 && (
              <span>Before review: {record.missing_for_review.join(', ').toLowerCase()}</span>
            )}
          </p>
          {record.findings && record.findings.length > 0 && (
            <ul className="flex flex-col gap-1" aria-label="Insurance rule check">
              {record.findings.map((f, i) => (
                <li key={i} className="flex flex-wrap items-start gap-2 text-xs">
                  <Badge tone={FINDING_TONE[f.kind]}>{FINDING_LABEL[f.kind]}</Badge>
                  <span>
                    {f.message}
                    {f.rule ? ` (rule ${f.rule.name}, v${f.rule.version})` : ''}
                    {f.passage ? ` — ${f.passage.title}${f.passage.page ? `, page ${f.passage.page}` : ''}` : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {record.duplicates && record.duplicates.length > 0 && (
            <p className="text-xs text-[var(--status-warning)]">
              Looks like:{' '}
              {record.duplicates.map((d, i) => (
                <span key={d.id}>
                  {i > 0 && '; '}
                  <Link
                    className="text-[var(--link)] hover:underline"
                    to={
                      record.entity_type === 'requirement' ? requirementPath(projectId, d.id) : testCasePath(projectId, d.id)
                    }
                  >
                    {d.display_id ? `${d.display_id} ` : ''}
                    {d.title}
                  </Link>{' '}
                  ({d.score}% similar)
                </span>
              ))}
            </p>
          )}
          {record.children.length > 0 && (
            <ul className="mt-1 flex flex-col gap-2 pl-2" aria-label={`Test cases for ${record.title}`}>
              {record.children.map((child) => (
                <RecordItem
                  key={child.id}
                  record={child}
                  projectId={projectId}
                  selected={selected}
                  onToggle={onToggle}
                  disabled={disabled}
                  nested
                />
              ))}
            </ul>
          )}
        </div>
      </div>
    </li>
  )
}
