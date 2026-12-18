import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy } from 'lucide-react'

import { hasPermission } from '@/api/auth'
import { ApiError, isForbidden } from '@/api/client'
import {
  copyFromGlobal,
  getGlobalFacets,
  getGlobalLibraryCase,
  listGlobalLibrary,
  type GlobalSummary,
  type RepoPriority,
} from '@/api/repository'
import { FilterBar } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Pagination } from '@/components/ui/pagination'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'
import { useDebouncedValue } from '@/lib/useDebouncedValue'

const PAGE_SIZE = 25
const PRIORITIES: RepoPriority[] = ['Low', 'Medium', 'High', 'Critical']

const position = (r: Pick<GlobalSummary, 'domain' | 'product' | 'sub_product' | 'module' | 'submodule'>) =>
  [r.domain, r.product, r.sub_product, r.module, r.submodule].filter(Boolean).join(' › ')

/** The platform's shared test cases. Read-only: a case is copied into the organization's own
 * repository, where it becomes an independent draft. */
export function GlobalLibraryTab() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const canCopy = hasPermission(user, 'repository.global.copy')

  const [search, setSearch] = useState('')
  const [domain, setDomain] = useState('')
  const [product, setProduct] = useState('')
  const [priority, setPriority] = useState<RepoPriority | ''>('')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [openId, setOpenId] = useState<string | null>(null)

  const debounced = useDebouncedValue(search)
  const params = { search: debounced, domain, product, priority, page, page_size: PAGE_SIZE }
  const listQuery = useQuery({
    queryKey: ['global-library', params],
    queryFn: () => listGlobalLibrary(params),
    placeholderData: keepPreviousData,
    retry: false,
  })
  const facetsQuery = useQuery({
    queryKey: ['global-library-facets'],
    queryFn: getGlobalFacets,
    retry: false,
    enabled: listQuery.isSuccess,
  })

  const copy = useMutation({
    mutationFn: (ids: string[]) => copyFromGlobal({ global_case_ids: ids }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ['repo-cases'] })
      queryClient.invalidateQueries({ queryKey: ['repo-hierarchy'] })
      setSelected(new Set())
      const parts = [`Copied ${result.copied}`]
      if (result.skipped) parts.push(`${result.skipped} already in your repository or unavailable`)
      showToast('success', `${parts.join('; ')}. Find them in My Repository as drafts.`)
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not copy'),
  })

  if (isForbidden(listQuery.error)) {
    return (
      <EmptyState
        title="The global library is not part of your plan"
        description="Ask your platform administrator to include it, or contact support."
      />
    )
  }

  const rows = listQuery.data?.items ?? []
  const total = listQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const facets = facetsQuery.data
  const productOptions = (facets?.products ?? []).filter((p) => !domain || p.domain === domain)
  const productNames = [...new Set(productOptions.map((p) => p.name))]
  const filterCount = (domain ? 1 : 0) + (product ? 1 : 0) + (priority ? 1 : 0)
  const filtered = filterCount > 0 || search.trim() !== ''

  const columns: ResponsiveColumn<GlobalSummary>[] = [
    {
      key: 'id',
      header: 'Library ID',
      tdClassName: 'whitespace-nowrap font-mono text-xs',
      card: 'meta',
      cell: (r) => r.display_id,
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
            onClick={() => setOpenId(r.id)}
          >
            {r.title}
          </button>
          <div className="text-xs text-[var(--muted-foreground)]">{position(r)}</div>
        </>
      ),
      cardCell: (r) => (
        <>
          <button type="button" className="min-h-11 rounded-[var(--radius-control)] text-left text-base font-medium hover:underline" onClick={() => setOpenId(r.id)}>
            {r.title}
          </button>
          <p className="text-sm text-[var(--muted-foreground)]">{position(r)}</p>
        </>
      ),
    },
    { key: 'priority', header: 'Priority', cell: (r) => r.priority },
    { key: 'steps', header: 'Steps', cell: (r) => r.step_count },
    {
      key: 'version',
      header: 'Version',
      card: 'badge',
      cell: (r) => <Badge tone="info">v{r.version_number}</Badge>,
    },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-end gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1">
      <FilterBar
        activeCount={filterCount}
        onClear={() => {
          setDomain('')
          setProduct('')
          setPriority('')
          setPage(1)
        }}
        desktopClear={false}
        primary={
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="lib-search" className="md:sr-only">Search</Label>
            <Input
              id="lib-search"
              className="w-64 max-md:w-full"
              placeholder="ID, title, domain or module"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setPage(1)
              }}
            />
          </div>
        }
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="lib-domain" className="md:sr-only">Domain</Label>
          <Select
            id="lib-domain"
            className="w-44"
            value={domain}
            onChange={(e) => {
              setDomain(e.target.value)
              setProduct('')
              setPage(1)
            }}
          >
            <option value="">All domains</option>
            {(facets?.domains ?? []).map((d) => (
              <option key={d.name} value={d.name}>
                {d.name} ({d.count})
              </option>
            ))}
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="lib-product" className="md:sr-only">Product</Label>
          <Select
            id="lib-product"
            className="w-44"
            value={product}
            onChange={(e) => {
              setProduct(e.target.value)
              setPage(1)
            }}
          >
            <option value="">All products</option>
            {productNames.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="lib-priority" className="md:sr-only">Priority</Label>
          <Select
            id="lib-priority"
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
        </div>
      </FilterBar>
        </div>
        <p className="hidden max-w-xs pb-1 text-xs text-[var(--muted-foreground)] xl:block">
          Maintained by the platform and read-only here. Copy a case to get your own draft.
        </p>
      </div>

      {canCopy && selected.size > 0 && (
        <div
          role="region"
          aria-label="Copy selected"
          className="flex shrink-0 flex-wrap items-center gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] p-2 text-sm"
        >
          <span className="font-medium">{selected.size} selected</span>
          <Button size="sm" className="max-md:min-h-11" disabled={copy.isPending} onClick={() => copy.mutate([...selected])}>
            <Copy aria-hidden="true" className="size-4" />
            {copy.isPending ? 'Copying…' : 'Copy to my repository'}
          </Button>
          <Button variant="ghost" size="sm" className="max-md:min-h-11" onClick={() => setSelected(new Set())}>
            Clear
          </Button>
        </div>
      )}

      <ResponsiveTable
        fill
        label="Global library test cases"
        rows={rows}
        rowKey={(r) => r.id}
        columns={columns}
        stateCellClassName="px-4"
        selection={
          canCopy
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
              Could not load the library.
            </p>
          ) : rows.length === 0 ? (
            <EmptyState
              variant={filtered ? 'filtered' : 'empty'}
              title={filtered ? 'No library cases match' : 'The library has nothing published yet'}
            />
          ) : undefined
        }
      />
      <div className="shrink-0">
      <Pagination
        page={page}
        totalPages={totalPages}
        total={total}
        noun="library case"
        pageSize={PAGE_SIZE}
        onPageChange={setPage}
      />
      </div>

      {openId && (
        <LibraryCaseDialog
          id={openId}
          canCopy={canCopy}
          copying={copy.isPending}
          onCopy={() => {
            copy.mutate([openId])
            setOpenId(null)
          }}
          onClose={() => setOpenId(null)}
        />
      )}
    </div>
  )
}

