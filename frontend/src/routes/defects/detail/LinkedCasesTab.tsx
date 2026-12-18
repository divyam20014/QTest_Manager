import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Unlink } from 'lucide-react'
import { Link } from 'react-router-dom'
import { listDefectTestCases, type Defect } from '@/api/defects'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { IconButton } from '@/components/ui/icon-button'
import { LoadingBlock } from '@/components/ui/skeleton'
import { formatWhen } from '@/lib/formatWhen'
import { ExecutionStatusBadge } from '@/routes/testcases/ExecutionStatusBadge'
import { TestCasePicker } from '../pickers'
import { testCasePath, testRunPath } from '@/lib/entityRoutes'
import { dash } from '@/routes/defects/detail/detailShared'

export function LinkedCasesTab({
  defect,
  cases,
  loading,
  canEdit,
  busy,
  onLink,
  onUnlink,
}: {
  defect: Defect
  cases: Awaited<ReturnType<typeof listDefectTestCases>>
  loading: boolean
  canEdit: boolean
  busy: boolean
  onLink: (testCaseId: string) => void
  onUnlink: (tc: { id: string; display_id: string | null }) => void
}) {
  type LinkedCase = (typeof cases)[number]
  const linkedCaseColumns: ResponsiveColumn<LinkedCase>[] = [
    {
      key: 'id',
      header: 'Test Case ID',
      card: 'meta',
      tdClassName: 'whitespace-nowrap',
      cell: (c) => (
        <Link to={testCasePath(defect.project_id, c.id)} className="font-mono text-xs underline-offset-2 hover:underline">
          {c.display_id ?? c.id.slice(0, 8)}
        </Link>
      ),
    },
    { key: 'title', header: 'Title', card: 'title', cell: (c) => c.title },
    { key: 'module', header: 'Module', cell: (c) => c.module_path ?? c.module_name ?? dash },
    { key: 'status', header: 'Latest execution', card: 'badge', cell: (c) => <ExecutionStatusBadge status={c.latest_execution_status} /> },
    { key: 'date', header: 'Date', tdClassName: 'whitespace-nowrap text-xs', cell: (c) => formatWhen(c.latest_execution_at) },
    { key: 'tester', header: 'Tester', cell: (c) => c.latest_executed_by_name ?? dash },
    {
      key: 'run',
      header: 'Run',
      cell: (c) => (
        <>
          {c.test_run_id ? (
            <Link to={testRunPath(defect.project_id, c.test_run_id)} className="underline underline-offset-2">
              {c.test_run_name ?? 'Run'}
            </Link>
          ) : (
            dash
          )}
          {c.raised_from_run_case_id && <span className="block text-xs text-[var(--muted-foreground)]">Raised from this run</span>}
        </>
      ),
    },
  ]
  return (
    <Card>
      <CardHeader>
        <CardTitle>Linked Test Cases</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-xs text-[var(--muted-foreground)]">
          The test cases this defect was found by or affects. The same links show on each test case's Defects tab.
        </p>
        {canEdit && (
          <div className="max-w-xl">
            <TestCasePicker
              id="defect-link-case"
              projectId={defect.project_id}
              excludeIds={cases.map((c) => c.id)}
              label="Link another test case"
              disabled={busy}
              onPick={(item) => onLink(item.id)}
            />
          </div>
        )}
        {loading ? (
          <LoadingBlock label="Loading linked test cases…" />
        ) : cases.length === 0 ? (
          <p className="text-sm text-[var(--muted-foreground)]">No test case is linked to this defect yet.</p>
        ) : (
          <ResponsiveTable
            label="Linked test cases"
            rows={cases}
            rowKey={(c) => c.id}
            columns={linkedCaseColumns}
            rowActions={
              canEdit
                ? (c) => (
                    <IconButton aria-label={`Unlink ${c.display_id ?? c.title}`} disabled={busy} onClick={() => onUnlink(c)}>
                      <Unlink aria-hidden="true" />
                    </IconButton>
                  )
                : undefined
            }
          />
        )}
      </CardContent>
    </Card>
  )
}
