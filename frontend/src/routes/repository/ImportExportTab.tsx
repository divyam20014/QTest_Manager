import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import { ApiError, downloadFile } from '@/api/client'
import { getHierarchy } from '@/api/repository'
import {
  listRepoExportHistory,
  listRepoImportHistory,
  repoExportDownloadPath,
  repoImportReportPath,
  repoTemplatePath,
  type ExportFilters,
  type ExportHistoryItem,
  type ImportHistoryItem,
} from '@/api/repositoryIo'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Pagination } from '@/components/ui/pagination'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'
import { formatWhen } from '@/lib/formatWhen'

import { RepositoryImportWizard } from './RepositoryImportWizard'
import { useRepositoryExport } from './useRepositoryExport'

const STATUS_TONE: Record<string, BadgeTone> = {
  succeeded: 'positive',
  failed: 'critical',
  queued: 'warning',
  running: 'warning',
}
const when = (iso: string) => formatWhen(iso)

/** Import and export of repository test cases, with their history. */
export function ImportExportTab() {
  const { user } = useAuth()
  const { show } = useToast()
  const canImport = hasPermission(user, 'repository.import')
  const canExport = hasPermission(user, 'repository.export')
  const [wizard, setWizard] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [importPage, setImportPage] = useState(1)
  const [exportPage, setExportPage] = useState(1)
  const [format, setFormat] = useState<'xlsx' | 'csv'>('xlsx')
  const [domainId, setDomainId] = useState('')
  const [status, setStatus] = useState('')
  const [priority, setPriority] = useState('')
  const [archived, setArchived] = useState(false)

  const hierarchy = useQuery({ queryKey: ['repo-hierarchy'], queryFn: getHierarchy, enabled: canExport })
  const importHistory = useQuery({
    queryKey: ['repo-import-history', importPage],
    queryFn: () => listRepoImportHistory(importPage),
    enabled: canImport,
    refetchInterval: (q) =>
      q.state.data?.items.some((i) => i.status === 'queued' || i.status === 'running') ? 3000 : false,
  })
  const exportHistory = useQuery({
    queryKey: ['repo-export-history', exportPage],
    queryFn: () => listRepoExportHistory(exportPage),
    enabled: canExport,
    refetchInterval: (q) =>
      q.state.data?.items.some((i) => i.status === 'queued' || i.status === 'running') ? 3000 : false,
  })
  const exporter = useRepositoryExport()

  async function download(path: string, name: string) {
    setBusy(path)
    try {
      await downloadFile(path, name)
    } catch (err) {
      show('error', err instanceof ApiError ? err.message : 'Download failed')
    } finally {
      setBusy(null)
    }
  }
  const template = useMutation({
    mutationFn: (f: 'xlsx' | 'csv') => downloadFile(repoTemplatePath(f), `repository_case_import_template.${f}`),
    onError: (err) => show('error', err instanceof ApiError ? err.message : 'Download failed'),
  })

  const filters: ExportFilters = {
    ...(domainId ? { domain_id: domainId } : {}),
    ...(status ? { status } : {}),
    ...(priority ? { priority } : {}),
    ...(archived ? { archived: true } : {}),
  }

  const importColumns: ResponsiveColumn<ImportHistoryItem>[] = [
    { key: 'when', header: 'When', card: 'meta', cell: (r) => when(r.created_at) },
    {
      key: 'file',
      header: 'File',
      card: 'title',
      cell: (r) => (
        <>
          <div className="font-medium">{r.filename ?? 'file'}</div>
          <div className="text-xs text-[var(--muted-foreground)]">
            {r.user_name ?? 'someone'} · {r.total_rows} rows
            {r.update_existing ? ' · updates allowed' : ''}
          </div>
        </>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      card: 'badge',
      cell: (r) => <Badge tone={STATUS_TONE[r.status] ?? 'neutral'}>{r.status}</Badge>,
    },
    {
      key: 'counts',
      header: 'Result',
      cell: (r) =>
        r.status === 'failed'
          ? (r.error ?? 'Failed')
          : `${r.created} created, ${r.updated} updated, ${r.skipped} skipped, ${r.errors} with errors`,
    },
    {
      key: 'report',
      header: '',
      card: 'none',
      cell: (r) =>
        r.has_report ? (
          <Button
            variant="outline"
            size="sm"
            className="max-md:min-h-11"
            disabled={busy !== null}
            onClick={() => download(repoImportReportPath(r.id), 'import-errors.csv')}
          >
            Error report
          </Button>
        ) : null,
    },
  ]
  const exportColumns: ResponsiveColumn<ExportHistoryItem>[] = [
    { key: 'when', header: 'When', card: 'meta', cell: (r) => when(r.created_at) },
    {
      key: 'what',
      header: 'Export',
      card: 'title',
      cell: (r) => (
        <>
          <div className="font-medium">
            {r.row_count} test case{r.row_count === 1 ? '' : 's'} ({r.format === 'xlsx' ? 'Excel' : 'CSV'})
          </div>
          <div className="text-xs text-[var(--muted-foreground)]">
            {r.user_name ?? 'someone'} · {r.scope === 'selected' ? 'selected test cases' : 'filtered'}
          </div>
        </>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      card: 'badge',
      cell: (r) => <Badge tone={STATUS_TONE[r.status] ?? 'neutral'}>{r.status}</Badge>,
    },
    {
      key: 'file',
      header: '',
      card: 'none',
      cell: (r) =>
        r.downloadable ? (
          <Button
            variant="outline"
            size="sm"
            className="max-md:min-h-11"
            disabled={busy !== null}
            onClick={() => download(repoExportDownloadPath(r.id), r.filename ?? `export.${r.format}`)}
          >
            Download
          </Button>
        ) : r.status === 'succeeded' ? (
          <span className="text-xs text-[var(--muted-foreground)]">Expired</span>
        ) : null,
    },
  ]

  const history = <T,>(
    label: string,
    query: { isLoading: boolean; isError: boolean; data?: { items: T[]; total: number } },
    columns: ResponsiveColumn<T>[],
    rowKey: (r: T) => string,
    page: number,
    onPage: (p: number) => void,
  ) => (
    <>
      <ResponsiveTable
        label={label}
        rows={query.data?.items ?? []}
        rowKey={rowKey}
        columns={columns}
        stateCellClassName="px-4"
        state={
          query.isLoading ? (
            <LoadingBlock label="Loading…" />
          ) : query.isError ? (
            <p role="alert" className="py-4 text-center text-sm text-[var(--status-serious)]">
              Could not load the history.
            </p>
          ) : (query.data?.items.length ?? 0) === 0 ? (
            <p className="py-4 text-center text-sm text-[var(--muted-foreground)]">Nothing yet.</p>
          ) : undefined
        }
      />
      <Pagination
        page={page}
        totalPages={Math.max(1, Math.ceil((query.data?.total ?? 0) / 10))}
        total={query.data?.total ?? 0}
        noun="entry"
        onPageChange={onPage}
      />
    </>
  )

  return (
    <div className="grid gap-4 lg:h-full lg:min-h-0 lg:grid-cols-2 lg:grid-rows-[minmax(0,1fr)]">
      {canImport && (
        <section aria-labelledby="repo-import-heading" className="flex min-h-0 min-w-0 flex-col gap-2 rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-card)] p-3">
          <h2 id="repo-import-heading" className="text-sm font-semibold">
            Import
          </h2>
          <p className="max-w-2xl text-sm text-[var(--muted-foreground)]">
            Bring test cases in from Excel or CSV. The template uses the same columns as a project test case, plus
            Domain, Product and Sub-product. Files exported from a project or from here import as they are.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" className="max-md:min-h-11" onClick={() => setWizard(true)}>
              Import test cases
            </Button>
            <Button variant="outline" size="sm" className="max-md:min-h-11" disabled={template.isPending} onClick={() => template.mutate('xlsx')}>
              Template (Excel)
            </Button>
            <Button variant="outline" size="sm" className="max-md:min-h-11" disabled={template.isPending} onClick={() => template.mutate('csv')}>
              Template (CSV)
            </Button>
          </div>
          <h3 className="mt-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Import history
          </h3>
          <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto">
            {history('Import history', importHistory, importColumns, (r) => r.id, importPage, setImportPage)}
          </div>
        </section>
      )}

      {canExport && (
        <section aria-labelledby="repo-export-heading" className="flex min-h-0 min-w-0 flex-col gap-2 rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-card)] p-3">
          <h2 id="repo-export-heading" className="text-sm font-semibold">
            Export
          </h2>
          <p className="max-w-2xl text-sm text-[var(--muted-foreground)]">
            Export the test cases that match the filters below. To export only some test cases, select them in My
            Library and use Export there.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="exp-domain">Domain</Label>
              <Select id="exp-domain" className="w-44" value={domainId} onChange={(e) => setDomainId(e.target.value)}>
                <option value="">All domains</option>
                {(hierarchy.data?.domains ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="exp-status">Status</Label>
              <Select id="exp-status" className="w-44" value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">All statuses</option>
                <option value="draft">Draft</option>
                <option value="ready_for_review">Ready for review</option>
                <option value="approved">Approved</option>
                <option value="deprecated">Deprecated</option>
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="exp-priority">Priority</Label>
              <Select id="exp-priority" className="w-36" value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="">All priorities</option>
                {['Low', 'Medium', 'High', 'Critical'].map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="exp-format">Format</Label>
              <Select id="exp-format" className="w-32" value={format} onChange={(e) => setFormat(e.target.value as 'xlsx' | 'csv')}>
                <option value="xlsx">Excel</option>
                <option value="csv">CSV</option>
              </Select>
            </div>
            <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-9">
              <input
                type="checkbox"
                className="size-4 accent-[var(--brand)]"
                checked={archived}
                onChange={(e) => setArchived(e.target.checked)}
              />
              Archived only
            </label>
            <Button size="sm" className="max-md:min-h-11" disabled={exporter.isPending} onClick={() => exporter.mutate({ format, filters })}>
              {exporter.isPending ? 'Exporting…' : 'Export'}
            </Button>
          </div>
          <h3 className="mt-2 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Export history
          </h3>
          <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto">
            {history('Export history', exportHistory, exportColumns, (r) => r.id, exportPage, setExportPage)}
          </div>
          <p className="text-xs text-[var(--muted-foreground)]">
            Export files are kept for 7 days. Only the person who exported, or an Admin, can download one.
          </p>
        </section>
      )}

      {wizard && <RepositoryImportWizard open onClose={() => setWizard(false)} />}
    </div>
  )
}
