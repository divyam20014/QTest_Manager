import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { downloadExport, getExportJob, requestExport } from '@/api/export'
import {
  createReportSchedule,
  deleteReportSchedule,
  listReportSchedules,
  updateReportSchedule,
  type ReportCadence,
} from '@/api/reportSchedules'
import { createServiceToken, listServiceTokens, revokeServiceToken } from '@/api/serviceTokens'
import { ApiError } from '@/api/client'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useConfirm } from '@/components/ui/useConfirm'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Label } from '@/components/ui/label'
import { useToast } from '@/lib/toast'
import { formatDay, formatWhen } from '@/lib/formatWhen'

// Post-gap-closure pass / ADR-059: machine-to-machine auth plane for
// CI/CD result ingestion (PV-5, GAP-73) -- a third, deliberately narrow
// auth plane alongside the session cookie and platform-admin Basic auth.
// A name field and visible
// scope (only "ci_results" exists today).
export function ServiceTokensCard() {
  const queryClient = useQueryClient()
  const tokensQuery = useQuery({ queryKey: ['service-tokens'], queryFn: listServiceTokens })
  const forbidden = tokensQuery.error instanceof ApiError && tokensQuery.error.code === 'forbidden'
  const [name, setName] = useState('')
  const [justCreated, setJustCreated] = useState<string | null>(null)
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const createMutation = useMutation({
    mutationFn: () => createServiceToken(name),
    onSuccess: (data) => {
      setJustCreated(data.raw_value)
      setName('')
      queryClient.invalidateQueries({ queryKey: ['service-tokens'] })
      showToast('success', 'Service token created')
    },
    onError: () => showToast('error', 'Could not create a service token'),
  })

  const revokeMutation = useMutation({
    mutationFn: revokeServiceToken,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['service-tokens'] })
      showToast('success', 'Service token revoked')
    },
    onError: () => showToast('error', 'Could not revoke that service token'),
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>CI/CD Integration Tokens</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-md flex-col gap-3 text-sm">
          {confirmDialog}
          <p className="text-xs text-[var(--muted-foreground)]">
            Lets a CI job report test results directly into this tenant's test runs, authenticated
            by a bearer token scoped to result ingestion only.
          </p>
          {justCreated && (
            <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--muted)] p-2">
              <p className="text-xs text-[var(--muted-foreground)]">
                Copy this token now — it will not be shown again:
              </p>
              <p className="break-all font-mono text-xs">{justCreated}</p>
            </div>
          )}
          <div className="flex gap-2">
            <Input
              placeholder="Token name (e.g. GitHub Actions)"
              aria-label="Token name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <Button
              type="button"
              size="sm"
              disabled={createMutation.isPending || !name.trim()}
              onClick={() => createMutation.mutate()}
            >
              {createMutation.isPending ? 'Creating…' : 'Create Token'}
            </Button>
          </div>
          <ul className="flex flex-col gap-2">
            {tokensQuery.data?.map((token) => (
              <li
                key={token.id}
                className="flex items-center justify-between rounded-[var(--radius-card)] border border-[var(--border)] px-2 py-1"
              >
                <span className="text-xs text-[var(--muted-foreground)]">
                  {token.name} — created {formatDay(token.created_at)}
                  {token.revoked_at && ' — revoked'}
                </span>
                {!token.revoked_at && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={revokeMutation.isPending}
                    onClick={() =>
                      ask({
                        title: `Revoke token “${token.name}”?`,
                        description:
                          'Any CI job using this token will immediately stop being able to report results. This cannot be undone.',
                        confirmLabel: 'Revoke token',
                        run: () => revokeMutation.mutateAsync(token.id),
                      })
                    }
                  >
                    Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      </CardContent>
    </Card>
  )
}

// Tier 4 / ADR-054: tenant-wide data export (PV-11.5), distinct from the
// existing per-user GDPR-erase action. Runs through Tier 1's background
// job queue rather than blocking the request.
export function ExportCard() {
  const [jobId, setJobId] = useState<string | null>(null)
  const { show: showToast } = useToast()

  const requestMutation = useMutation({
    mutationFn: requestExport,
    onSuccess: (data) => {
      setJobId(data.job_id)
      showToast('success', 'Export requested -- this may take a moment to generate')
    },
    onError: () => showToast('error', 'Could not request an export'),
  })

  const jobQuery = useQuery({
    queryKey: ['export-job', jobId],
    queryFn: () => getExportJob(jobId as string),
    enabled: jobId !== null,
    refetchInterval: (query) =>
      query.state.data?.status === 'queued' || query.state.data?.status === 'running' ? 1500 : false,
  })

  const forbidden = requestMutation.error instanceof ApiError && requestMutation.error.code === 'forbidden'
  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Export Organization Data</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            Generates a downloadable archive of everything this organization owns — test cases,
            defects, requirements, and more. Attachment files are listed by reference, not
            included as bytes.
          </p>
          <Button type="button" size="sm" disabled={requestMutation.isPending} onClick={() => requestMutation.mutate()}>
            {requestMutation.isPending ? 'Requesting…' : 'Request Export'}
          </Button>
          {jobQuery.data && (
            <div className="flex items-center gap-2">
              <Badge
                tone={
                  jobQuery.data.status === 'succeeded'
                    ? 'positive'
                    : jobQuery.data.status === 'failed'
                      ? 'critical'
                      : 'neutral'
                }
              >
                {jobQuery.data.status}
              </Badge>
              {jobQuery.data.status === 'succeeded' && (
                <Button type="button" size="sm" variant="outline" onClick={() => downloadExport(jobQuery.data!.id)}>
                  Download
                </Button>
              )}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

// Pass 4 (ADR-065): recurring compliance-report email delivery, built on
// the existing DB-backed worker's periodic-sweep pattern -- no new
// scheduler infra.
export function ScheduledReportsCard() {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const [cadence, setCadence] = useState<ReportCadence>('weekly')
  const [emails, setEmails] = useState('')

  const schedulesQuery = useQuery({ queryKey: ['report-schedules'], queryFn: listReportSchedules })
  const forbidden = schedulesQuery.error instanceof ApiError && schedulesQuery.error.code === 'forbidden'

  const createMutation = useMutation({
    mutationFn: () =>
      createReportSchedule({
        cadence,
        recipient_emails: emails.split(',').map((e) => e.trim()).filter(Boolean),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['report-schedules'] })
      setEmails('')
      showToast('success', 'Scheduled report created')
    },
    onError: () => showToast('error', 'Could not create the scheduled report — check the email addresses'),
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      updateReportSchedule(id, { enabled }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['report-schedules'] })
      showToast('success', 'Schedule updated')
    },
    onError: () => showToast('error', 'Could not update the schedule'),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteReportSchedule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['report-schedules'] })
      showToast('success', 'Schedule deleted')
    },
    onError: () => showToast('error', 'Could not delete the schedule'),
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Scheduled Reports</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-4 text-sm">
          {confirmDialog}
          <p className="text-xs text-[var(--muted-foreground)]">
            Automatically emails the compliance report (as a PDF) to the recipients below, on the
            cadence you choose.
          </p>

          <div className="flex flex-col gap-2">
            {schedulesQuery.data?.map((s) => (
              <div
                key={s.id}
                className="flex items-center justify-between rounded-[var(--radius-control)] border border-[var(--border)] p-2"
              >
                <div className="flex flex-col">
                  <span className="font-medium capitalize">{s.cadence}</span>
                  <span className="text-xs text-[var(--muted-foreground)]">
                    {s.recipient_emails.join(', ')}
                  </span>
                  {s.last_run_at && (
                    <span className="text-xs text-[var(--muted-foreground)]">
                      Last sent {formatWhen(s.last_run_at)}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={s.enabled ? 'positive' : 'neutral'}>
                    {s.enabled ? 'Enabled' : 'Paused'}
                  </Badge>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => toggleMutation.mutate({ id: s.id, enabled: !s.enabled })}
                  >
                    {s.enabled ? 'Pause' : 'Resume'}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={deleteMutation.isPending}
                    onClick={() =>
                      ask({
                        title: `Delete the ${s.cadence} scheduled report?`,
                        description: `Reports will stop being emailed to ${s.recipient_emails.join(', ')}. This cannot be undone; use Pause if you may want it back.`,
                        confirmLabel: 'Delete schedule',
                        run: () => deleteMutation.mutateAsync(s.id),
                      })
                    }
                  >
                    Delete
                  </Button>
                </div>
              </div>
            ))}
            {schedulesQuery.data?.length === 0 && (
              <p className="text-xs text-[var(--muted-foreground)]">No scheduled reports yet.</p>
            )}
          </div>

          <div className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
            <Label htmlFor="schedule-cadence">Cadence</Label>
            <Select
              id="schedule-cadence"
              value={cadence}
              onChange={(e) => setCadence(e.target.value as ReportCadence)}
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </Select>
            <Label htmlFor="schedule-emails">Recipients (comma-separated)</Label>
            <Input
              id="schedule-emails"
              value={emails}
              onChange={(e) => setEmails(e.target.value)}
              placeholder="qa-lead@example.com, manager@example.com"
            />
            <Button
              type="button"
              size="sm"
              disabled={createMutation.isPending || emails.trim() === ''}
              onClick={() => createMutation.mutate()}
            >
              {createMutation.isPending ? 'Creating…' : 'Add Schedule'}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
