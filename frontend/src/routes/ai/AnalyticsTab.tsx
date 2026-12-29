import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import {
  type AnalyticsBaseline,
  type AnalyticsCapabilityRow,
  FEEDBACK_REASONS,
  getAIAnalytics,
} from '@/api/aiQuality'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { SegmentedToggle } from '@/components/ui/segmented'

// ADR-234: how each agent performs in real use, beside its measured baseline. For people who
// manage AI agents. Counts, rates and durations only; never content, never who rated what.

type Period = '7' | '30' | '90'

const PERIODS: { value: Period; label: string }[] = [
  { value: '7', label: '7 days' },
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
]

const REASON_LABEL = Object.fromEntries(FEEDBACK_REASONS.map((r) => [r.value, r.label.toLowerCase()]))

function pct(value: number | null): string {
  return value === null ? '—' : `${Math.round(value * 100)}%`
}

function secs(value: number | null): string {
  return value === null ? '—' : `${Math.round(value)}s`
}

function day(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

function Figure({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="flex min-w-36 flex-col rounded-[var(--radius-card)] border border-[var(--border)] p-3">
      <dt className="text-xs text-[var(--muted-foreground)]">{label}</dt>
      <dd className="text-xl font-semibold tabular-nums">{value}</dd>
      {hint && <dd className="text-xs text-[var(--muted-foreground)]">{hint}</dd>}
    </div>
  )
}

function metricValue(value: number | null, unit: string): string {
  if (value === null) return '—'
  if (unit === 'ratio') return pct(value)
  if (unit === 's') return `${Math.round(value)}s`
  return String(value)
}

function Baseline({ baseline }: { baseline: AnalyticsBaseline | null }) {
  if (!baseline) return <span className="text-[var(--muted-foreground)]">Not measured</span>
  return (
    <div className="flex flex-col gap-0.5">
      <ul className="flex flex-col gap-0.5">
        {baseline.metrics
          .filter((m) => m.key !== 'median_seconds')
          .map((m) => (
            <li key={m.key}>
              {m.label}: <span className="font-medium tabular-nums">{metricValue(m.value, m.unit)}</span>
            </li>
          ))}
      </ul>
      <span className="text-[var(--muted-foreground)]">
        {baseline.cases} cases · {baseline.model} · {day(baseline.run_at)}
      </span>
    </div>
  )
}

function outcome(row: AnalyticsCapabilityRow): string | null {
  if (row.drafts_kept + row.drafts_discarded > 0) {
    return `${pct(row.keep_rate)} of drafts kept (${row.drafts_kept} of ${row.drafts_kept + row.drafts_discarded})`
  }
  if (row.approvals_applied + row.approvals_rejected > 0) {
    return `${pct(row.apply_rate)} of changes applied (${row.approvals_applied} of ${row.approvals_applied + row.approvals_rejected})`
  }
  return null
}

export function AnalyticsTab() {
  const [period, setPeriod] = useState<Period>('30')
  const days = Number(period) as 7 | 30 | 90
  const query = useQuery({ queryKey: ['ai-analytics', days], queryFn: () => getAIAnalytics(days) })
  const data = query.data

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-[var(--muted-foreground)]">
          How each AI agent performs in real use, with its last measured score on test files beside it. Figures are
          counts and times only; who rated what is never shown.
        </p>
        <SegmentedToggle label="Period" options={PERIODS} value={period} onChange={setPeriod} />
      </div>

      {query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : !data ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : (
        <>
          <dl className="flex flex-wrap gap-2" data-testid="ai-analytics-totals">
            <Figure label="AI tasks" value={String(data.totals.runs)} hint={`Last ${data.days} days`} />
            <Figure label="Finished successfully" value={pct(data.totals.success_rate)} hint="Of tasks that finished" />
            <Figure
              label="Rated helpful"
              value={pct(data.totals.helpful_rate)}
              hint={`${data.totals.helpful + data.totals.not_helpful} ratings`}
            />
          </dl>

          {data.capabilities.length === 0 ? (
            <EmptyState title="No AI tasks in this period" description="Figures appear once people use the AI agents." />
          ) : (
            <section aria-labelledby="ai-analytics-capabilities" className="flex flex-col gap-2">
              <h3 id="ai-analytics-capabilities" className="text-sm font-semibold">
                By agent and task
              </h3>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[56rem] text-xs" data-testid="ai-analytics-table">
                  <thead className="text-left text-[var(--muted-foreground)]">
                    <tr>
                      <th scope="col" className="py-1 pr-3 font-medium">Agent and task</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">Tasks</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">Succeeded</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">With warnings</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">Time (median / slowest 10%)</th>
                      <th scope="col" className="py-1 pr-3 font-medium">Ratings</th>
                      <th scope="col" className="py-1 pr-3 font-medium">Outcome</th>
                      <th scope="col" className="py-1 font-medium">Measured score</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.capabilities.map((row) => (
                      <tr key={`${row.agent}/${row.capability}`} className="border-t border-[var(--border)] align-top">
                        <th scope="row" className="py-2 pr-3 text-left font-normal">
                          <span className="font-medium">{row.capability_name}</span>
                          <span className="block text-[var(--muted-foreground)]">{row.agent_name}</span>
                        </th>
                        <td className="py-2 pr-3 text-right tabular-nums">{row.runs}</td>
                        <td className="py-2 pr-3 text-right tabular-nums">{pct(row.success_rate)}</td>
                        <td className="py-2 pr-3 text-right tabular-nums">{row.with_warnings}</td>
                        <td className="py-2 pr-3 text-right tabular-nums">
                          {secs(row.median_seconds)} / {secs(row.p90_seconds)}
                        </td>
                        <td className="py-2 pr-3">
                          {row.helpful + row.not_helpful === 0 ? (
                            <span className="text-[var(--muted-foreground)]">None yet</span>
                          ) : (
                            <>
                              {pct(row.helpful_rate)} helpful ({row.helpful + row.not_helpful})
                              {row.top_reasons.length > 0 && (
                                <span className="block text-[var(--muted-foreground)]">
                                  Mostly: {row.top_reasons.map((r) => REASON_LABEL[r] ?? r).join(', ')}
                                </span>
                              )}
                            </>
                          )}
                        </td>
                        <td className="py-2 pr-3">{outcome(row) ?? <span className="text-[var(--muted-foreground)]">—</span>}</td>
                        <td className="py-2">
                          <Baseline baseline={row.baseline} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {data.versions.length > 0 && (
            <section aria-labelledby="ai-analytics-versions" className="flex flex-col gap-2">
              <h3 id="ai-analytics-versions" className="text-sm font-semibold">
                By agent version
              </h3>
              <p className="text-xs text-[var(--muted-foreground)]">
                Compare a new version of an agent with the one before it.
              </p>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[40rem] text-xs" data-testid="ai-analytics-versions">
                  <thead className="text-left text-[var(--muted-foreground)]">
                    <tr>
                      <th scope="col" className="py-1 pr-3 font-medium">Agent</th>
                      <th scope="col" className="py-1 pr-3 font-medium">Version</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">Tasks</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">Succeeded</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">Median time</th>
                      <th scope="col" className="py-1 pr-3 text-right font-medium">Rated helpful</th>
                      <th scope="col" className="py-1 font-medium">In use</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.versions.map((v) => (
                      <tr key={`${v.agent}/${v.version}`} className="border-t border-[var(--border)]">
                        <th scope="row" className="py-1 pr-3 text-left font-normal">{v.agent_name}</th>
                        <td className="py-1 pr-3 font-mono">{v.version}</td>
                        <td className="py-1 pr-3 text-right tabular-nums">{v.runs}</td>
                        <td className="py-1 pr-3 text-right tabular-nums">{pct(v.success_rate)}</td>
                        <td className="py-1 pr-3 text-right tabular-nums">{secs(v.median_seconds)}</td>
                        <td className="py-1 pr-3 text-right tabular-nums">
                          {v.ratings ? `${pct(v.helpful_rate)} (${v.ratings})` : '—'}
                        </td>
                        <td className="py-1">
                          {day(v.first_run_at)} – {day(v.last_run_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {data.baselines_without_use.length > 0 && (
            <section aria-labelledby="ai-analytics-baselines" className="flex flex-col gap-2">
              <h3 id="ai-analytics-baselines" className="text-sm font-semibold">
                Measured, not used in this period
              </h3>
              <ul className="grid gap-2 text-xs sm:grid-cols-2">
                {data.baselines_without_use.map((b) => (
                  <li key={b.capability} className="rounded-[var(--radius-card)] border border-[var(--border)] p-2">
                    <p className="font-medium">{b.capability.replace(/_/g, ' ')}</p>
                    <Baseline baseline={b} />
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  )
}
