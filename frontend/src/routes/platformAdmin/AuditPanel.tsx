import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { ShieldCheck } from 'lucide-react'
import { downloadFile } from '@/api/client'
import { listPlatformAuditEvents, verifyPlatformAuditChain, createPlatformAuditCheckpoint, PLATFORM_AUDIT_CHECKPOINT_EXPORT_PATH, type PlatformAuditEvent, type PlatformAuditOutcome } from '@/api/platformAdmin'
import { FilterBar } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { checkpointStatusText, createdCheckpointText } from '@/lib/auditCheckpoints'
import { PAGE_SIZE } from '@/routes/platformAdmin/adminShared'
import { formatWhen } from '@/lib/formatWhen'

export const AUDIT_EVENT_TYPES = [
  'login_password_ok',
  'login_failed',
  'login_blocked',
  'lockout',
  'mfa_success',
  'mfa_failed',
  'mfa_enrolled',
  'enrolment_code_failed',
  'recovery_code_used',
  'password_changed',
  'password_change_failed',
  'password_reset_code_issued',
  'password_reset_completed',
  'password_reset_failed',
  'mfa_reset',
  'enrolment_code_issued',
  'admin_created',
  'admin_activated',
  'admin_deactivated',
  'logout',
]

export function auditLabel(type: string): string {
  const text = type.replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function auditDetails(event: PlatformAuditEvent): string {
  if (!event.details) return ''
  return Object.entries(event.details)
    .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${String(v)}`)
    .join(', ')
}

// ADR-082: read-only. There is deliberately no edit/delete control anywhere.
export function AuditPanel() {
  const [eventType, setEventType] = useState('')
  const [outcome, setOutcome] = useState<PlatformAuditOutcome | ''>('')
  const [actor, setActor] = useState('')
  const [page, setPage] = useState(1)

  const eventsQuery = useQuery({
    queryKey: ['platform-audit-events', eventType, outcome, actor, page],
    queryFn: () =>
      listPlatformAuditEvents({
        event_type: eventType,
        outcome,
        actor_email: actor.trim(),
        page,
        page_size: PAGE_SIZE,
      }),
  })
  const verifyMutation = useMutation({ mutationFn: verifyPlatformAuditChain })
  const checkpointMutation = useMutation({
    mutationFn: createPlatformAuditCheckpoint,
    onSuccess: () => {
      if (verifyMutation.data) verifyMutation.mutate()
    },
  })
  const exportCheckpointsMutation = useMutation({
    mutationFn: () =>
      downloadFile(PLATFORM_AUDIT_CHECKPOINT_EXPORT_PATH, 'platform_audit_checkpoints.json'),
  })

  const total = eventsQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  const columns: ResponsiveColumn<PlatformAuditEvent>[] = [
    {
      key: 'when',
      header: 'When',
      tdClassName: 'whitespace-nowrap text-[var(--muted-foreground)]',
      cell: (e) => formatWhen(e.created_at, { seconds: true }),
    },
    {
      key: 'event',
      header: 'Event',
      card: 'title',
      cell: (e) => <span className="font-medium">{auditLabel(e.event_type)}</span>,
    },
    {
      key: 'outcome',
      header: 'Outcome',
      cell: (e) => (
        <Badge tone={e.outcome === 'success' ? 'positive' : 'critical'}>{e.outcome}</Badge>
      ),
    },
    { key: 'actor', header: 'Actor', cell: (e) => e.actor_email ?? '—' },
    { key: 'ip', header: 'IP', cell: (e) => e.ip ?? '—' },
    {
      key: 'details',
      header: 'Details',
      cell: (e) => <span className="text-xs">{auditDetails(e) || '—'}</span>,
    },
  ]

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-[var(--muted-foreground)]">
        Sign-in, MFA and admin-management events, newest first. The trail is append-only and
        hash-chained; it never contains passwords, codes, secrets or session tokens.
      </p>

      <div className="flex flex-wrap items-center gap-3">
        <Button
          variant="outline"
          size="sm"
          onClick={() => verifyMutation.mutate()}
          disabled={verifyMutation.isPending}
        >
          <ShieldCheck className="h-4 w-4" aria-hidden="true" />
          {verifyMutation.isPending ? 'Verifying…' : 'Verify chain'}
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => checkpointMutation.mutate()}
          disabled={checkpointMutation.isPending}
        >
          {checkpointMutation.isPending ? 'Creating…' : 'Create checkpoint'}
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => exportCheckpointsMutation.mutate()}
          disabled={exportCheckpointsMutation.isPending}
        >
          Export checkpoints
        </Button>
        <div role="status" aria-live="polite" data-testid="audit-verify-result" className="text-sm">
          {verifyMutation.isError && (
            <span className="text-[var(--status-serious)]">Could not verify the chain.</span>
          )}
          {verifyMutation.data &&
            (verifyMutation.data.valid ? (
              <span>
                Chain verified: {verifyMutation.data.checked_count} event
                {verifyMutation.data.checked_count === 1 ? '' : 's'} intact.
              </span>
            ) : verifyMutation.data.broken_at_id ? (
              <span className="text-[var(--status-serious)]">
                Chain BROKEN at event {verifyMutation.data.broken_at_id} (
                {verifyMutation.data.checked_count} checked).
              </span>
            ) : (
              <span className="text-[var(--status-serious)]">
                Chain links are consistent ({verifyMutation.data.checked_count} events), but
                verification FAILED.
              </span>
            ))}
          {verifyMutation.data && (
            <span
              data-testid="audit-checkpoint-status"
              className={`ml-1 ${verifyMutation.data.checkpoint_failure ? 'text-[var(--status-serious)]' : ''}`}
            >
              {checkpointStatusText(verifyMutation.data)}
            </span>
          )}
          {checkpointMutation.isError && (
            <span className="ml-1 text-[var(--status-serious)]">
              {checkpointMutation.error instanceof Error
                ? checkpointMutation.error.message
                : 'Could not create the checkpoint.'}
            </span>
          )}
          {checkpointMutation.data && (
            <span data-testid="audit-checkpoint-created" className="ml-1">
              {createdCheckpointText(
                checkpointMutation.data.created,
                checkpointMutation.data.checkpoint?.record_count ?? null,
              )}
            </span>
          )}
          {exportCheckpointsMutation.isError && (
            <span className="ml-1 text-[var(--status-serious)]">
              Could not export the checkpoints.
            </span>
          )}
        </div>
      </div>

      <FilterBar
        activeCount={(eventType ? 1 : 0) + (outcome ? 1 : 0)}
        onClear={() => {
          setEventType('')
          setOutcome('')
          setActor('')
          setPage(1)
        }}
        primary={
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="audit-actor-filter">Actor email</Label>
            <Input
              id="audit-actor-filter"
              className="w-56"
              type="search"
              placeholder="Search by email"
              value={actor}
              onChange={(e) => {
                setActor(e.target.value)
                setPage(1)
              }}
            />
          </div>
        }
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="audit-type-filter">Event</Label>
          <Select
            id="audit-type-filter"
            className="w-56"
            value={eventType}
            onChange={(e) => {
              setEventType(e.target.value)
              setPage(1)
            }}
          >
            <option value="">All events</option>
            {AUDIT_EVENT_TYPES.map((t) => (
              <option key={t} value={t}>
                {auditLabel(t)}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="audit-outcome-filter">Outcome</Label>
          <Select
            id="audit-outcome-filter"
            className="w-36"
            value={outcome}
            onChange={(e) => {
              setOutcome(e.target.value as PlatformAuditOutcome | '')
              setPage(1)
            }}
          >
            <option value="">All outcomes</option>
            <option value="success">Success</option>
            <option value="failure">Failure</option>
          </Select>
        </div>
      </FilterBar>

      <ResponsiveTable
        label="Platform audit events"
        rows={eventsQuery.data?.items ?? []}
        rowKey={(e) => e.id}
        columns={columns}
        stateCellClassName="px-4"
        state={
          eventsQuery.isLoading ? (
            <LoadingBlock label="Loading audit events…" />
          ) : eventsQuery.isError ? (
            <p className="py-6 text-center text-sm text-[var(--status-serious)]">
              Could not load audit events.
            </p>
          ) : eventsQuery.data && eventsQuery.data.items.length === 0 ? (
            <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">
              No audit events match these filters.
            </p>
          ) : undefined
        }
      />

      {total > 0 && (
        <div className="flex items-center justify-between text-xs text-[var(--muted-foreground)]">
          <span>
            Page {page} of {totalPages} ({total} event{total === 1 ? '' : 's'})
          </span>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => setPage(Math.min(totalPages, page + 1))}
            >
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
