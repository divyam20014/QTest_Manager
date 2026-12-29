import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { getExecution } from '@/api/ai'
import {
  type Cadence,
  type ReportSchedule,
  type StatusReport,
  createReportSchedule,
  deleteReportSchedule,
  listReportSchedules,
  startStatusReport,
  updateReportSchedule,
} from '@/api/aiCopilot'
import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { listProjects } from '@/api/projects'
import { listReleases } from '@/api/testAssets'
import { listUsers } from '@/api/users'
import { AIFeedback } from '@/components/ai/AIFeedback'
import { AIProgressNote, AIWarnings } from '@/components/ai/AIProgressNote'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useConfirm } from '@/components/ui/useConfirm'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { MultiCombobox } from '@/components/ui/multi-combobox'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'

// ADR-233: Copilot status reports. Every figure comes from the organization's reports; the
// AI writes only the summary, risks and actions, and text that mentions a number the figures
// do not hold is dropped.

const CADENCE_LABEL: Record<Cadence, string> = { daily: 'Daily', weekly: 'Weekly' }

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function useProjects() {
  return useQuery({
    queryKey: ['projects', 'ai-reports'],
    queryFn: () => listProjects({ page_size: 100, sort: 'name' }), // 100 is the server's page limit
    staleTime: 60_000,
  })
}

