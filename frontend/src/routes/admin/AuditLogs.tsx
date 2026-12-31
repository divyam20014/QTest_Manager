import { X } from 'lucide-react'
import { useState } from 'react'
import { useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query'

import {
  AUDIT_CHECKPOINT_EXPORT_PATH,
  AUDIT_PAGE_SIZE,
  auditExportUrl,
  createAuditCheckpoint,
  listAuditLogs,
  verifyAuditChain,
  type AuditLogEntry,
} from '@/api/audit'
import { downloadFile } from '@/api/client'
import { listUsers } from '@/api/users'
import { ColumnVisibilityMenu } from '@/components/table/ColumnVisibilityMenu'
import { FilterBar, FilterField } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { useColumnPrefs, type TableColumnDef } from '@/components/table/tablePrefs'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Tooltip } from '@/components/ui/tooltip'
import { DateRangePicker } from '@/components/ui/date-range-picker'
import { ErrorState } from '@/components/ui/empty-state'
import { Skeleton } from '@/components/ui/skeleton'
import { Input } from '@/components/ui/input'
import { PageHeader } from '@/components/ui/PageHeader'
import { Select } from '@/components/ui/select'
import { checkpointStatusText, createdCheckpointText } from '@/lib/auditCheckpoints'
import { humanizeActionCode, humanizeKey } from '@/lib/labels'
import { useIsMobile } from '@/lib/useMediaQuery'
import { useUrlFilters } from '@/lib/useUrlFilters'
import { useCanListUsers } from '@/lib/useCanListUsers'
import { formatWhen } from '@/lib/formatWhen'

const AUDIT_COLUMNS: ResponsiveColumn<AuditLogEntry>[] = [
  {
    key: 'when',
    header: 'When',
    tdClassName: 'text-xs text-[var(--muted-foreground)]',
    cell: (e) => formatWhen(e.created_at, { seconds: true }),
  },
  { key: 'user', header: 'User', cell: (e) => e.user_name ?? 'System' },
  {
    key: 'action',
    header: 'Action',
    card: 'title',
    cell: (e) => (
      <Tooltip content={e.action} side="bottom">
        <Badge>{humanizeActionCode(e.action)}</Badge>
      </Tooltip>
    ),
    cardCell: (e) => <Badge className="max-w-full break-all">{humanizeActionCode(e.action)}</Badge>,
  },
  {
    key: 'entity',
    header: 'Entity',
    tdClassName: 'text-xs text-[var(--muted-foreground)]',
    cell: (e) => `${humanizeKey(e.entity_type)} · ${e.entity_id.slice(0, 8)}`,
  },
  {
    key: 'hash',
    header: 'Record hash',
    card: 'none',
    tdClassName: 'font-mono text-xs text-[var(--muted-foreground)]',
    cell: (e) => `${e.record_hash.slice(0, 12)}…`,
  },
]
const AUDIT_COLUMN_DEFS: TableColumnDef[] = AUDIT_COLUMNS.map((c) => ({
  key: c.key,
  label: c.header,
  alwaysVisible: c.key === 'action',
}))

