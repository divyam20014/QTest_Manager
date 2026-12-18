import { Link } from 'react-router-dom'

import { listDefectRetests, type Defect } from '@/api/defects'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { LoadingBlock } from '@/components/ui/skeleton'
import { retestOutcome } from '@/lib/defectWorkflow'
import { formatWhen } from '@/lib/formatWhen'
import { ExecutionStatusBadge } from '@/routes/testcases/ExecutionStatusBadge'
import { testRunPath } from '@/lib/entityRoutes'

export function RetestResultBanner({
  defect,
  awaiting,
  canRecord,
  canClose,
  pending,
  onRecord,
}: {
  defect: Defect
  awaiting: Awaited<ReturnType<typeof listDefectRetests>>
  canRecord: boolean
  canClose: boolean
  pending: boolean
  onRecord: (result: 'pass' | 'fail', runCaseId: string) => void
}) {
  return (
    <section aria-label="Retest result" className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-[var(--status-info)] bg-[var(--status-info-bg)] p-4">
      <div>
        <h2 className="text-sm font-semibold">A retest has been executed</h2>
        <p className="text-xs text-[var(--muted-foreground)]">
          Record what it showed to move {defect.display_id ?? 'this defect'} on. The retest run is not changed, and every earlier execution stays in
          the history.
        </p>
      </div>
      <ul className="flex flex-col gap-2">
        {awaiting.map((r) => {
          const outcome = retestOutcome(r.run_case_status)
          return (
            <li key={r.test_run_case_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="min-w-0">
                <span className="font-mono text-xs">{r.test_case_display_id ?? ''}</span> {r.test_case_title}{' '}
                <span className="text-xs text-[var(--muted-foreground)]">
                  in {r.test_run_name}: {outcome === 'pass' ? 'Passed' : 'Failed'}
                </span>
              </span>
              {canRecord && outcome === 'pass' && (
                <Button size="sm" loading={pending} onClick={() => onRecord('pass', r.test_run_case_id)}>
                  {canClose ? 'Retest passed: Close' : 'Retest passed: Verify'}
                </Button>
              )}
              {canRecord && outcome === 'fail' && (
                <Button size="sm" variant="destructive" loading={pending} onClick={() => onRecord('fail', r.test_run_case_id)}>
                  Retest failed: Reopen
                </Button>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

export function RetestsTab({
  defect,
  retests,
  loading,
  canStart,
  onStart,
}: {
  defect: Defect
  retests: Awaited<ReturnType<typeof listDefectRetests>>
  loading: boolean
  canStart: boolean
  onStart: () => void
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Retests</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-xs text-[var(--muted-foreground)]">
          Each retest is its own run case in a Retest run, so earlier executions are never overwritten: the original failure and every retest stay
          on record, newest last.
        </p>
        {canStart && (
          <div>
            <Button size="sm" onClick={onStart}>
              Start retest
            </Button>
          </div>
        )}
        {loading ? (
          <LoadingBlock label="Loading retests…" />
        ) : retests.length === 0 ? (
          <p className="text-sm text-[var(--muted-foreground)]">
            {defect.status === 'Fixed' ? 'This defect is Fixed. Start a retest to verify the fix.' : 'No retest has been started for this defect.'}
          </p>
        ) : (
          <ol aria-label="Retest timeline" className="flex flex-col gap-3">
            {[...retests]
              .sort((a, b) => a.created_at.localeCompare(b.created_at))
              .map((r) => (
                <li key={r.test_run_case_id} className="flex flex-col gap-1 rounded-[var(--radius-card)] border border-[var(--border)] p-3 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link to={testRunPath(defect.project_id, r.test_run_id)} className="font-medium underline-offset-2 hover:underline">
                      {r.test_run_name}
                    </Link>
                    <span className="font-mono text-xs">{r.test_case_display_id ?? ''}</span>
                    <span className="min-w-0 truncate text-xs text-[var(--muted-foreground)]">{r.test_case_title}</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
                    <span className="inline-flex items-center gap-1.5">
                      Run case: <ExecutionStatusBadge status={runCaseLabel(r.run_case_status)} />
                    </span>
                    <span>Result recorded: {r.result ? (r.result === 'pass' ? 'Passed' : 'Failed') : 'Not yet'}</span>
                    <span>Tester: {r.executed_by_name ?? r.assigned_to_name ?? '—'}</span>
                    <span>Executed: {formatWhen(r.executed_at)}</span>
                    {r.result_recorded_at && <span>Recorded: {formatWhen(r.result_recorded_at)}</span>}
                    {r.run_case_status !== 'passed' && r.run_case_status !== 'failed' && (
                      <Link to={`/test-run-cases/${r.test_run_case_id}?runId=${r.test_run_id}`} className="text-[var(--link)] underline underline-offset-2">
                        Open in Execution Console
                      </Link>
                    )}
                  </div>
                </li>
              ))}
          </ol>
        )}
      </CardContent>
    </Card>
  )
}

/** Run case status as the execution-status words (passed -> Pass ...), reusing the execution pill. */
export function runCaseLabel(status: string): string {
  const map: Record<string, string> = { passed: 'Pass', failed: 'Fail', blocked: 'Blocked', ignored: 'N/A' }
  return map[status] ?? 'Not Run'
}
