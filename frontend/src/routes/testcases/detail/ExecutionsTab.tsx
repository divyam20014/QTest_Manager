import { ResponsiveTable } from '@/components/table/ResponsiveTable'
import { Link } from 'react-router-dom'
import {} from '@/routes/defects/DefectActionDialogs'
import type { HistoryEntry } from '@/api/history'
import { HistoryTimeline } from '@/components/HistoryTimeline'
import { changesOf } from '@/lib/historyChanges'
import { LoadingBlock } from '@/components/ui/skeleton'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ExecutionStatusBadge } from '../ExecutionStatusBadge'
import { formatWhen } from '@/lib/formatWhen'
import { defectPath, testRunPath } from '@/lib/entityRoutes'
import { TEST_CASE_HISTORY_ACTION_LABEL } from '@/routes/testcases/detail/detailShared'

export function ExecutionsTab({
  loading,
  data,
  testCaseId,
  projectId,
}: {
  loading: boolean
  data: { items: import('@/api/testCases').TestCaseExecution[]; total: number } | undefined
  testCaseId: string
  projectId: string
}) {
  void testCaseId
  return (
    <Card>
      <CardHeader>
        <CardTitle>Execution history</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-xs text-[var(--muted-foreground)]">
          One row per time this test case was run, newest first. Executing happens in a test run, so the definition
          above is never overwritten.
        </p>
        {loading ? (
          <LoadingBlock label="Loading executions…" />
        ) : !data || data.items.length === 0 ? (
          <p className="text-sm text-[var(--muted-foreground)]">This test case has not been executed yet.</p>
        ) : (
          <ResponsiveTable
            label="Execution history"
            rows={data.items}
            rowKey={(e) => e.test_run_case_id}
            columns={[
              {
                key: 'c0',
                header: 'Run',
                card: 'title',
                cell: (e) => (
                  <>
                    <Link to={testRunPath(projectId, e.test_run_id)} className="underline-offset-2 hover:underline">
                      {e.run_name}
                    </Link>
                  </>
                ),
              },
              { key: 'c1', header: 'Date', tdClassName: 'whitespace-nowrap', cell: (e) => formatWhen(e.executed_at) },
              { key: 'c2', header: 'Executed by', cell: (e) => e.executed_by_name ?? '—' },
              {
                key: 'c3',
                header: 'Status',
                cell: (e) => (
                  <>
                    <ExecutionStatusBadge status={e.execution_status} />
                  </>
                ),
              },
              {
                key: 'c4',
                header: 'Actual result',
                tdClassName: 'max-w-[24rem] whitespace-pre-wrap break-words',
                cell: (e) =>
                  e.actual_result || e.blocked_reason || <span className="text-[var(--muted-foreground)]">—</span>,
              },
              { key: 'c5', header: 'Version', cell: (e) => <>v{e.version_number}</> },
              {
                key: 'c6',
                header: 'Defects',
                cell: (e) => (
                  <>
                    {e.defects.length === 0 ? (
                      '—'
                    ) : (
                      <span className="flex flex-wrap gap-x-2">
                        {e.defects.map((d) => (
                          <Link key={d.id} to={defectPath(projectId, d.id)} className="underline underline-offset-2">
                            {d.display_id ?? d.title}
                          </Link>
                        ))}
                      </span>
                    )}
                  </>
                ),
              },
            ]}
          />
        )}
        {data && data.total > data.items.length && (
          <p className="text-xs text-[var(--muted-foreground)]">
            Showing the latest {data.items.length} of {data.total} executions.
          </p>
        )}
      </CardContent>
    </Card>
  )
}

/** Audit timeline for this test case, with before / after values where the event recorded them. */
export function HistoryTab({ entries }: { entries: HistoryEntry[] | undefined }) {
  return (
    <HistoryTimeline
      entries={entries?.map((e) => ({
        id: e.id,
        action: e.action,
        user_name: e.user_name,
        created_at: e.created_at,
        changes: changesOf(e.event_metadata),
      }))}
      labels={TEST_CASE_HISTORY_ACTION_LABEL}
    />
  )
}
