import {} from '@/routes/defects/DefectActionDialogs'
import { type TestCase } from '@/api/testCases'
import { MarkdownText } from '@/components/Markdown'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ExecutionStatusBadge } from '../ExecutionStatusBadge'
import { formatWhen } from '@/lib/formatWhen'
import { STATUS_DISPLAY } from '../statusDisplay'
import { Field } from '@/routes/testcases/detail/detailShared'

export function DetailsCard({ testCase, usersById }: { testCase: TestCase; usersById: Map<string, string> }) {
  const dash = <span className="text-[var(--muted-foreground)]">—</span>
  return (
    <Card>
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Test Case ID">
          {testCase.display_id ? <span className="font-mono">{testCase.display_id}</span> : dash}
        </Field>
        <Field label="Requirement / User Story ID">{testCase.requirement_ref ?? dash}</Field>
        <Field label="Module">{testCase.module_path ?? 'Ungrouped'}</Field>
        <Field label="Test Type">{testCase.test_type ?? dash}</Field>
        <Field label="Priority">{testCase.priority}</Field>
        <Field label="Severity">{testCase.severity ?? dash}</Field>
        <Field label="Automation Status">{testCase.automation_status ?? dash}</Field>
        <Field label="Environment">{testCase.environment ?? dash}</Field>
        <Field label="Created By">{testCase.created_by_name ?? usersById.get(testCase.created_by) ?? dash}</Field>
        <Field label="Assignee">
          {testCase.assignee_id ? (usersById.get(testCase.assignee_id) ?? 'Unknown') : 'Unassigned'}
        </Field>
        <Field label="Review Status">
          {STATUS_DISPLAY[testCase.status].label}
          {testCase.status === 'ready_for_review' && (
            <span className="text-xs text-[var(--muted-foreground)]">
              {' '}
              (reviewer: {testCase.reviewer_id ? (testCase.reviewer_name ?? 'Unknown') : 'anyone who can approve'})
            </span>
          )}
        </Field>
        <Field label="Description" wide>
          <MarkdownText source={testCase.description} />
        </Field>
        <Field label="Preconditions" wide>
          <MarkdownText source={testCase.preconditions ?? testCase.prerequisite} />
        </Field>
        <Field label="Test Data" wide>
          {testCase.test_data ? (
            <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-[var(--radius-control)] bg-[var(--muted)] p-2 font-mono text-xs">
              {testCase.test_data}
            </pre>
          ) : (
            dash
          )}
        </Field>
        <Field label="Expected Result" wide>
          <MarkdownText source={testCase.expected_result} />
        </Field>
        <Field label="Postconditions" wide>
          <MarkdownText source={testCase.postconditions} />
        </Field>
        {(testCase.scenario_id || testCase.scenario_description) && (
          <Field label="Scenario" wide>
            {[testCase.scenario_id, testCase.scenario_description].filter(Boolean).join(' - ')}
          </Field>
        )}
        <div className="border-l border-[var(--border)] pl-3 sm:col-span-2 lg:col-span-3">
          <p className="text-xs text-[var(--muted-foreground)]">
            Latest execution{' '}
            <span className="italic">(read-only: results are recorded in test runs, never on the definition)</span>
          </p>
          {testCase.execution_status === 'Not Run' ? (
            <p className="mt-1 text-sm">Not yet executed.</p>
          ) : (
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
              <ExecutionStatusBadge status={testCase.execution_status} />
              <span>
                by {testCase.last_executed_by ?? 'Unknown'} on {formatWhen(testCase.last_executed_at)}
              </span>
              {testCase.last_actual_result && (
                <span className="text-[var(--muted-foreground)]">Actual: {testCase.last_actual_result}</span>
              )}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

export function StepsCard({ testCase }: { testCase: TestCase }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Steps</CardTitle>
      </CardHeader>
      <CardContent>
        <ol className="flex flex-col gap-3 text-sm">
          {testCase.steps.map((step) => (
            <li key={step.step_number} className="border-b border-[var(--border)] pb-3 last:border-0">
              <p className="break-words font-medium">
                {step.step_number}. {step.action}
              </p>
              {step.test_data && (
                <p className="mt-0.5 break-words text-[var(--muted-foreground)]">Test data: {step.test_data}</p>
              )}
              <p className="mt-0.5 break-words text-[var(--muted-foreground)]">Expected: {step.expected}</p>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  )
}
