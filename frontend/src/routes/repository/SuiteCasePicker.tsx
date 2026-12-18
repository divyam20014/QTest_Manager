import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, X } from 'lucide-react'

import { listRepoCases, type RepoPriority } from '@/api/repository'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useDebouncedValue } from '@/lib/useDebouncedValue'

/** One test case in a suite being built: what the user sees, and why it may not be allocatable. */
export interface Member {
  id: string
  label: string
  problem: string | null
}

const PAGE = 20
const PRIORITIES: RepoPriority[] = ['Low', 'Medium', 'High', 'Critical']

/** Search the repository and add test cases to a suite: filter, page, add one or all that are shown. */
export function SuiteCasePicker({
  members,
  onChange,
}: {
  members: Member[]
  onChange: (members: Member[]) => void
}) {
  const [search, setSearch] = useState('')
  const [priority, setPriority] = useState<RepoPriority | ''>('')
  const [approvedOnly, setApprovedOnly] = useState(false)
  const [page, setPage] = useState(1)
  const debounced = useDebouncedValue(search)
  const taken = new Set(members.map((m) => m.id))

  const results = useQuery({
    queryKey: ['repo-suite-picker', debounced, priority, approvedOnly, page],
    queryFn: () =>
      listRepoCases({
        search: debounced,
        priority,
        status: approvedOnly ? 'approved' : '',
        page,
        page_size: PAGE,
        sort: 'id',
      }),
  })
  const items = results.data?.items ?? []
  const total = results.data?.total ?? 0
  const lastPage = Math.max(1, Math.ceil(total / PAGE))
  const addable = items.filter((c) => !taken.has(c.id))

  const toMember = (c: (typeof items)[number]): Member => ({
    id: c.id,
    label: `${c.display_id ?? ''} ${c.title}`.trim(),
    problem: c.status === 'approved' ? null : `Not approved yet (${c.status.replace(/_/g, ' ')})`,
  })

  return (
    <div className="flex flex-col gap-2 rounded-[var(--radius-control)] border border-[var(--border)] p-3">
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex min-w-48 flex-1 flex-col gap-1.5">
          <Label htmlFor="suite-picker">Add repository test cases</Label>
          <Input
            id="suite-picker"
            placeholder="Search by ID, title or requirement"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="suite-picker-priority">Priority</Label>
          <Select
            id="suite-picker-priority"
            className="w-32"
            value={priority}
            onChange={(e) => {
              setPriority(e.target.value as RepoPriority | '')
              setPage(1)
            }}
          >
            <option value="">Any</option>
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </Select>
        </div>
        <label className="flex min-h-11 items-center gap-2 pb-1 text-sm md:min-h-9">
          <input
            type="checkbox"
            className="size-4 accent-[var(--brand)]"
            checked={approvedOnly}
            onChange={(e) => {
              setApprovedOnly(e.target.checked)
              setPage(1)
            }}
          />
          Approved only
        </label>
      </div>

      <div className="flex items-center justify-between gap-2 text-xs text-[var(--muted-foreground)]">
        <span>
          {results.isLoading ? 'Loading…' : `${total} test case${total === 1 ? '' : 's'} found`}
        </span>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="max-md:min-h-11"
          disabled={addable.length === 0}
          onClick={() => onChange([...members, ...addable.map(toMember)])}
        >
          Add all {addable.length} shown
        </Button>
      </div>

      {results.isError && (
        <p role="alert" className="text-xs text-[var(--destructive)]">
          Could not load the repository test cases.
        </p>
      )}
      <ul className="flex max-h-56 flex-col gap-1 overflow-y-auto" aria-label="Repository test cases">
        {items.map((c) => {
          const added = taken.has(c.id)
          return (
            <li key={c.id} className="flex items-center justify-between gap-2">
              <span className="min-w-0 truncate">
                <span className="font-mono text-xs">{c.display_id}</span> {c.title}
                <span className="ml-2 text-xs text-[var(--muted-foreground)]">
                  {c.priority}
                  {c.status !== 'approved' ? `, ${c.status.replace(/_/g, ' ')}` : ''}
                </span>
              </span>
              {added ? (
                <Badge tone="positive">Added</Badge>
              ) : (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="max-md:min-h-11"
                  aria-label={`Add ${c.title}`}
                  onClick={() => onChange([...members, toMember(c)])}
                >
                  Add
                </Button>
              )}
            </li>
          )
        })}
        {results.data && items.length === 0 && (
          <li className="text-xs text-[var(--muted-foreground)]">No test case matches.</li>
        )}
      </ul>
      {lastPage > 1 && (
        <div className="flex items-center justify-end gap-2 text-xs">
          <Button type="button" variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </Button>
          <span>
            Page {page} of {lastPage}
          </span>
          <Button type="button" variant="outline" size="sm" disabled={page >= lastPage} onClick={() => setPage(page + 1)}>
            Next page
          </Button>
        </div>
      )}
      <p className="text-xs text-[var(--muted-foreground)]">Only approved test cases can be allocated; others can be collected now.</p>
    </div>
  )
}

/** The suite's test cases in order, with move and remove controls. */
export function SelectedCaseList({
  members,
  onChange,
  readOnly = false,
}: {
  members: Member[]
  onChange: (members: Member[]) => void
  readOnly?: boolean
}) {
  const move = (index: number, delta: number) => {
    const next = [...members]
    const target = index + delta
    if (target < 0 || target >= next.length) return
    ;[next[index], next[target]] = [next[target], next[index]]
    onChange(next)
  }
  if (members.length === 0) return <p className="text-[var(--muted-foreground)]">No test cases yet.</p>
  return (
    <ol className="flex max-h-64 flex-col gap-1 overflow-y-auto">
      {members.map((m, i) => (
        <li key={m.id} className="flex items-center gap-2 rounded-[var(--radius-control)] border border-[var(--border)] px-2 py-1">
          <span className="w-6 text-right text-xs text-[var(--muted-foreground)]">{i + 1}</span>
          <span className="min-w-0 flex-1 truncate">{m.label}</span>
          {m.problem && <Badge tone="warning">{m.problem}</Badge>}
          {!readOnly && (
            <span className="flex">
              <Button type="button" variant="ghost" size="sm" aria-label={`Move ${m.label} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                <ArrowUp aria-hidden="true" className="size-4" />
              </Button>
              <Button type="button" variant="ghost" size="sm" aria-label={`Move ${m.label} down`} disabled={i === members.length - 1} onClick={() => move(i, 1)}>
                <ArrowDown aria-hidden="true" className="size-4" />
              </Button>
              <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${m.label}`} onClick={() => onChange(members.filter((x) => x.id !== m.id))}>
                <X aria-hidden="true" className="size-4" />
              </Button>
            </span>
          )}
        </li>
      ))}
    </ol>
  )
}
