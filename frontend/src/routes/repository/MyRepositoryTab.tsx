import { LoadingBlock } from '@/components/ui/skeleton'
import { useMemo, useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Plus } from 'lucide-react'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import {
  bulkRepoCases,
  undeleteCase,
  bulkReviewRepoCases,
  type BulkResult,
  type ReviewScope,
  getHierarchy,
  listRepoCases,
  type RepoCaseSummary,
  type RepoListParams,
  type RepoPriority,
  type RepoStatus,
} from '@/api/repository'
import { useUrlState } from '@/lib/useUrlState'
import { runLimited, summarizeOutcomes } from '@/lib/bulkActions'
import type { FilterChip } from '@/components/list/FilterChips'
import { ListFilterField, ListToolbar } from '@/components/list/ListToolbar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { DropdownMenu } from '@/components/ui/dropdown-menu'
import { EmptyState } from '@/components/ui/empty-state'
import { Pagination } from '@/components/ui/pagination'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { useDebouncedValue } from '@/lib/useDebouncedValue'
import { useToast } from '@/lib/toast'

import { HierarchyPanel } from './HierarchyPanel'
import { PositionPicker } from './PositionPicker'
import { RepoCaseDialog } from './RepoCaseDialog'
import { ResizableSidebar, useStructureLayout } from './ResizableSidebar'
import { useRepositoryExport } from './useRepositoryExport'
import { NO_POSITION, encodeScope, parseScope, type Position, type Scope } from './scope'

const PAGE_SIZE = 25
const PRIORITIES: RepoPriority[] = ['Low', 'Medium', 'High', 'Critical']
const STATUSES: { value: RepoStatus; label: string }[] = [
  { value: 'draft', label: 'Draft' },
  { value: 'ready_for_review', label: 'Ready for review' },
  { value: 'approved', label: 'Approved' },
  { value: 'deprecated', label: 'Deprecated' },
]

function scopeParams(scope: Scope): RepoListParams {
  switch (scope.kind) {
    case 'domain':
      return { domain_id: scope.id }
    case 'product':
      return { product_id: scope.id }
    case 'module':
      return { module_id: scope.id }
    case 'unclassified':
      return { unclassified: true }
    default:
      return {}
  }
}

