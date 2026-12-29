import { useQuery } from '@tanstack/react-query'

import { getAIDashboard } from '@/api/aiCopilot'

// ADR-233: how the AI platform is used over the last 30 days. People who manage agents see
// the whole organization; everyone else sees their own runs and proposals.

function Figure({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="flex min-w-36 flex-col rounded-[var(--radius-card)] border border-[var(--border)] p-3">
      <dt className="text-xs text-[var(--muted-foreground)]">{label}</dt>
      <dd className="text-xl font-semibold tabular-nums">{value}</dd>
      {hint && <dd className="text-xs text-[var(--muted-foreground)]">{hint}</dd>}
    </div>
  )
}

export function DashboardStrip() {
  const query = useQuery({ queryKey: ['ai-dashboard'], queryFn: getAIDashboard, staleTime: 30_000 })
  const d = query.data
  if (!d) return null
  const runs = Object.values(d.runs_by_status).reduce((a, b) => a + b, 0)
  const failed = (d.runs_by_status.failed ?? 0) + (d.runs_by_status.expired ?? 0)
  const waiting = d.approvals_by_status.pending ?? 0
  const top = d.runs_by_agent[0]
  return (
    <section aria-labelledby="ai-dashboard-heading" className="flex flex-col gap-2">
      <h3 id="ai-dashboard-heading" className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
        {d.scope === 'organization' ? 'Your organization' : 'Your AI work'}, last {d.days} days
      </h3>
      <dl className="flex flex-wrap gap-2" data-testid="ai-dashboard">
        <Figure
          label="AI tasks"
          value={String(runs)}
          hint={failed ? `${failed} did not finish` : top ? `Most used: ${top.name}` : undefined}
        />
        <Figure label="Typical run time" value={d.median_seconds === null ? '—' : `${Math.round(d.median_seconds)}s`} hint="Median" />
        <Figure
          label="Drafts to review"
          value={String(d.drafts_pending)}
          hint={d.keep_rate === null ? undefined : `${Math.round(d.keep_rate * 100)}% of decided drafts kept`}
        />
        <Figure
          label="Suggested changes waiting"
          value={String(waiting)}
          hint={d.approvals_by_status.applied ? `${d.approvals_by_status.applied} applied` : undefined}
        />
      </dl>
    </section>
  )
}