// GAP-91 item 2: URL-persisted filters + chips, same pattern as
// Test Cases/Defects. `GET /audit-logs` is limit/offset paginated
// (default 50, max 200), so the list loads 50 at a time with a "Load more"
// button instead of silently stopping at the first page. No bulk actions apply (a read-only
// log). Sort is fixed (newest first) server-side.
export function AuditLogs() {
  const filterDefaults = { action: '', entityType: '', entityId: '', userId: '', dateFrom: '', dateTo: '' }
  const urlFilters = useUrlFilters(filterDefaults)
  const action = urlFilters.values.action
  const entityType = urlFilters.values.entityType
  const entityId = urlFilters.values.entityId
  const userId = urlFilters.values.userId
  const dateFrom = urlFilters.values.dateFrom
  const dateTo = urlFilters.values.dateTo
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [verifyRequested, setVerifyRequested] = useState(false)
  const isMobile = useIsMobile()
  const columnPrefs = useColumnPrefs('audit-logs', AUDIT_COLUMN_DEFS)

  const canListUsers = useCanListUsers()
  const usersQuery = useQuery({ queryKey: ['users'], queryFn: listUsers, enabled: canListUsers })

  const filters = {
    action: action || undefined,
    entity_type: entityType || undefined,
    entity_id: entityId || undefined,
    user_id: userId || undefined,
    date_from: dateFrom ? new Date(dateFrom).toISOString() : undefined,
    date_to: dateTo ? new Date(dateTo).toISOString() : undefined,
  }

  const FILTER_CHIP_LABEL: Record<string, string> = {
    action: 'Action',
    entityType: 'Entity type',
    entityId: 'Entity ID',
    userId: 'User',
    dateFrom: 'From',
    dateTo: 'To',
  }
  const chipDisplayValue: Record<string, string> = {
    userId: usersQuery.data?.find((u) => u.id === userId)?.name ?? userId,
  }
  const visibleFilterChips = urlFilters.active.filter((key) => key in FILTER_CHIP_LABEL)

  const logsQuery = useInfiniteQuery({
    queryKey: ['audit-logs', filters],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      listAuditLogs(filters, { limit: AUDIT_PAGE_SIZE, offset: pageParam }),
    getNextPageParam: (lastPage, allPages) =>
      lastPage.length < AUDIT_PAGE_SIZE ? undefined : allPages.length * AUDIT_PAGE_SIZE,
  })
  const entries = logsQuery.data?.pages.flat()

  const verifyQuery = useQuery({
    queryKey: ['audit-logs', 'verify-chain'],
    queryFn: verifyAuditChain,
    enabled: verifyRequested,
  })

  // ADR-085: signed checkpoints. The page is already gated on audit.view, which
  // is also what the API requires for these three calls.
  const checkpointMutation = useMutation({
    mutationFn: createAuditCheckpoint,
    onSuccess: () => {
      if (verifyRequested) void verifyQuery.refetch()
    },
  })
  const exportCheckpointsMutation = useMutation({
    mutationFn: () => downloadFile(AUDIT_CHECKPOINT_EXPORT_PATH, 'audit_checkpoints.json'),
  })

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Audit Logs"
        actions={
          <>
            <a
              href={auditExportUrl(filters)}
              download
              className={buttonVariants({ variant: 'outline', size: 'sm' })}
            >
              Export CSV
            </a>
            <Button
              variant="outline"
              size="sm"
              onClick={() => (verifyRequested ? verifyQuery.refetch() : setVerifyRequested(true))}
              disabled={verifyQuery.isFetching}
            >
              {verifyQuery.isFetching ? 'Verifying…' : 'Verify Chain Integrity'}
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
          </>
        }
      />

      <div role="status" aria-live="polite" data-testid="audit-checkpoint-result" className="text-xs empty:hidden">
        {checkpointMutation.isError && (
          <span className="text-[var(--status-serious)]">
            {checkpointMutation.error instanceof Error
              ? checkpointMutation.error.message
              : 'Could not create the checkpoint.'}
          </span>
        )}
        {checkpointMutation.data && (
          <span>
            {createdCheckpointText(
              checkpointMutation.data.created,
              checkpointMutation.data.checkpoint?.record_count ?? null,
            )}
          </span>
        )}
        {exportCheckpointsMutation.isError && (
          <span className="text-[var(--status-serious)]">Could not export the checkpoints.</span>
        )}
      </div>

      {verifyRequested && verifyQuery.data && (
        <div
          role={verifyQuery.data.valid ? 'status' : 'alert'}
          data-testid="audit-verify-result"
          className={`rounded-[var(--radius-control)] border p-3 text-xs ${
            verifyQuery.data.valid
              ? 'border-[var(--status-good)] bg-[var(--status-good-bg)] text-[var(--status-good)]'
              : 'border-[var(--status-serious)] bg-[var(--status-serious-bg)] text-[var(--status-serious)]'
          }`}
        >
          {verifyQuery.data.valid
            ? `Chain verified: ${verifyQuery.data.checked_count} records, hashes consistent, no gaps.`
            : verifyQuery.data.broken_at_id
              ? `Chain integrity FAILED at record ${verifyQuery.data.broken_at_id} — ${verifyQuery.data.checked_count} records checked.`
              : `Chain links are consistent (${verifyQuery.data.checked_count} records), but verification FAILED.`}
          <p data-testid="audit-checkpoint-status" className="mt-1">
            {checkpointStatusText(verifyQuery.data)}
          </p>
        </div>
      )}

      <FilterBar
        activeCount={urlFilters.active.length}
        onClear={urlFilters.clearAll}
        desktopClear={false}
        toolbar={
          <ColumnVisibilityMenu
            columns={AUDIT_COLUMN_DEFS}
            isVisible={columnPrefs.isVisible}
            toggleVisible={columnPrefs.toggleVisible}
            showAll={columnPrefs.showAll}
            reset={columnPrefs.resetColumns}
            density={columnPrefs.density}
            setDensity={columnPrefs.setDensity}
          />
        }
      >
        <FilterField label="Action">
          <Input
            aria-label="Filter by action"
            placeholder="Filter by action (e.g. user.created)"
            autoComplete="off"
            value={action}
            onChange={(e) => urlFilters.setFilter('action', e.target.value)}
            className="w-56"
          />
        </FilterField>
        <FilterField label="Entity type">
          <Input
            aria-label="Filter by entity type"
            placeholder="Filter by entity type (e.g. project)"
            autoComplete="off"
            value={entityType}
            onChange={(e) => urlFilters.setFilter('entityType', e.target.value)}
            className="w-56"
          />
        </FilterField>
        <FilterField label="Entity ID">
          <Input
            aria-label="Filter by entity ID"
            placeholder="Filter by entity ID"
            autoComplete="off"
            value={entityId}
            onChange={(e) => urlFilters.setFilter('entityId', e.target.value)}
            className="w-56"
          />
        </FilterField>
        <FilterField label="User">
          <Select
            aria-label="Filter by user"
            value={userId}
            onChange={(e) => urlFilters.setFilter('userId', e.target.value)}
            className="w-48"
          >
            <option value="">All users</option>
            {usersQuery.data?.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </Select>
        </FilterField>
        <DateRangePicker
          idPrefix="audit-date"
          fromValue={dateFrom}
          toValue={dateTo}
          onChange={(from, to) => urlFilters.setFilters({ dateFrom: from, dateTo: to })}
        />
        {!isMobile && urlFilters.active.length > 0 && (
          <Button variant="outline" size="sm" onClick={urlFilters.clearAll}>
            Clear filters
          </Button>
        )}
      </FilterBar>

      {visibleFilterChips.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {visibleFilterChips.map((key) => (
            <span
              key={key}
              className="inline-flex items-center gap-1 rounded-full bg-[var(--muted)] px-2.5 py-1 text-xs"
            >
              {FILTER_CHIP_LABEL[key]}: {chipDisplayValue[key] ?? urlFilters.values[key]}
              <button
                type="button"
                onClick={() => urlFilters.setFilter(key, '')}
                aria-label={`Remove ${FILTER_CHIP_LABEL[key]} filter`}
                className="inline-flex min-h-6 min-w-6 items-center justify-center text-[var(--muted-foreground)] hover:text-[var(--foreground)] max-md:size-11"
              >
                <X aria-hidden="true" className="size-4" />
              </button>
            </span>
          ))}
        </div>
      )}

      {logsQuery.isLoading ? (
        <div role="status" className="flex flex-col gap-2">
          <span className="sr-only">Loading audit log</span>
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-12 w-full" />
          ))}
        </div>
      ) : logsQuery.isError ? (
        <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-card)]">
          <ErrorState message="The audit log could not be loaded." error={logsQuery.error} onRetry={() => logsQuery.refetch()} />
        </div>
      ) : (
        <ResponsiveTable
          label={isMobile ? 'Audit log entries' : 'Audit log events'}
          rows={entries ?? []}
          rowKey={(entry) => entry.id}
          columns={AUDIT_COLUMNS}
          prefs={columnPrefs}
          state={
            entries?.length === 0 ? (
              <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">No audit entries found.</p>
            ) : undefined
          }
          cardActions="corner"
          rowActions={(entry) => {
            const expanded = expandedId === entry.id
            // aria-expanded belongs on the control: it is not valid on a plain <tr> (axe).
            return (
              <button
                type="button"
                onClick={() => setExpandedId(expanded ? null : entry.id)}
                aria-expanded={expanded}
                className="text-xs text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:underline max-md:min-h-11 max-md:min-w-11 max-md:text-sm"
              >
                {expanded ? (isMobile ? 'Hide details' : 'Hide') : 'Details'}
              </button>
            )
          }}
          rowDetail={(entry) => (expandedId === entry.id ? <AuditDetails entry={entry} /> : null)}
        />
      )}

      {logsQuery.hasNextPage && (
        <div className="flex justify-center">
          <Button
            variant="outline"
            onClick={() => logsQuery.fetchNextPage()}
            disabled={logsQuery.isFetchingNextPage}
          >
            {logsQuery.isFetchingNextPage ? 'Loading…' : 'Load more'}
          </Button>
        </div>
      )}
    </div>
  )
}