function ProjectAndRelease({
  idPrefix,
  projectId,
  releaseId,
  onProject,
  onRelease,
}: {
  idPrefix: string
  projectId: string
  releaseId: string
  onProject: (id: string) => void
  onRelease: (id: string) => void
}) {
  const projects = useProjects()
  const releases = useQuery({
    queryKey: ['releases', projectId],
    queryFn: () => listReleases(projectId),
    enabled: !!projectId,
  })
  return (
    <>
      <FormField id={`${idPrefix}-project`} label="Project" required className="w-64">
        {(f) => (
          <Select {...f} value={projectId} onChange={(e) => onProject(e.target.value)}>
            <option value="">Choose a project</option>
            {(projects.data?.items ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField id={`${idPrefix}-release`} label="Release" helper="Optional" className="w-56">
        {(f) => (
          <Select {...f} value={releaseId} disabled={!projectId} onChange={(e) => onRelease(e.target.value)}>
            <option value="">Whole project</option>
            {(releases.data ?? []).map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
    </>
  )
}

export function StatusReportView({
  report,
  executionId,
}: {
  report: StatusReport & { warnings?: string[] }
  /** The run, so the reader can rate the report (ADR-234). */
  executionId?: string
}) {
  const title = report.scope.release_name
    ? `${report.scope.project_name} Â· ${report.scope.release_name}`
    : report.scope.project_name
  return (
    <article aria-labelledby="ai-status-report-title" className="flex flex-col gap-3 rounded-[var(--radius-card)] border border-[var(--border)] p-4">
      <div>
        <h3 id="ai-status-report-title" className="text-sm font-semibold">
          Status report: {title}
        </h3>
        <p className="text-xs text-[var(--muted-foreground)]">Written {when(report.generated_at)}</p>
      </div>
      <AIWarnings warnings={report.warnings} />
      <table className="w-full max-w-xl text-sm" data-testid="ai-status-figures">
        <caption className="sr-only">Figures from your reports</caption>
        <thead className="text-left text-xs text-[var(--muted-foreground)]">
          <tr>
            <th scope="col" className="py-1 font-medium">Figure</th>
            <th scope="col" className="py-1 text-right font-medium">Value</th>
            <th scope="col" className="py-1 pl-4 font-medium">From</th>
          </tr>
        </thead>
        <tbody>
          {report.figures.map((f) => (
            <tr key={f.key} className="border-t border-[var(--border)]">
              <th scope="row" className="py-1 text-left font-normal">{f.label}</th>
              <td className="py-1 text-right tabular-nums">{f.value}</td>
              <td className="py-1 pl-4 text-xs text-[var(--muted-foreground)]">{f.source}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {report.report && (
        <section aria-labelledby="ai-status-prose" className="flex flex-col gap-2 text-sm">
          <h4 id="ai-status-prose" className="text-xs font-semibold">
            AI summary (the figures above are from your reports, not written by the AI)
          </h4>
          <p>{report.report.summary}</p>
          {report.report.risks.length > 0 && (
            <div>
              <p className="text-xs font-medium">Risks</p>
              <ul className="list-disc pl-5">
                {report.report.risks.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          )}
          {report.report.actions.length > 0 && (
            <div>
              <p className="text-xs font-medium">Next actions</p>
              <ul className="list-disc pl-5">
                {report.report.actions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
      {executionId && <AIFeedback executionId={executionId} />}
    </article>
  )
}

function OpenedReport({ executionId }: { executionId: string }) {
  const query = useQuery({ queryKey: ['ai-execution', executionId], queryFn: () => getExecution(executionId) })
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />
  if (!query.data) return <p className="text-sm text-[var(--muted-foreground)]">Loading the reportâ€¦</p>
  if (!query.data.result) return <p className="text-sm">This report has not finished yet.</p>
  return (
    <StatusReportView
      report={query.data.result as unknown as StatusReport & { warnings?: string[] }}
      executionId={executionId}
    />
  )
}

export function ReportsTab() {
  const { user } = useAuth()
  const [params] = useSearchParams()
  const opened = params.get('report')
  const [projectId, setProjectId] = useState('')
  const [releaseId, setReleaseId] = useState('')
  const [progress, setProgress] = useState<string | null>(null)
  const [runId, setRunId] = useState<string | undefined>(undefined)
  const run = useMutation({
    mutationFn: () =>
      startStatusReport(
        { project_id: projectId, release_id: releaseId || null },
        {
          onProgress: (e) => {
            setProgress(e.progress)
            setRunId(e.id)
          },
        },
      ),
  })

  return (
    <div className="flex flex-col gap-6">
      <p className="max-w-3xl text-sm text-[var(--muted-foreground)]">
        Status reports from the QA Manager Copilot. The figures come from your reports; the AI writes a short summary,
        the risks and the next actions around them.
      </p>
      {opened && <OpenedReport executionId={opened} />}
      <section aria-labelledby="ai-report-run" className="flex flex-col gap-3">
        <h3 id="ai-report-run" className="text-sm font-semibold">
          Write a status report
        </h3>
        <div className="flex flex-wrap items-end gap-3">
          <ProjectAndRelease
            idPrefix="ai-report"
            projectId={projectId}
            releaseId={releaseId}
            onProject={(id) => {
              setProjectId(id)
              setReleaseId('')
            }}
            onRelease={setReleaseId}
          />
          <Button disabled={!projectId || run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? 'Writingâ€¦' : 'Write report'}
          </Button>
        </div>
        <AIProgressNote pending={run.isPending} progress={progress} />
        <FormError>{run.isError ? errorText(run.error, 'The report did not finish.') : null}</FormError>
        {run.data && <StatusReportView report={run.data} executionId={runId} />}
      </section>
      {hasPermission(user, 'report.schedule_manage') && <SchedulesSection />}
    </div>
  )
}

// --- schedules ----------------------------------------------------------------------------

function SchedulesSection() {
  const query = useQuery({ queryKey: ['ai-report-schedules'], queryFn: listReportSchedules })
  const [adding, setAdding] = useState(false)
  const items = query.data ?? []
  return (
    <section aria-labelledby="ai-report-schedules" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 id="ai-report-schedules" className="text-sm font-semibold">
            Scheduled reports
          </h3>
          <p className="text-xs text-[var(--muted-foreground)]">
            Run as the person who set them up, with their access. Recipients who can see the project get a
            notification, and an email when email delivery is on.
          </p>
        </div>
        {!adding && (
          <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
            New schedule
          </Button>
        )}
      </div>
      {adding && <ScheduleForm onDone={() => setAdding(false)} />}
      {query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : query.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loadingâ€¦</p>
      ) : items.length === 0 ? (
        <EmptyState title="No scheduled reports" description="Schedule a daily or weekly report for a project." variant="empty" />
      ) : (
        <ul className="flex flex-col gap-2" data-testid="ai-report-schedule-list">
          {items.map((s) => (
            <ScheduleItem key={s.id} schedule={s} />
          ))}
        </ul>
      )}
    </section>
  )
}

function ScheduleItem({ schedule }: { schedule: ReportSchedule }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['ai-report-schedules'] })
  const toggle = useMutation({
    mutationFn: () => updateReportSchedule(schedule.id, { enabled: !schedule.enabled }),
    onSuccess: refresh,
    onError: (err) => showToast('error', errorText(err, 'Could not change the schedule')),
  })
  const remove = useMutation({
    mutationFn: () => deleteReportSchedule(schedule.id),
    onSuccess: () => {
      refresh()
      showToast('success', 'Schedule deleted')
    },
    onError: (err) => showToast('error', errorText(err, 'Could not delete the schedule')),
  })
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[var(--radius-card)] border border-[var(--border)] p-3 text-sm">
      <span className="font-medium">{schedule.name}</span>
      <Badge tone={schedule.enabled ? 'positive' : 'neutral'}>{schedule.enabled ? CADENCE_LABEL[schedule.cadence] : 'Paused'}</Badge>
      <span className="text-xs text-[var(--muted-foreground)]">
        {schedule.project_name}
        {schedule.release_name ? ` Â· ${schedule.release_name}` : ''} Â· to {schedule.recipients.map((r) => r.name).join(', ')}
        {schedule.last_run_at ? ` Â· last run ${when(schedule.last_run_at)}` : ' Â· not run yet'}
      </span>
      <div className="ml-auto flex gap-2">
        <Button size="sm" variant="outline" disabled={toggle.isPending} onClick={() => toggle.mutate()}>
          {schedule.enabled ? 'Pause' : 'Resume'}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={remove.isPending}
          onClick={() =>
            ask({
              title: 'Delete this schedule?',
              description: `"${schedule.name}" will stop running. Reports it already wrote are kept.`,
              confirmLabel: 'Delete',
              run: () => remove.mutateAsync(),
            })
          }
        >
          Delete
        </Button>
      </div>
      {confirmDialog}
    </li>
  )
}

function ScheduleForm({ onDone }: { onDone: () => void }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const users = useQuery({ queryKey: ['users'], queryFn: listUsers, staleTime: 60_000 })
  const [name, setName] = useState('')
  const [projectId, setProjectId] = useState('')
  const [releaseId, setReleaseId] = useState('')
  const [cadence, setCadence] = useState<Cadence>('weekly')
  const [recipients, setRecipients] = useState<string[]>([])
  const options = (users.data ?? []).filter((u) => u.is_active).map((u) => ({ id: u.id, label: u.name }))
  const create = useMutation({
    mutationFn: () =>
      createReportSchedule({
        name: name.trim(),
        project_id: projectId,
        release_id: releaseId || null,
        cadence,
        recipient_ids: recipients,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['ai-report-schedules'] })
      showToast('success', 'Report scheduled')
      onDone()
    },
  })
  const ready = name.trim() && projectId && recipients.length > 0
  return (
    <form
      className="flex flex-col gap-3 rounded-[var(--radius-card)] border border-[var(--border)] p-3"
      onSubmit={(e) => {
        e.preventDefault()
        if (ready) create.mutate()
      }}
    >
      <div className="flex flex-wrap items-end gap-3">
        <FormField id="ai-schedule-name" label="Name" required className="w-64">
          {(f) => <Input {...f} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
        </FormField>
        <ProjectAndRelease
          idPrefix="ai-schedule"
          projectId={projectId}
          releaseId={releaseId}
          onProject={(id) => {
            setProjectId(id)
            setReleaseId('')
          }}
          onRelease={setReleaseId}
        />
        <FormField id="ai-schedule-cadence" label="How often" required className="w-40">
          {(f) => (
            <Select {...f} value={cadence} onChange={(e) => setCadence(e.target.value as Cadence)}>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
            </Select>
          )}
        </FormField>
      </div>
      <MultiCombobox
        label="Recipients"
        options={options}
        selected={options.filter((o) => recipients.includes(o.id))}
        onAdd={(id) => setRecipients((r) => (r.includes(id) ? r : [...r, id]))}
        onRemove={(id) => setRecipients((r) => r.filter((x) => x !== id))}
        removeLabel={(item) => `Remove ${item.label}`}
        busy={users.isLoading}
        hint="Only recipients who can see the project are told."
      />
      <FormError>{create.isError ? errorText(create.error, 'Could not schedule the report') : null}</FormError>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={!ready || create.isPending}>
          Schedule
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
