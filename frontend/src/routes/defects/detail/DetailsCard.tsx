import { Link } from 'react-router-dom'

import { type Defect } from '@/api/defects'
import { MarkdownText } from '@/components/Markdown'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { LevelBadge } from '@/components/ui/LevelBadge'
import { formatWhen } from '@/lib/formatWhen'
import { levelTone } from '@/lib/statusTones'
import { cn } from '@/lib/utils'
import { DefectStatusBadge } from '../DefectStatusBadge'
import { ROOT_CAUSE_LABEL, severityTone } from '../statusDisplay'
import { Field, dash } from '@/routes/defects/detail/detailShared'

export function DetailsCard({ defect }: { defect: Defect }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Bug ID">{defect.display_id ? <span className="font-mono">{defect.display_id}</span> : dash}</Field>
        <Field label="Project">{defect.project_name}</Field>
        <Field label="Component / Module">{defect.module_name ?? dash}</Field>
        <Field label="Task">
          {defect.task_id ? (
            <Link to={`/projects/${defect.project_id}/tasks/${defect.task_id}`} className="underline-offset-2 hover:underline">
              {defect.task_display_id ? `${defect.task_display_id} · ${defect.task_title}` : defect.task_title}
            </Link>
          ) : (
            dash
          )}
        </Field>
        <Field label="Status">
          <DefectStatusBadge status={defect.status} label={defect.status_label} />
        </Field>
        <Field label="Resolution">{defect.resolution ?? dash}</Field>
        <Field label="Severity">
          <LevelBadge tone={severityTone(defect.severity)}>{defect.severity}</LevelBadge>
        </Field>
        <Field label="Priority">
          <LevelBadge tone={levelTone(defect.priority)}>{defect.priority}</LevelBadge>
        </Field>
        <Field label="Reporter">{defect.reported_by_name ?? 'Unknown'}</Field>
        <Field label="Assignee">{defect.assigned_to_name ?? 'Unassigned'}</Field>
        <Field label="Date Reported">{formatWhen(defect.date_reported ?? defect.created_at)}</Field>
        <Field label="Closed">{defect.closed_at ? formatWhen(defect.closed_at) : dash}</Field>
        <Field label="Environment">{defect.environment ?? defect.environment_name ?? dash}</Field>
        <Field label="Build / Version Found">{defect.build_found ?? defect.found_in_build_name ?? dash}</Field>
        <Field label="Fix Version / Target Milestone">{defect.fix_version ?? defect.fixed_in_release_name ?? dash}</Field>
        <Field label="Root Cause">{defect.root_cause ? ROOT_CAUSE_LABEL[defect.root_cause] : 'Uncategorized'}</Field>
        <Field label="Labels / Tags">
          {defect.labels.length === 0 ? (
            dash
          ) : (
            <span className="flex flex-wrap gap-1">
              {defect.labels.map((l) => (
                <Badge key={l}>{l}</Badge>
              ))}
            </span>
          )}
        </Field>
        <Field label="Attachments">{defect.attachment_count === 0 ? dash : `${defect.attachment_count} file${defect.attachment_count === 1 ? '' : 's'}`}</Field>
        <Field label="Description" wide>
          <MarkdownText source={defect.description} empty="No description provided." />
        </Field>
        <Field label="Preconditions" wide>
          <MarkdownText source={defect.preconditions} />
        </Field>
        <Field label="Expected Result" wide>
          <MarkdownText source={defect.expected_result} />
        </Field>
        <Field label="Actual Result" wide>
          <MarkdownText source={defect.actual_result} />
        </Field>
        {defect.root_cause_notes && (
          <Field label="Root Cause Notes" wide>
            <MarkdownText source={defect.root_cause_notes} />
          </Field>
        )}
      </CardContent>
    </Card>
  )
}

export function StepsCard({ defect }: { defect: Defect }) {
  const steps = defect.repro_steps ?? []
  return (
    <Card>
      <CardHeader>
        <CardTitle>Steps to Reproduce</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {defect.preconditions && (
          <div>
            <p className="text-xs text-[var(--muted-foreground)]">Preconditions</p>
            <MarkdownText source={defect.preconditions} />
          </div>
        )}
        {steps.length === 0 ? (
          <p className="text-sm text-[var(--muted-foreground)]">No steps recorded.</p>
        ) : (
          <ol className="flex flex-col gap-2 text-sm">
            {steps.map((s, i) => (
              <li
                key={`${i}-${s.action}`}
                className={cn('flex flex-col gap-1 rounded-[var(--radius-card)] border p-3', s.failed ? 'border-[var(--status-serious)]' : 'border-[var(--border)]')}
              >
                <p className="flex flex-wrap items-center gap-2 font-semibold">
                  Step {s.step_no ?? i + 1}
                  {s.failed && <Badge tone="critical">Failed here</Badge>}
                </p>
                <p className="whitespace-pre-wrap break-words">{s.action}</p>
                {s.test_data && (
                  <p className="break-words text-xs text-[var(--muted-foreground)]">
                    Test data: <span className="font-mono">{s.test_data}</span>
                  </p>
                )}
                {s.expected_result && <p className="break-words text-xs text-[var(--muted-foreground)]">Expected: {s.expected_result}</p>}
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  )
}