function LibraryCaseDialog({
  id,
  canCopy,
  copying,
  onCopy,
  onClose,
}: {
  id: string
  canCopy: boolean
  copying: boolean
  onCopy: () => void
  onClose: () => void
}) {
  const query = useQuery({ queryKey: ['global-library-case', id], queryFn: () => getGlobalLibraryCase(id) })
  const c = query.data
  const v = c?.current_version
  const field = (label: string, value: string | null | undefined) =>
    value ? (
      <div>
        <dt className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">{label}</dt>
        <dd className="whitespace-pre-line">{value}</dd>
      </div>
    ) : null
  return (
    <Dialog open onClose={onClose} title={c ? `${c.display_id} · ${v?.title ?? ''}` : 'Library test case'} className="max-w-3xl">
      {query.isLoading ? (
        <LoadingBlock label="Loading…" />
      ) : !c || !v ? (
        <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
          This library case is no longer available.
        </p>
      ) : (
        <div className="flex flex-col gap-4 overflow-y-auto text-sm">
          <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
            <Badge tone="info">Version {v.version_number}</Badge>
            <span>{position(c)}</span>
            <span>Priority {v.priority}</span>
          </div>
          <dl className="flex flex-col gap-3">
            {field('Description', v.description)}
            {field('Preconditions', v.prerequisite)}
            {field('Test data', v.test_data)}
            {field('Expected result', v.expected_result)}
            {field('Postconditions', v.postconditions)}
          </dl>
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              Steps
            </h3>
            <ol className="flex flex-col gap-2">
              {v.steps.map((s) => (
                <li key={s.step_number} className="rounded-[var(--radius-control)] border border-[var(--border)] p-3">
                  <p>
                    <span className="font-medium">{s.step_number}. </span>
                    {s.action}
                  </p>
                  <p className="text-[var(--muted-foreground)]">Expected: {s.expected}</p>
                  {s.test_data && <p className="text-xs text-[var(--muted-foreground)]">Data: {s.test_data}</p>}
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}
      <DialogFooter>
        <Button variant="outline" size="sm" onClick={onClose}>
          Close
        </Button>
        {canCopy && c && (
          <Button size="sm" disabled={copying} onClick={onCopy}>
            <Copy aria-hidden="true" className="size-4" /> Copy to my repository
          </Button>
        )}
      </DialogFooter>
    </Dialog>
  )
}
