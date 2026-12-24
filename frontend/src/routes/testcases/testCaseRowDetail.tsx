import type { TestCase } from '@/api/testCases'
import type { RowDetailConfig } from '@/components/list/RowDetailDrawer'
import { LevelBadge } from '@/components/ui/LevelBadge'
import { QuarantinedBadge } from '@/components/ui/QuarantinedBadge'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { testCasePath } from '@/lib/entityRoutes'
import { formatWhen } from '@/lib/formatWhen'
import { levelTone } from '@/lib/statusTones'
import { ExecutionStatusBadge } from './ExecutionStatusBadge'
import { STATUS_DISPLAY } from './statusDisplay'

/** What the side drawer shows for one test case in the list. */
export function testCaseDetailConfig(deps: {
  projectName: (projectId: string) => string
  assigneeName: (userId: string) => string
}): RowDetailConfig<TestCase> {
  return {
    entity: 'test case',
    title: (tc) => tc.title,
    badges: (tc) => (
      <>
        <ExecutionStatusBadge status={tc.execution_status} />
        <StatusBadge tone={STATUS_DISPLAY[tc.status].tone}>Review: {tc.review_status_label ?? tc.status_label}</StatusBadge>
        <LevelBadge tone={levelTone(tc.priority)}>{tc.priority} priority</LevelBadge>
        {tc.quarantined && <QuarantinedBadge title={tc.quarantine_reason} />}
      </>
    ),
    fields: (tc) => [
      { label: 'Test Case ID', value: <span className="font-mono text-xs">{tc.display_id ?? tc.id.slice(0, 8)}</span> },
      { label: 'Project', value: deps.projectName(tc.project_id) },
      { label: 'Module', value: tc.module_path ?? 'Ungrouped' },
      { label: 'Test type', value: tc.test_type ?? '—' },
      { label: 'Severity', value: tc.severity ?? '—' },
      { label: 'Automation', value: tc.automation_status ?? '—' },
      { label: 'Environment', value: tc.environment ?? '—' },
      { label: 'Requirement', value: tc.requirement_ref ?? '—' },
      { label: 'Assignee', value: tc.assignee_id ? deps.assigneeName(tc.assignee_id) : 'Unassigned' },
      { label: 'Executed by', value: tc.last_executed_by ?? '—' },
      { label: 'Last execution', value: formatWhen(tc.last_executed_at) },
      { label: 'Version', value: `v${tc.version_number}` },
      { label: 'Steps', value: tc.steps.length },
      { label: 'Created', value: new Date(tc.created_at).toLocaleDateString() },
    ],
    description: (tc) => tc.description,
    href: (tc) => testCasePath(tc.project_id, tc.id),
  }
}