export function MyRepositoryTab() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const canCreate = hasPermission(user, 'repository.create')
  const canEdit = hasPermission(user, 'repository.edit')
  const canExport = hasPermission(user, 'repository.export')
  const canApprove = hasPermission(user, 'repository.approve')

  // ADR-186: the scope, filters and page live in the address, so Back, reload and shared links
  // return to the same list.
  const [url, patch] = useUrlState({ scope: 'all', q: '', status: '', priority: '', source: '', archived: '', page: '1' })
  const scope = parseScope(url.scope)
  const setScope = (next: Scope) => patch({ scope: encodeScope(next) })
  const search = url.q
  const setSearch = (value: string) => patch({ q: value })
  const status = url.status as RepoStatus | ''
  const setStatus = (value: RepoStatus | '') => patch({ status: value })
  const priority = url.priority as RepoPriority | ''
  const setPriority = (value: RepoPriority | '') => patch({ priority: value })
  const source = url.source as 'global' | 'own' | ''
  const setSource = (value: 'global' | 'own' | '') => patch({ source: value })
  const archived = url.archived === '1'
  const setArchived = (value: boolean) => patch({ archived: value ? '1' : '' })
  const page = Number(url.page) > 0 ? Number(url.page) : 1
  const setPage = (value: number) => patch({ page: String(value) })
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [dialog, setDialog] = useState<{ id: string | null } | null>(null)
  const [moving, setMoving] = useState(false)
  const [movePosition, setMovePosition] = useState<Position>(NO_POSITION)
  const [bulkPriority, setBulkPriority] = useState<RepoPriority | ''>('')
  const [deleting, setDeleting] = useState(false)
  // null: closed; 'waiting': only cases already in review; 'drafts': submit the drafts first too.
  const [approvingAll, setApprovingAll] = useState<'waiting' | 'drafts' | null>(null)

  const structure = useStructureLayout()
  const exporter = useRepositoryExport()
  const debouncedSearch = useDebouncedValue(search)
  const hierarchyQuery = useQuery({ queryKey: ['repo-hierarchy'], queryFn: getHierarchy })
  const params: RepoListParams = {
    ...scopeParams(scope),
    search: debouncedSearch,
    status,
    priority,
    source,
    archived,
    sort: 'id',
    page,
    page_size: PAGE_SIZE,
  }
  const listQuery = useQuery({
    queryKey: ['repo-cases', params],
    queryFn: () => listRepoCases(params),
    placeholderData: keepPreviousData,
  })
  const rows = listQuery.data?.items ?? []
  const total = listQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const hierarchy = hierarchyQuery.data
  const totalAll = useMemo(
    () => (hierarchy ? hierarchy.domains.reduce((n, d) => n + d.case_count, 0) + hierarchy.unclassified_count : 0),
    [hierarchy],
  )

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['repo-cases'] })
    queryClient.invalidateQueries({ queryKey: ['repo-hierarchy'] })
    setSelected(new Set())
  }

  const bulk = useMutation({
    mutationFn: (req: Parameters<typeof bulkRepoCases>[0]) => bulkRepoCases(req),
    onSuccess: (result, req) => {
      refresh()
      setMoving(false)
      setDeleting(false)
      setBulkPriority('')
      const verb = req.action === 'delete' ? 'Deleted' : 'Updated'
      // ADR-186: a delete can be taken back from the toast (and later from the Trash tab).
      const deletedIds = result.items.filter((i) => i.ok).map((i) => i.test_case_id)
      const undo =
        req.action === 'delete' && deletedIds.length > 0
          ? {
              action: {
                label: 'Undo',
                onClick: () => {
                  void runLimited(deletedIds, (id) => undeleteCase(id)).then((outcomes) => {
                    const { message, failed } = summarizeOutcomes(outcomes, 'restored')
                    showToast(failed > 0 ? 'error' : 'success', message)
                    queryClient.invalidateQueries({ queryKey: ['repo-cases'] })
                    queryClient.invalidateQueries({ queryKey: ['repo-hierarchy'] })
                    queryClient.invalidateQueries({ queryKey: ['repo-trash'] })
                  })
                },
              },
            }
          : undefined
      showToast(
        result.failed ? 'error' : 'success',
        result.failed
          ? `${verb} ${result.succeeded}; ${result.failed} could not be changed`
          : `${verb} ${result.succeeded} test case${result.succeeded === 1 ? '' : 's'}`,
        undo,
      )
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'That failed'),
  })

  const reviewScope: ReviewScope | null =
    scope.kind === 'all'
      ? { level: 'all' }
      : scope.kind === 'unclassified'
        ? null
        : { level: scope.kind, id: scope.id }
  const scopeName = (() => {
    if (scope.kind === 'all') return 'the whole repository'
    if (scope.kind === 'unclassified') return ''
    const list = scope.kind === 'domain' ? hierarchy?.domains : scope.kind === 'product' ? hierarchy?.products : hierarchy?.modules
    return list?.find((n) => n.id === scope.id)?.name ?? `this ${scope.kind}`
  })()

  const review = useMutation({
    mutationFn: async (req: { action: 'submit' | 'approve'; scope?: ReviewScope; includeDrafts?: boolean }) => {
      if (!req.scope) return bulkReviewRepoCases({ action: req.action, test_case_ids: ids })
      // A large scope is handled in batches: ask again until nothing is left. Test cases a batch
      // could not move still match, so they are passed over with `skip`.
      const total: BulkResult = { succeeded: 0, failed: 0, items: [] }
      for (;;) {
        const batch = await bulkReviewRepoCases({
          action: req.action,
          scope: req.scope,
          include_drafts: req.includeDrafts,
          skip: total.failed,
        })
        total.succeeded += batch.succeeded
        total.failed += batch.failed
        total.items.push(...batch.items.filter((i) => !i.ok))
        if (!batch.remaining || batch.succeeded + batch.failed === 0) return total
      }
    },
    onSuccess: (result, { action }) => {
      refresh()
      setApprovingAll(null)
      const verb = action === 'approve' ? 'Approved' : 'Submitted'
      const firstError = result.items.find((i) => !i.ok)?.error
      showToast(
        result.failed ? 'error' : 'success',
        result.failed
          ? `${verb} ${result.succeeded}; ${result.failed} could not be moved${firstError ? `: ${firstError}` : ''}`
          : `${verb} ${result.succeeded} test case${result.succeeded === 1 ? '' : 's'}`,
      )
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'That failed'),
  })

  const filterCount = (status ? 1 : 0) + (priority ? 1 : 0) + (source ? 1 : 0) + (archived ? 1 : 0)
  const filtered = filterCount > 0 || search.trim() !== '' || scope.kind !== 'all'
  const clearFilters = () => {
    setStatus('')
    setPriority('')
    setSource('')
    setArchived(false)
    setPage(1)
  }
  const chips: FilterChip[] = [
    ...(status ? [{ key: 'status', label: 'Status', value: STATUSES.find((x) => x.value === status)?.label ?? status }] : []),
    ...(priority ? [{ key: 'priority', label: 'Priority', value: priority }] : []),
    ...(source ? [{ key: 'source', label: 'Source', value: source === 'own' ? 'Created here' : 'Copied from library' }] : []),
    ...(archived ? [{ key: 'archived', label: 'Archived', value: 'only' }] : []),
  ]
  const removeChip = (key: string) => {
    if (key === 'status') setStatus('')
    else if (key === 'priority') setPriority('')
    else if (key === 'source') setSource('')
    else if (key === 'archived') setArchived(false)
    setPage(1)
  }
  const ids = [...selected]

  const columns: ResponsiveColumn<RepoCaseSummary>[] = [
    {
      key: 'id',
      header: 'Test Case ID',
      tdClassName: 'whitespace-nowrap font-mono text-xs',
      card: 'meta',
      cell: (r) => r.display_id ?? '—',
    },
    {
      key: 'title',
      header: 'Title',
      card: 'title',
      cell: (r) => (
        <>
          <button
            type="button"
            className="text-left font-medium leading-6 text-[var(--brand)] hover:underline"
            onClick={() => setDialog({ id: r.id })}
          >
            {r.title}
          </button>
          <div className="text-xs text-[var(--muted-foreground)]">
            {[r.domain?.name, r.product?.name, r.module?.name].filter(Boolean).join(' › ') || 'Unclassified'}
          </div>
        </>
      ),
      cardCell: (r) => (
        <>
          <button
            type="button"
            className="min-h-11 rounded-[var(--radius-control)] text-left text-base font-medium hover:underline"
            onClick={() => setDialog({ id: r.id })}
          >
            {r.title}
          </button>
          <p className="text-sm text-[var(--muted-foreground)]">
            {[r.domain?.name, r.product?.name, r.module?.name].filter(Boolean).join(' › ') || 'Unclassified'}
          </p>
        </>
      ),
    },
    { key: 'priority', header: 'Priority', cell: (r) => r.priority },
    {
      key: 'status',
      header: 'Status',
      card: 'badge',
      cell: (r) => <Badge>{r.status.replace(/_/g, ' ')}</Badge>,
    },
    {
      key: 'source',
      header: 'Source',
      cell: (r) => {
        if (!r.source_global_case_id) return 'Own'
        const newer =
          r.library_current_version != null &&
          r.source_global_version != null &&
          r.library_current_version > r.source_global_version
        return (
          <span className="inline-flex flex-wrap items-center gap-1">
            <Badge tone="info">Library v{r.source_global_version}</Badge>
            {newer && <Badge tone="warning">v{r.library_current_version} available</Badge>}
          </span>
        )
      },
    },
    { key: 'version', header: 'Version', cell: (r) => `v${r.version_number}` },
  ]

  if (hierarchyQuery.isError) {
    return (
      <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
        Could not load the repository.
      </p>
    )
  }

  return (
    <div
      className="grid min-h-0 flex-1 gap-4 md:grid-cols-[var(--structure-cols)] md:grid-rows-[minmax(0,1fr)]"
      style={structure.gridStyle}
    >
      <ResizableSidebar api={structure}>
        {hierarchy ? (
          <HierarchyPanel
            hierarchy={hierarchy}
            scope={scope}
            onScope={(next) => {
              setScope(next)
              setPage(1)
              setSelected(new Set())
            }}
            canCreate={canCreate}
            canEdit={canEdit}
            total={totalAll}
          />
        ) : (
          <LoadingBlock label="Loading…" />
        )}
      </ResizableSidebar>

      <div className="flex min-h-0 min-w-0 flex-col gap-2">
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1">
        <ListToolbar
          search={{
            id: 'repo-search',
            value: search,
            onChange: (value) => {
              setSearch(value)
              setPage(1)
            },
            placeholder: 'Search ID, title or requirement',
          }}
          activeCount={filterCount}
          onClearFilters={clearFilters}
          chips={chips}
          onRemoveChip={removeChip}
          filters={
            <>
              <ListFilterField label="Status">
                <Select
                  id="repo-status"
                  aria-label="Status"
                  className="w-40"
                  value={status}
                  onChange={(e) => {
                    setStatus(e.target.value as RepoStatus | '')
                    setPage(1)
                  }}
                >
                  <option value="">All statuses</option>
                  {STATUSES.map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label}
                    </option>
                  ))}
                </Select>
              </ListFilterField>
              <ListFilterField label="Priority">
                <Select
                  id="repo-priority"
                  aria-label="Priority"
                  className="w-36"
                  value={priority}
                  onChange={(e) => {
                    setPriority(e.target.value as RepoPriority | '')
                    setPage(1)
                  }}
                >
                  <option value="">All priorities</option>
                  {PRIORITIES.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </Select>
              </ListFilterField>
              <ListFilterField label="Source">
                <Select
                  id="repo-source"
                  aria-label="Source"
                  className="w-40"
                  value={source}
                  onChange={(e) => {
                    setSource(e.target.value as 'global' | 'own' | '')
                    setPage(1)
                  }}
                >
                  <option value="">All sources</option>
                  <option value="own">Created here</option>
                  <option value="global">Copied from library</option>
                </Select>
              </ListFilterField>
              <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-9">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--brand)]"
                  checked={archived}
                  onChange={(e) => {
                    setArchived(e.target.checked)
                    setPage(1)
                    setSelected(new Set())
                  }}
                />
                Show archived only
              </label>
            </>
          }
        />
          </div>
          <div className="flex flex-wrap gap-2">
            {canExport && (
              <DropdownMenu
                label="Export test cases"
                trigger={(props) => (
                  <Button {...props} variant="outline" size="sm" className="max-md:min-h-11" disabled={exporter.isPending}>
                    <Download aria-hidden="true" className="size-4" />
                    {exporter.isPending ? 'Exporting…' : selected.size > 0 ? `Export ${selected.size} selected` : 'Export'}
                  </Button>
                )}
                items={(['xlsx', 'csv'] as const).map((format) => ({
                  label: format === 'xlsx' ? 'Excel (.xlsx)' : 'CSV (.csv)',
                  onSelect: () =>
                    exporter.mutate(
                      selected.size > 0
                        ? { format, test_case_ids: ids }
                        : {
                            format,
                            filters: {
                              ...(scope.kind === 'domain' ? { domain_id: scope.id } : {}),
                              ...(scope.kind === 'product' ? { product_id: scope.id } : {}),
                              ...(scope.kind === 'module' ? { module_id: scope.id } : {}),
                              ...(scope.kind === 'unclassified' ? { unclassified: true } : {}),
                              ...(debouncedSearch.trim() ? { search: debouncedSearch.trim() } : {}),
                              ...(status ? { status } : {}),
                              ...(priority ? { priority } : {}),
                              ...(source ? { source } : {}),
                              ...(archived ? { archived: true } : {}),
                            },
                          },
                    ),
                }))}
              />
            )}
            {canApprove && reviewScope && (
              <DropdownMenu
                label="Approve everything in view"
                trigger={(props) => (
                  <Button {...props} variant="outline" size="sm" className="max-md:min-h-11">
                    {scope.kind === 'all' ? 'Approve all' : `Approve all in ${scopeName}`}
                  </Button>
                )}
                items={[
                  { label: 'Approve all waiting for review', onSelect: () => setApprovingAll('waiting') },
                  { label: 'Submit drafts and approve all', onSelect: () => setApprovingAll('drafts') },
                ]}
              />
            )}
            {canCreate && (
              <Button size="sm" className="max-md:min-h-11" onClick={() => setDialog({ id: null })}>
                <Plus aria-hidden="true" className="size-4" /> New test case
              </Button>
            )}
          </div>
        </div>


        {canEdit && selected.size > 0 && (
          <div
            role="region"
            aria-label="Bulk actions"
            className="flex shrink-0 flex-wrap items-center gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] p-2 text-sm"
          >
            <span className="font-medium">{selected.size} selected</span>
            <Select
              aria-label="Set priority for selected"
              className="w-40"
              value={bulkPriority}
              disabled={bulk.isPending}
              onChange={(e) => {
                const value = e.target.value as RepoPriority | ''
                setBulkPriority(value)
                if (value) bulk.mutate({ action: 'update', test_case_ids: ids, priority: value })
              }}
            >
              <option value="">Set priority…</option>
              {PRIORITIES.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </Select>
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              disabled={review.isPending}
              onClick={() => review.mutate({ action: 'submit' })}
            >
              Submit for review
            </Button>
            {canApprove && (
              <Button
                size="sm"
                className="max-md:min-h-11"
                disabled={review.isPending}
                onClick={() => review.mutate({ action: 'approve' })}
              >
                Approve selected
              </Button>
            )}
            <Button variant="outline" size="sm" className="max-md:min-h-11" onClick={() => setMoving(true)}>
              Move to…
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setDeleting(true)}
            >
              Delete
            </Button>
            <Button variant="ghost" size="sm" className="max-md:min-h-11" onClick={() => setSelected(new Set())}>
              Clear
            </Button>
          </div>
        )}

        <ResponsiveTable
          label="Repository test cases"
          rows={rows}
          rowKey={(r) => r.id}
          columns={columns}
          stateCellClassName="px-4"
          fill
          selection={
            canEdit
              ? {
                  selected,
                  onToggle: (id) =>
                    setSelected((prev) => {
                      const next = new Set(prev)
                      if (next.has(id)) next.delete(id)
                      else next.add(id)
                      return next
                    }),
                  onToggleAll: () =>
                    setSelected((prev) =>
                      rows.every((r) => prev.has(r.id)) ? new Set() : new Set(rows.map((r) => r.id)),
                    ),
                  label: (r) => `Select ${r.title}`,
                }
              : undefined
          }
          state={
            listQuery.isLoading ? (
              <LoadingBlock label="Loading…" />
            ) : listQuery.isError ? (
              <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
                Could not load test cases.
              </p>
            ) : rows.length === 0 ? (
              <EmptyState
                variant={filtered ? 'filtered' : 'empty'}
                title={filtered ? 'No test cases match' : 'The repository is empty'}
                description={
                  filtered
                    ? 'Try a different filter or structure node.'
                    : 'Create a test case, or copy some from the Global Library tab.'
                }
              />
            ) : undefined
          }
        />
        <div className="shrink-0">
        <Pagination
          page={page}
          totalPages={totalPages}
          total={total}
          noun="test case"
          pageSize={PAGE_SIZE}
          onPageChange={setPage}
        />
        </div>
      </div>

      {dialog && hierarchy && (
        <RepoCaseDialog
          id={dialog.id}
          hierarchy={hierarchy}
          canEdit={canEdit}
          defaultPosition={
            scope.kind === 'domain'
              ? { domainId: scope.id, productId: '', moduleId: '' }
              : scope.kind === 'product'
                ? {
                    domainId: hierarchy.products.find((p) => p.id === scope.id)?.domain_id ?? '',
                    productId: scope.id,
                    moduleId: '',
                  }
                : undefined
          }
          onClose={() => setDialog(null)}
        />
      )}

      {hierarchy && (
        <Dialog open={moving} onClose={() => setMoving(false)} title={`Move ${selected.size} test case${selected.size === 1 ? '' : 's'}`} className="max-w-2xl">
          <form
            className="flex flex-col gap-4 text-sm"
            onSubmit={(e) => {
              e.preventDefault()
              bulk.mutate({
                action: 'update',
                test_case_ids: ids,
                repo_domain_id: movePosition.domainId || null,
                repo_product_id: movePosition.productId || null,
                repo_module_id: movePosition.moduleId || null,
              })
            }}
          >
            <PositionPicker hierarchy={hierarchy} value={movePosition} onChange={setMovePosition} idPrefix="repo-move" />
            <p className="text-xs text-[var(--muted-foreground)]">
              Leave everything on Unclassified to take them out of the structure.
            </p>
            <DialogFooter>
              <Button type="button" variant="outline" size="sm" onClick={() => setMoving(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={bulk.isPending}>
                {bulk.isPending ? 'Moving…' : 'Move'}
              </Button>
            </DialogFooter>
          </form>
        </Dialog>
      )}

      <ConfirmDialog
        open={approvingAll !== null}
        title={`Approve everything in ${scopeName}?`}
        description={`Approves every test case waiting for review${scope.kind === 'all' ? '' : ', including those in the products and modules under it'}${approvingAll === 'drafts' ? ', after submitting the drafts for review' : ''}. Each test case still goes through its normal approval checks, and any that cannot be approved are listed and left as they were. Approving your own submission needs an Admin.`}
        confirmLabel="Approve all"
        pending={review.isPending}
        onConfirm={() =>
          reviewScope && review.mutate({ action: 'approve', scope: reviewScope, includeDrafts: approvingAll === 'drafts' })
        }
        onClose={() => setApprovingAll(null)}
      />
      <ConfirmDialog
        open={deleting}
        title={`Delete ${selected.size} test case${selected.size === 1 ? '' : 's'}?`}
        description="They disappear from the repository. The deletion stays in the audit log."
        confirmLabel="Delete"
        destructive
        pending={bulk.isPending}
        onConfirm={() => bulk.mutate({ action: 'delete', test_case_ids: ids })}
        onClose={() => setDeleting(false)}
      />
    </div>
  )
}
