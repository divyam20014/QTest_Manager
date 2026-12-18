import { useEffect, useRef } from 'react'
import { AlertTriangle, CheckCircle2, CircleDot, XCircle } from 'lucide-react'
import { Link } from 'react-router-dom'

import { type TestRun, type TestRunCase } from '@/api/execution'
import { type BadgeTone } from '@/components/ui/badge'
import { buttonVariants } from '@/components/ui/button'
import { formatDurationMs } from '@/lib/duration'
import { cn } from '@/lib/utils'

export const SUMMARY_ICON: Partial<Record<BadgeTone, typeof CircleDot>> = {
  positive: CheckCircle2,
  critical: XCircle,
  warning: AlertTriangle,
  neutral: CircleDot,
}

export const SUMMARY_COLOR: Partial<Record<BadgeTone, string>> = {
  positive: 'var(--status-good)',
  critical: 'var(--status-serious)',
  warning: 'var(--status-warning)',
}

// BRD FR-EXEC-03: the end-of-queue summary. Every figure is read from the
// run the console already has loaded -- nothing is estimated.
export function RunSummary({
  run,
  runId,
  projectId,
  defectCount,
  othersRemaining,
}: {
  run: TestRun
  runId: string
  projectId: string
  defectCount: number
  othersRemaining: number
}) {
  const ref = useRef<HTMLElement>(null)
  // The summary appears below the last step; bring it into view once.
  useEffect(() => {
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ref.current?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'nearest' })
  }, [])

  const count = (status: TestRunCase['status']) => run.cases.filter((c) => c.status === status).length
  const stillOpen = count('pending') + count('in_progress')
  // Time actually spent executing: per case, from its first step being opened
  // to its last verdict. Cases still in progress are not counted.
  const executedMs = run.cases.reduce((sum, c) => {
    if (!c.started_at || !c.completed_at) return sum
    return sum + Math.max(0, new Date(c.completed_at).getTime() - new Date(c.started_at).getTime())
  }, 0)
  const allTiles: { label: string; value: number; tone: BadgeTone }[] = [
    { label: 'Passed', value: count('passed'), tone: 'positive' },
    { label: 'Failed', value: count('failed'), tone: 'critical' },
    { label: 'Ignored', value: count('ignored'), tone: 'neutral' },
    { label: 'Blocked', value: count('blocked'), tone: 'critical' },
    { label: 'Open', value: stillOpen, tone: 'warning' },
  ]
  // Only show the Blocked tile when the run actually has blocked cases.
  const tiles = allTiles.filter((t) => t.label !== 'Blocked' || t.value > 0)

  return (
    <section
      ref={ref}
      aria-labelledby="run-summary-title"
      className=" shadow-md mt-4 flex flex-col gap-4 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-raised)] p-4"
    >
      <div>
        <h2 id="run-summary-title" className="text-base font-semibold">
          {stillOpen === 0 ? 'All test cases in this run have a result' : 'Your test cases in this run are done'}
        </h2>
        <p className="mt-1 text-sm text-[var(--muted-foreground)]">
          {run.name} · {run.cases.length} test case{run.cases.length === 1 ? '' : 's'}
          {othersRemaining > 0 &&
            ` · ${othersRemaining} assigned to other testers ${othersRemaining === 1 ? 'is' : 'are'} still open`}
        </p>
      </div>

      {/* Two across: the console's middle column is narrow even on a wide screen. */}
      <dl className="grid grid-cols-2 gap-2">
        {tiles.map((t) => {
          const Icon = SUMMARY_ICON[t.tone] ?? CircleDot
          return (
            <div
              key={t.label}
              className=" flex min-w-0 items-center justify-between gap-3 rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--muted)] px-3 py-2.5"
            >
              <dt className="flex min-w-0 items-center gap-1.5 text-sm text-[var(--muted-foreground)]">
                <Icon
                  className="size-4 shrink-0"
                  style={{ color: t.value > 0 ? SUMMARY_COLOR[t.tone] : undefined }}
                  aria-hidden="true"
                />
                <span className="truncate">{t.label}</span>
              </dt>
              <dd className="text-xl font-semibold tabular-nums">{t.value}</dd>
            </div>
          )
        })}
      </dl>

      <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
        <div className="flex gap-2">
          <dt className="text-[var(--muted-foreground)]">Execution time</dt>
          <dd className="font-medium tabular-nums" title={`${executedMs.toLocaleString()} ms`}>
            {formatDurationMs(executedMs)}
          </dd>
        </div>
        <div className="flex gap-2">
          <dt className="text-[var(--muted-foreground)]">Defects raised</dt>
          <dd className="font-medium tabular-nums">{defectCount}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="text-[var(--muted-foreground)]">Run status</dt>
          <dd className="font-medium">{run.finished_at ? 'Finished' : run.paused_at ? 'Paused' : 'Active'}</dd>
        </div>
      </dl>

      <div className="flex flex-wrap gap-2 max-md:flex-col">
        <Link to={`/test-runs/${runId}`} className={cn(buttonVariants(), 'max-md:h-12 max-md:text-base')}>
          Back to the run
        </Link>
        <Link
          to={`/reporting?project=${projectId}`}
          className={cn(buttonVariants({ variant: 'outline' }), 'max-md:h-12 max-md:text-base')}
        >
          View report
        </Link>
      </div>
    </section>
  )
}
