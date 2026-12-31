import { ErrorState } from '@/components/ui/empty-state'
import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import {
  compareRepoVersions,
  getRepoHistory,
  listRepoApprovals,
  listRepoVersions,
  type Approval,
} from '@/api/repository'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { formatWhen } from '@/lib/formatWhen'

const when = (iso: string) => formatWhen(iso)

const ACTION_LABEL: Record<string, string> = {
  'repository.testcase.created': 'Created',
  'repository.testcase.updated': 'Edited',
  'repository.testcase.copied_from_global': 'Copied from the library',
  'repository.testcase.submitted': 'Submitted for review',
  'repository.testcase.published': 'Published',
  'repository.testcase.step_approved': 'Step approved',
  'repository.testcase.approved': 'Approved',
  'repository.testcase.rejected': 'Sent back',
  'repository.testcase.withdrawn': 'Review withdrawn',
  'repository.testcase.deprecated': 'Deprecated',
  'repository.testcase.archived': 'Archived',
  'repository.testcase.restored': 'Restored',
  'repository.testcase.deleted': 'Deleted',
}

/** Versions (with a comparison), the reviews with their decisions and reasons, and the audit
 * activity of one repository test case. */
export function CaseHistoryDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { user } = useAuth()
  const canAudit = hasPermission(user, 'repository.audit.view')
  const versions = useQuery({ queryKey: ['repo-versions', id], queryFn: () => listRepoVersions(id) })
  const approvals = useQuery({ queryKey: ['repo-approvals', id], queryFn: () => listRepoApprovals(id) })
  const history = useQuery({
    queryKey: ['repo-history', id],
    queryFn: () => getRepoHistory(id),
    enabled: canAudit,
  })
  const [from, setFrom] = useState<number | null>(null)
  const [to, setTo] = useState<number | null>(null)

  const list = versions.data ?? []
  const latest = list.at(-1)?.version_number ?? 1
  const toV = to ?? latest
  const fromV = from ?? Math.max(1, toV - 1)
  const compare = useQuery({
    queryKey: ['repo-compare', id, fromV, toV],
    queryFn: () => compareRepoVersions(id, fromV, toV),
    enabled: list.length > 1 && fromV !== toV,
  })

  const versionOptions = list.map((v) => (
    <option key={v.version_number} value={v.version_number}>
      Version {v.version_number}
      {v.approved_at ? ' (approved)' : ''}
    </option>
  ))

  return (
    <Dialog open onClose={onClose} title="History and versions" className="max-w-3xl">
      <div className="flex flex-col gap-6 overflow-y-auto text-sm">
        <section aria-labelledby="hist-versions">
          <h3 id="hist-versions" className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Versions
          </h3>
          {versions.isError ? (
            <ErrorState error={versions.error} message="Could not load the version history." onRetry={() => versions.refetch()} />
          ) : versions.isLoading ? (
            <LoadingBlock label="Loading…" />
          ) : (
            <ul className="mb-3 flex flex-col gap-1">
              {list.map((v) => (
                <li key={v.version_number} className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">Version {v.version_number}</span>
                  {v.approved_at ? (
                    <Badge tone="positive">approved {when(v.approved_at)}</Badge>
                  ) : (
                    <Badge>not approved</Badge>
                  )}
                  <span className="text-xs text-[var(--muted-foreground)]">
                    {v.steps.length} step{v.steps.length === 1 ? '' : 's'} · created {when(v.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {list.length > 1 && (
            <div className="flex flex-col gap-3 rounded-[var(--radius-control)] border border-[var(--border)] p-3">
              <div className="flex flex-wrap items-end gap-3">
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="cmp-from">Compare</Label>
                  <Select id="cmp-from" className="w-48" value={String(fromV)} onChange={(e) => setFrom(Number(e.target.value))}>
                    {versionOptions}
                  </Select>
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor="cmp-to">with</Label>
                  <Select id="cmp-to" className="w-48" value={String(toV)} onChange={(e) => setTo(Number(e.target.value))}>
                    {versionOptions}
                  </Select>
                </div>
              </div>
              {fromV === toV ? (
                <p className="text-[var(--muted-foreground)]">Choose two different versions.</p>
              ) : compare.isLoading ? (
                <p className="text-[var(--muted-foreground)]">Comparing…</p>
              ) : compare.data ? (
                <div className="flex flex-col gap-3" aria-label="Version comparison">
                  {compare.data.title_changed && (
                    <Change label="Title" oldValue={compare.data.old_title} newValue={compare.data.new_title} />
                  )}
                  {compare.data.description_changed && (
                    <Change label="Description" oldValue={compare.data.old_description} newValue={compare.data.new_description} />
                  )}
                  {compare.data.field_changes.map((f) => (
                    <Change key={f.field} label={f.label} oldValue={f.old} newValue={f.new} />
                  ))}
                  {compare.data.steps
                    .filter((s) => s.change !== 'unchanged')
                    .map((s) => (
                      <Change
                        key={s.step_number}
                        label={`Step ${s.step_number} (${s.change})`}
                        oldValue={s.old_action ? `${s.old_action} → ${s.old_expected}` : null}
                        newValue={s.new_action ? `${s.new_action} → ${s.new_expected}` : null}
                      />
                    ))}
                  {!compare.data.title_changed &&
                    !compare.data.description_changed &&
                    compare.data.field_changes.length === 0 &&
                    compare.data.steps.every((s) => s.change === 'unchanged') && (
                      <p className="text-[var(--muted-foreground)]">No difference between these versions.</p>
                    )}
                </div>
              ) : (
                <p role="alert" className="text-[var(--status-serious)]">
                  Could not compare these versions.
                </p>
              )}
            </div>
          )}
        </section>

        <section aria-labelledby="hist-reviews">
          <h3 id="hist-reviews" className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Reviews
          </h3>
          {(approvals.data ?? []).length === 0 ? (
            <p className="text-[var(--muted-foreground)]">Never submitted for review.</p>
          ) : (
            <ul className="flex flex-col gap-3">
              {(approvals.data ?? []).map((a) => (
                <ReviewItem key={a.id} a={a} />
              ))}
            </ul>
          )}
        </section>

        {canAudit && (
          <section aria-labelledby="hist-activity">
            <h3 id="hist-activity" className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              Activity
            </h3>
            <ol className="flex flex-col gap-1">
              {(history.data ?? []).map((h) => (
                <li key={h.id} className="flex flex-wrap gap-x-2">
                  <span className="text-[var(--muted-foreground)]">{when(h.created_at)}</span>
                  <span className="font-medium">{ACTION_LABEL[h.action] ?? h.action}</span>
                  <span>by {h.user_name ?? 'unknown'}</span>
                  {typeof h.event_metadata.reason === 'string' && (
                    <span className="text-[var(--muted-foreground)]">: {h.event_metadata.reason}</span>
                  )}
                </li>
              ))}
            </ol>
          </section>
        )}
      </div>
      <DialogFooter>
        <Button variant="outline" size="sm" onClick={onClose}>
          Close
        </Button>
      </DialogFooter>
    </Dialog>
  )
}

function Change({ label, oldValue, newValue }: { label: string; oldValue: string | null; newValue: string | null }) {
  return (
    <div>
      <div className="text-xs font-semibold">{label}</div>
      {oldValue !== null && (
        <p className="whitespace-pre-line rounded-[var(--radius-control)] bg-[var(--status-serious-bg)] px-2 py-1 text-[var(--status-serious)]">
          <span className="sr-only">Before: </span>
          {oldValue}
        </p>
      )}
      {newValue !== null && (
        <p className="mt-1 whitespace-pre-line rounded-[var(--radius-control)] bg-[var(--status-good-bg)] px-2 py-1 text-[var(--status-good)]">
          <span className="sr-only">After: </span>
          {newValue}
        </p>
      )}
    </div>
  )
}

function ReviewItem({ a }: { a: Approval }) {
  return (
    <li className="rounded-[var(--radius-control)] border border-[var(--border)] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Version {a.version_number}</span>
        <Badge tone={a.status === 'approved' ? 'positive' : a.status === 'pending' ? 'warning' : 'neutral'}>
          {a.status}
        </Badge>
        <span className="text-xs text-[var(--muted-foreground)]">
          submitted {when(a.submitted_at)} by {a.submitted_by_name ?? 'someone'}
        </span>
      </div>
      <ul className="mt-2 flex flex-col gap-1">
        {a.decisions.map((d) => (
          <li key={d.step_order}>
            <span className="font-medium">{d.step_name}:</span> {d.decision} by {d.decided_by_name ?? 'someone'}
            <span className="text-xs text-[var(--muted-foreground)]"> · {when(d.decided_at)}</span>
            {d.reason && <p className="ml-3 text-[var(--muted-foreground)]">Reason: {d.reason}</p>}
          </li>
        ))}
        {a.status === 'pending' && a.waiting_for && (
          <li className="text-[var(--muted-foreground)]">Waiting for: {a.waiting_for}</li>
        )}
      </ul>
    </li>
  )
}
