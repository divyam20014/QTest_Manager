import { useInfiniteQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { listTestCases } from '@/api/testCases'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { QuarantinedBadge } from '@/components/ui/QuarantinedBadge'
import { useDebouncedValue } from '@/lib/useDebouncedValue'

const PAGE_SIZE = 100

export interface PickedCase {
  title: string
  quarantined: boolean
}

/**
 * Picks approved test cases of one project for a run. The server searches and pages (a project
 * can hold thousands of cases; the old pickers silently showed only the first 100). What is
 * ticked is kept while searching or loading more, so a selection can be built across searches.
 */
export function ApprovedCasePicker({
  projectId,
  enabled,
  selected,
  onChange,
  excludeIds,
  listClassName = 'max-h-48',
}: {
  projectId: string
  enabled: boolean
  selected: Map<string, PickedCase>
  onChange: (next: Map<string, PickedCase>) => void
  /** Cases to leave out, e.g. those already in the run. */
  excludeIds?: Set<string>
  listClassName?: string
}) {
  const [search, setSearch] = useState('')
  const term = useDebouncedValue(search.trim(), 300)

  const query = useInfiniteQuery({
    queryKey: ['test-cases', projectId, 'run-picker', term],
    queryFn: ({ pageParam }) =>
      listTestCases(projectId, { status: 'approved', sort: 'title', page: pageParam, page_size: PAGE_SIZE, ...(term ? { search: term } : {}) }),
    initialPageParam: 1,
    getNextPageParam: (last, pages) => (pages.length * PAGE_SIZE < last.total ? pages.length + 1 : undefined),
    enabled,
  })

  const loaded = (query.data?.pages ?? []).flatMap((p) => p.items)
  const total = query.data?.pages[0]?.total ?? 0
  const rows = loaded.filter((tc) => !excludeIds?.has(tc.id))

  function toggle(id: string, title: string, quarantined: boolean) {
    const next = new Map(selected)
    if (next.has(id)) next.delete(id)
    else next.set(id, { title, quarantined })
    onChange(next)
  }

  function selectShown() {
    const next = new Map(selected)
    for (const tc of rows) next.set(tc.id, { title: tc.title, quarantined: tc.quarantined })
    onChange(next)
  }

  return (
    <div className="flex flex-col gap-2">
      <Input
        type="search"
        aria-label="Search test cases"
        placeholder="Search by title or ID"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      {!query.isLoading && rows.length === 0 && (
        <p className="text-xs text-[var(--muted-foreground)]">
          {term
            ? 'No approved test cases match this search.'
            : 'No approved test cases available — only approved cases can be bundled into a run.'}
        </p>
      )}
      <ul
        className={`flex flex-col gap-1 overflow-y-auto rounded-[var(--radius-control)] border border-[var(--border)] p-2 max-md:max-h-[40svh] ${listClassName}`}
      >
        {rows.map((tc) => (
          <li key={tc.id}>
            <label className="flex items-center gap-2 max-md:min-h-11">
              <input type="checkbox" checked={selected.has(tc.id)} onChange={() => toggle(tc.id, tc.title, tc.quarantined)} />
              {tc.title}
              {tc.quarantined && <QuarantinedBadge title={tc.quarantine_reason} />}
            </label>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted-foreground)]">
        <span>{loaded.length > 0 ? `Showing ${loaded.length} of ${total}` : ''}</span>
        <span className="flex items-center gap-2">
          <span>{selected.size} selected</span>
          {rows.length > 0 && (
            <Button type="button" variant="ghost" size="sm" onClick={selectShown}>
              Select all shown
            </Button>
          )}
          {query.hasNextPage && (
            <Button type="button" variant="outline" size="sm" loading={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>
              Load more
            </Button>
          )}
        </span>
      </div>
    </div>
  )
}
