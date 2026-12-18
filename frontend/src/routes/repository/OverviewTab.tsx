import { LoadingBlock } from '@/components/ui/skeleton'
import { useQuery } from '@tanstack/react-query'

import { getRepositoryAnalytics } from '@/api/repositoryAllocation'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { CountUp } from '@/components/ui/count-up'
import { EmptyState } from '@/components/ui/empty-state'

function Tile({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <Card className="qth-lift relative overflow-hidden before:absolute before:inset-x-0 before:top-0 before:h-0.5 before:bg-[image:var(--gradient-brand)]">
      <CardHeader className="pb-1">
        <CardTitle as="h3" className="text-xs font-medium">
          {label}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-2xl font-bold leading-tight tracking-tight tabular-nums"><CountUp value={String(value)} /></p>
        {hint && <p className="truncate text-xs text-[var(--muted-foreground)]" title={hint}>{hint}</p>}
      </CardContent>
    </Card>
  )
}

/** A labelled horizontal bar list; the numbers are always shown, so colour is never the only cue. */
function Bars({ rows, label }: { rows: { name: string; value: number }[]; label: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  if (rows.every((r) => r.value === 0)) {
    return <p className="text-sm text-[var(--muted-foreground)]">Nothing to show yet.</p>
  }
  return (
    <ul aria-label={label} className="flex flex-col gap-2">
      {rows.map((r) => (
        <li key={r.name} className="grid grid-cols-[9rem_1fr_3rem] items-center gap-2 text-sm">
          <span className="truncate" title={r.name}>
            {r.name}
          </span>
          <span className="h-2 rounded-[var(--radius-control)] bg-[var(--muted)]" aria-hidden>
            <span className="qth-grow block h-2 rounded-[var(--radius-control)] bg-[image:var(--gradient-brand)]" style={{ width: `${(r.value / max) * 100}%` }} />
          </span>
          <span className="text-right tabular-nums">{r.value}</span>
        </li>
      ))}
    </ul>
  )
}

const STATUS_LABEL: Record<string, string> = {
  draft: 'Draft',
  ready_for_review: 'In review',
  approved: 'Approved',
  deprecated: 'Deprecated',
}
const RUN_LABEL: Record<string, string> = {
  pending: 'Pending',
  in_progress: 'In progress',
  passed: 'Passed',
  failed: 'Failed',
  blocked: 'Blocked',
  ignored: 'Ignored',
}

/** ADR-170: repository health, reuse, allocation and execution progress in one place. */
export function OverviewTab() {
  const query = useQuery({ queryKey: ['repo-analytics'], queryFn: getRepositoryAnalytics })
  if (query.isLoading) return <LoadingBlock label="Loading…" />
  if (query.isError || !query.data) {
    return (
      <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
        Could not load the overview.
      </p>
    )
  }
  const { repository: repo, allocation: alloc } = query.data
  if (repo.total === 0 && !alloc?.cases) {
    return <EmptyState title="The repository is empty" description="Add test cases to see how the repository is doing." />
  }
  const h = repo.health
  return (
    <div className="flex flex-col gap-3">
      <div className="qth-stagger grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
        <Tile label="Test cases" value={repo.total} hint={repo.archived ? `${repo.archived} archived` : undefined} />
        <Tile label="Pending approvals" value={repo.pending_approvals} />
        <Tile label="Repository health" value={`${h.score}%`} hint="Cases with steps, an expected result and a domain" />
        <Tile
          label="Reuse"
          value={`${repo.reuse.reuse_rate}%`}
          hint={`${repo.reuse.never_allocated} approved never allocated`}
        />
        {alloc && (
          <>
            <Tile label="Active allocations" value={alloc.allocations.active} />
            <Tile label="Executed" value={`${alloc.execution_percent}%`} hint={`${alloc.executed} of ${alloc.cases}`} />
            <Tile
              label="Pass rate"
              value={alloc.pass_rate == null ? 'n/a' : `${alloc.pass_rate}%`}
              hint="Of passed and failed"
            />
            <Tile label="Overdue" value={alloc.overdue} hint={`${alloc.unassigned} unassigned`} />
          </>
        )}
      </div>
      <div className="qth-stagger grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle as="h3">By status</CardTitle>
          </CardHeader>
          <CardContent>
            <Bars
              label="Test cases by status"
              rows={Object.entries(repo.by_status).map(([k, v]) => ({ name: STATUS_LABEL[k] ?? k, value: v }))}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle as="h3">By domain</CardTitle>
          </CardHeader>
          <CardContent>
            <Bars label="Test cases by domain" rows={repo.domains.map((d) => ({ name: d.name, value: d.count }))} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle as="h3">Health issues</CardTitle>
          </CardHeader>
          <CardContent>
            <Bars
              label="Repository health issues"
              rows={[
                { name: 'No steps', value: h.no_steps },
                { name: 'No expected result', value: h.no_expected_result },
                { name: 'No domain', value: h.unclassified },
                { name: `Not revised in ${h.stale_days} days`, value: h.stale },
                { name: 'Deprecated', value: h.deprecated },
              ]}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle as="h3">Most reused test cases</CardTitle>
          </CardHeader>
          <CardContent>
            {repo.reuse.top.length === 0 ? (
              <p className="text-sm text-[var(--muted-foreground)]">No test case has been allocated yet.</p>
            ) : (
              <ol className="flex flex-col gap-1 text-sm">
                {repo.reuse.top.map((t) => (
                  <li key={t.test_case_id} className="flex justify-between gap-2">
                    <span className="truncate">
                      {t.display_id && <span className="mr-2 font-mono text-xs">{t.display_id}</span>}
                      {t.title}
                    </span>
                    <span className="shrink-0 text-[var(--muted-foreground)]">
                      {t.allocations} allocation{t.allocations === 1 ? '' : 's'} · {t.projects} project
                      {t.projects === 1 ? '' : 's'}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
      </div>
      {alloc && (
        <>
          <h2 className="sr-only">Allocated work</h2>
          <div className="qth-stagger grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <Card>
              <CardHeader>
                <CardTitle as="h3">Execution progress</CardTitle>
              </CardHeader>
              <CardContent>
                <Bars
                  label="Allocated test cases by result"
                  rows={Object.entries(alloc.progress).map(([k, v]) => ({ name: RUN_LABEL[k] ?? k, value: v }))}
                />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle as="h3">Requirement coverage</CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-2xl font-semibold">
                  {alloc.requirement_coverage.percent == null ? 'n/a' : `${alloc.requirement_coverage.percent}%`}
                </p>
                <p className="text-xs text-[var(--muted-foreground)]">
                  {alloc.requirement_coverage.covered} of {alloc.requirement_coverage.total} allocated test cases are
                  linked to a requirement in their project.
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle as="h3">By project</CardTitle>
              </CardHeader>
              <CardContent>
                <Bars
                  label="Allocated test cases by project"
                  rows={alloc.projects.map((p) => ({ name: `${p.project} (${p.executed} done)`, value: p.cases }))}
                />
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
