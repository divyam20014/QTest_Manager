import { Link } from 'react-router-dom'

import { type RunCaseContext } from '@/api/execution'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { LoadingBlock } from '@/components/ui/skeleton'
import { isOverdue } from '@/lib/dueDate'
import { levelTone } from '@/lib/statusTones'
import { DefectStatusBadge } from '@/routes/defects/DefectStatusBadge'
import { formatDay } from '@/lib/formatWhen'

import { InfoRow } from './consoleShared'

export interface CaseDefect {
  id: string
  display_id: string | null
  title: string
  severity: string
  status: string
}

/** The right rail of the console: run and case facts, and the defects tied to this case. */
export function ExecutionDetailsRail({ context, caseDefects }: { context: RunCaseContext | undefined; caseDefects: CaseDefect[] }) {
  return (
  <aside aria-label="Execution details" className="flex shrink-0 flex-col gap-3 xl:w-72 xl:overflow-y-auto">
    <Card>
      <CardHeader>
        <CardTitle>Execution Info</CardTitle>
      </CardHeader>
      <CardContent>
        {context ? (
          <dl className="flex flex-col gap-2 text-xs">
            <InfoRow label="Run" value={context.run_name} />
            <InfoRow label="Project" value={context.project_name} />
            <div className="flex items-center justify-between gap-2">
              <dt className="text-[var(--muted-foreground)]">Priority</dt>
              <dd>
                <Badge tone={levelTone(context.priority)}>{context.priority}</Badge>
              </dd>
            </div>
            <InfoRow label="Version" value={`v${context.version_number}`} />
            {context.allocation_name && <InfoRow label="Allocation" value={context.allocation_name} />}
            {context.source_repo_version != null && (
              <InfoRow
                label="Repository version"
                value={`v${context.source_repo_version}${
                  context.repo_current_version != null && context.repo_current_version > context.source_repo_version
                    ? ` (v${context.repo_current_version} available)`
                    : ''
                }`}
              />
            )}
            <InfoRow label="Assignee" value={context.assignee_name ?? 'Unassigned'} />
            {context.due_date && (
              <InfoRow
                label="Due"
                value={`${formatDay(context.due_date)}${isOverdue(context.due_date, context.status) ? ' (overdue)' : ''}`}
              />
            )}
            {context.data_row_id && (
              <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] p-2">
                <p className="mb-1 font-medium text-[var(--foreground)]">
                  Data row: {context.data_row_name}
                </p>
                <ul className="flex flex-col gap-0.5">
                  {Object.entries(context.data_row_values ?? {}).map(([key, value]) => (
                    <li key={key} className="flex justify-between gap-2">
                      <span className="text-[var(--muted-foreground)]">{key}</span>
                      <span className="font-mono">{String(value)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {context.run_paused && (
              <div className="pt-1">
                <Badge tone="warning">Run Paused</Badge>
              </div>
            )}
            {context.run_finished && (
              <div className="pt-1">
                <Badge tone="neutral">Run Finished</Badge>
              </div>
            )}
          </dl>
        ) : (
          <LoadingBlock label="Loading execution info" rows={2} />
        )}
      </CardContent>
    </Card>

    <Card>
      <CardHeader>
        <CardTitle>Defects</CardTitle>
      </CardHeader>
      <CardContent>
        {caseDefects.length === 0 ? (
          <p className="text-xs text-[var(--muted-foreground)]">No defects reported or linked for this test case yet.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {caseDefects.map((d) => (
              <li key={d.id}>
                <Link
                  to={`/defects/${d.id}`}
                  className="flex flex-col gap-1 rounded-[var(--radius-control)] border border-[var(--border)] px-2.5 py-2 text-xs hover:bg-[var(--muted)]"
                >
                  <span className="flex items-center gap-1.5">
                    <span className="font-mono">{d.display_id ?? ''}</span>
                    <span className="truncate font-medium">{d.title}</span>
                  </span>
                  <span className="flex items-center gap-1.5">
                    <Badge tone={d.severity === 'Critical' || d.severity === 'High' ? 'critical' : 'neutral'}>
                      {d.severity}
                    </Badge>
                    <DefectStatusBadge status={d.status} />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  </aside>
  )
}