function AuditDetails({ entry }: { entry: AuditLogEntry }) {
  return (
      <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-xs sm:grid-cols-2">
        <div>
          <dt className="text-[var(--muted-foreground)]">Audit ID</dt>
          <dd className="font-mono">{entry.id}</dd>
        </div>
        <div>
          <dt className="text-[var(--muted-foreground)]">Tenant ID</dt>
          <dd className="font-mono">{entry.tenant_id}</dd>
        </div>
        <div>
          <dt className="text-[var(--muted-foreground)]">Entity ID</dt>
          <dd className="font-mono">{entry.entity_id}</dd>
        </div>
        <div>
          <dt className="text-[var(--muted-foreground)]">User ID</dt>
          <dd className="font-mono">{entry.user_id ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-[var(--muted-foreground)]">Previous Hash</dt>
          <dd className="break-all font-mono">{entry.prev_hash}</dd>
        </div>
        <div>
          <dt className="text-[var(--muted-foreground)]">Record hash</dt>
          <dd className="break-all font-mono">{entry.record_hash}</dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="text-[var(--muted-foreground)]">Metadata</dt>
          <dd>
            {entry.metadata ? (
              <pre className="mt-1 overflow-x-auto rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--background)] p-2 font-mono">
                {JSON.stringify(entry.metadata, null, 2)}
              </pre>
            ) : (
              <span className="text-[var(--muted-foreground)]">—</span>
            )}
          </dd>
        </div>
      </dl>
  )
}
