import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, Plus, X } from 'lucide-react'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { listRepoCases } from '@/api/repository'
import {
  archiveSuite,
  compareSuiteVersions,
  createSuite,
  getSuite,
  listCollections,
  listSuites,
  listSuiteVersions,
  restoreSuite,
  restoreSuiteVersion,
  setSuiteCases,
  updateSuite,
  type SuiteDetail,
  type SuiteSummary,
} from '@/api/repositoryAllocation'
import { FilterBar } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useDebouncedValue } from '@/lib/useDebouncedValue'
import { useToast } from '@/lib/toast'

const when = (iso: string) => new Date(iso).toLocaleDateString()

/** Reusable collections of repository test cases, with a history of what each held. */
export function SuitesTab() {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'repository.suite.manage')
  const [search, setSearch] = useState('')
  const [collection, setCollection] = useState('')
  const [archived, setArchived] = useState(false)
  const [openId, setOpenId] = useState<string | 'new' | null>(null)
  const debounced = useDebouncedValue(search)

  const list = useQuery({
    queryKey: ['repo-suites', debounced, collection, archived],
    queryFn: () => listSuites({ search: debounced, collection, archived }),
  })
  const collections = useQuery({ queryKey: ['repo-suite-collections'], queryFn: listCollections })
  const rows = list.data?.items ?? []

  const columns: ResponsiveColumn<SuiteSummary>[] = [
    {
      key: 'name',
      header: 'Suite',
      card: 'title',
      cell: (r) => (
        <>
          <button type="button" className="text-left font-medium text-[var(--brand)] hover:underline" onClick={() => setOpenId(r.id)}>
            {r.name}
          </button>
          {r.description && <div className="text-xs text-[var(--muted-foreground)]">{r.description}</div>}
        </>
      ),
      cardCell: (r) => (
        <button type="button" className="min-h-11 text-left text-base font-medium" onClick={() => setOpenId(r.id)}>
          {r.name}
        </button>
      ),
    },
    { key: 'collection', header: 'Collection', cell: (r) => r.collection ?? '—' },
    {
      key: 'cases',
      header: 'Test cases',
      cell: (r) =>
        r.allocatable_count === r.case_count
          ? `${r.case_count}`
          : `${r.case_count} (${r.allocatable_count} can be allocated)`,
    },
    { key: 'version', header: 'Version', card: 'badge', cell: (r) => <Badge tone="info">v{r.current_version}</Badge> },
    { key: 'updated', header: 'Updated', cell: (r) => when(r.updated_at) },
  ]

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-2xl text-sm text-[var(--muted-foreground)]">
          A suite is a named, ordered set of repository test cases you allocate again and again. Every change to its
          test cases is kept as a new version.
        </p>
        {canManage && (
          <Button size="sm" className="max-md:min-h-11" onClick={() => setOpenId('new')}>
            <Plus aria-hidden="true" className="size-4" /> New suite
          </Button>
        )}
      </div>
      <FilterBar
        activeCount={(collection ? 1 : 0) + (archived ? 1 : 0)}
        onClear={() => {
          setCollection('')
          setArchived(false)
        }}
        desktopClear={false}
        primary={
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="suite-search">Search</Label>
            <Input id="suite-search" className="w-64 max-md:w-full" placeholder="Suite name" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
        }
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="suite-collection">Collection</Label>
          <Select id="suite-collection" className="w-48" value={collection} onChange={(e) => setCollection(e.target.value)}>
            <option value="">All collections</option>
            {(collections.data ?? [])
              .filter((c) => c.name)
              .map((c) => (
                <option key={c.name} value={c.name as string}>
                  {c.name} ({c.suite_count})
                </option>
              ))}
          </Select>
        </div>
        <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-9">
          <input type="checkbox" className="size-4 accent-[var(--brand)]" checked={archived} onChange={(e) => setArchived(e.target.checked)} />
          Show archived only
        </label>
      </FilterBar>
      <ResponsiveTable
        label="Test suites"
        rows={rows}
        rowKey={(r) => r.id}
        columns={columns}
        stateCellClassName="px-4"
        state={
          list.isLoading ? (
            <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">Loading…</p>
          ) : list.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
              Could not load the suites.
            </p>
          ) : rows.length === 0 ? (
            <EmptyState
              variant={search || collection || archived ? 'filtered' : 'empty'}
              title={search || collection || archived ? 'No suites match' : 'No suites yet'}
              description={canManage && !archived ? 'Create a suite to group test cases you run together.' : undefined}
            />
          ) : undefined
        }
      />
      {openId && <SuiteDialog id={openId === 'new' ? null : openId} canManage={canManage} onClose={() => setOpenId(null)} />}
    </div>
  )
}

interface Member {
  id: string
  label: string
  problem: string | null
}

function SuiteDialog({ id, canManage, onClose }: { id: string | null; canManage: boolean; onClose: () => void }) {
  const detail = useQuery({ queryKey: ['repo-suite', id], queryFn: () => getSuite(id as string), enabled: id !== null })
  const title = id === null ? 'New suite' : 'Test suite'
  if (id !== null && detail.isLoading) {
    return (
      <Dialog open onClose={onClose} title={title}>
        <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">Loading…</p>
      </Dialog>
    )
  }
  if (id !== null && !detail.data) {
    return (
      <Dialog open onClose={onClose} title={title}>
        <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
          Could not load this suite.
        </p>
      </Dialog>
    )
  }
  return <SuiteForm key={id ?? 'new'} title={title} suite={detail.data ?? null} canManage={canManage} onClose={onClose} />
}

function SuiteForm({
  title,
  suite,
  canManage,
  onClose,
}: {
  title: string
  suite: SuiteDetail | null
  canManage: boolean
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const [name, setName] = useState(suite?.name ?? '')
  const [description, setDescription] = useState(suite?.description ?? '')
  const [collection, setCollection] = useState(suite?.collection ?? '')
  const [note, setNote] = useState('')
  const [members, setMembers] = useState<Member[]>(
    (suite?.cases ?? []).map((c) => ({
      id: c.test_case_id,
      label: `${c.display_id ?? ''} ${c.title ?? '(no longer exists)'}`.trim(),
      problem: c.problem,
    })),
  )
  const [pickerSearch, setPickerSearch] = useState('')
  const [showHistory, setShowHistory] = useState(false)
  const debouncedPicker = useDebouncedValue(pickerSearch)
  const readOnly = !canManage || (suite?.archived_at ?? null) !== null

  const original = useMemo(() => (suite?.cases ?? []).map((c) => c.test_case_id), [suite])
  const casesChanged = members.map((m) => m.id).join() !== original.join()

  const picker = useQuery({
    queryKey: ['repo-suite-picker', debouncedPicker],
    queryFn: () => listRepoCases({ search: debouncedPicker, page_size: 20, sort: 'id' }),
    enabled: !readOnly,
  })
  const taken = new Set(members.map((m) => m.id))

  const refresh = () => {
    for (const key of ['repo-suites', 'repo-suite', 'repo-suite-collections', 'repo-suite-versions']) {
      void queryClient.invalidateQueries({ queryKey: [key] })
    }
  }
  const save = useMutation({
    mutationFn: async () => {
      const ids = members.map((m) => m.id)
      if (suite === null) {
        return createSuite({
          name,
          description: description || null,
          collection: collection.trim() || null,
          test_case_ids: ids,
          note: note || null,
        })
      }
      let result = suite
      if (name !== suite.name || (description || null) !== suite.description || (collection.trim() || null) !== suite.collection) {
        result = await updateSuite(suite.id, {
          name,
          description: description || null,
          collection: collection.trim() || null,
        })
      }
      if (casesChanged) {
        result = await setSuiteCases(suite.id, { test_case_ids: ids, note: note || null, expected_version: suite.current_version })
      }
      return result
    },
    onSuccess: () => {
      refresh()
      show('success', suite === null ? 'Suite created' : 'Suite saved')
      onClose()
    },
  })
  const archive = useMutation({
    mutationFn: () => (suite?.archived_at ? restoreSuite(suite.id) : archiveSuite((suite as SuiteDetail).id)),
    onSuccess: () => {
      refresh()
      show('success', suite?.archived_at ? 'Restored' : 'Archived')
      onClose()
    },
    onError: (err) => show('error', err instanceof ApiError ? err.message : 'That did not work'),
  })
  const error = save.error instanceof ApiError ? save.error.message : null

  const move = (index: number, delta: number) =>
    setMembers((list) => {
      const next = [...list]
      const target = index + delta
      if (target < 0 || target >= next.length) return list
      ;[next[index], next[target]] = [next[target], next[index]]
      return next
    })

  return (
    <Dialog open onClose={onClose} title={title} className="max-w-3xl">
      <form
        className="flex flex-col gap-4 overflow-y-auto text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (!readOnly) save.mutate()
        }}
      >
        {suite?.archived_at && <p className="rounded-md bg-[var(--muted)] p-2 text-xs">This suite is archived. Restore it to change it.</p>}
        <div className="grid gap-3 md:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="suite-name">Name</Label>
            <Input id="suite-name" required minLength={3} maxLength={120} readOnly={readOnly} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="suite-coll">Collection (optional)</Label>
            <Input id="suite-coll" maxLength={80} readOnly={readOnly} value={collection} onChange={(e) => setCollection(e.target.value)} />
          </div>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="suite-desc">Description</Label>
          <Textarea id="suite-desc" readOnly={readOnly} value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>

        <section aria-labelledby="suite-cases-h" className="flex flex-col gap-2">
          <h3 id="suite-cases-h" className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Test cases ({members.length})
          </h3>
          {members.length === 0 ? (
            <p className="text-[var(--muted-foreground)]">No test cases yet.</p>
          ) : (
            <ol className="flex max-h-64 flex-col gap-1 overflow-y-auto">
              {members.map((m, i) => (
                <li key={m.id} className="flex items-center gap-2 rounded-md border border-[var(--border)] px-2 py-1">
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
                      <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${m.label}`} onClick={() => setMembers(members.filter((x) => x.id !== m.id))}>
                        <X aria-hidden="true" className="size-4" />
                      </Button>
                    </span>
                  )}
                </li>
              ))}
            </ol>
          )}
          {!readOnly && (
            <div className="flex flex-col gap-2 rounded-md border border-[var(--border)] p-3">
              <Label htmlFor="suite-picker">Add repository test cases</Label>
              <Input id="suite-picker" placeholder="Search by ID, title or requirement" value={pickerSearch} onChange={(e) => setPickerSearch(e.target.value)} />
              <ul className="flex max-h-48 flex-col gap-1 overflow-y-auto">
                {(picker.data?.items ?? [])
                  .filter((c) => !taken.has(c.id))
                  .map((c) => (
                    <li key={c.id} className="flex items-center justify-between gap-2">
                      <span className="min-w-0 truncate">
                        <span className="font-mono text-xs">{c.display_id}</span> {c.title}
                        {c.status !== 'approved' && (
                          <span className="ml-2 text-xs text-[var(--muted-foreground)]">({c.status.replace(/_/g, ' ')})</span>
                        )}
                      </span>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="max-md:min-h-11"
                        aria-label={`Add ${c.title}`}
                        onClick={() =>
                          setMembers([...members, { id: c.id, label: `${c.display_id ?? ''} ${c.title}`.trim(), problem: c.status === 'approved' ? null : `Not approved yet (${c.status.replace(/_/g, ' ')})` }])
                        }
                      >
                        Add
                      </Button>
                    </li>
                  ))}
                {picker.data && picker.data.items.every((c) => taken.has(c.id)) && (
                  <li className="text-xs text-[var(--muted-foreground)]">Nothing more to add for this search.</li>
                )}
              </ul>
              <p className="text-xs text-[var(--muted-foreground)]">Only approved test cases can be allocated; others can be collected now.</p>
            </div>
          )}
          {!readOnly && (suite === null || casesChanged) && (
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="suite-note">Note for the version history (optional)</Label>
              <Input id="suite-note" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
          )}
        </section>

        {suite && (
          <div>
            <Button type="button" variant="outline" size="sm" className="max-md:min-h-11" onClick={() => setShowHistory((v) => !v)}>
              {showHistory ? 'Hide version history' : `Version history (v${suite.current_version})`}
            </Button>
            {showHistory && <VersionHistory suite={suite} canRestore={!readOnly} onRestored={refresh} />}
          </div>
        )}
        {error && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {error}
          </p>
        )}
        <DialogFooter>
          {suite && canManage && (
            <Button type="button" variant="outline" size="sm" className="mr-auto max-md:min-h-11" disabled={archive.isPending} onClick={() => archive.mutate()}>
              {suite.archived_at ? 'Restore suite' : 'Archive suite'}
            </Button>
          )}
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            {readOnly ? 'Close' : 'Cancel'}
          </Button>
          {!readOnly && (
            <Button type="submit" size="sm" disabled={save.isPending}>
              {save.isPending ? 'Saving…' : suite ? 'Save' : 'Create suite'}
            </Button>
          )}
        </DialogFooter>
      </form>
    </Dialog>
  )
}

function VersionHistory({ suite, canRestore, onRestored }: { suite: SuiteDetail; canRestore: boolean; onRestored: () => void }) {
  const { show } = useToast()
  const versions = useQuery({ queryKey: ['repo-suite-versions', suite.id, suite.current_version], queryFn: () => listSuiteVersions(suite.id) })
  const [from, setFrom] = useState<number | null>(null)
  const list = versions.data ?? []
  const fromV = from ?? Math.max(1, suite.current_version - 1)
  const compare = useQuery({
    queryKey: ['repo-suite-compare', suite.id, fromV, suite.current_version],
    queryFn: () => compareSuiteVersions(suite.id, fromV, suite.current_version),
    enabled: list.length > 1 && fromV !== suite.current_version,
  })
  const restore = useMutation({
    mutationFn: (v: number) => restoreSuiteVersion(suite.id, v),
    onSuccess: () => {
      show('success', 'Restored as a new version')
      onRestored()
    },
    onError: (err) => show('error', err instanceof ApiError ? err.message : 'Could not restore'),
  })
  return (
    <div className="mt-2 flex flex-col gap-3 rounded-md border border-[var(--border)] p-3">
      <ul className="flex flex-col gap-1">
        {list.map((v) => (
          <li key={v.version_number} className="flex flex-wrap items-center gap-2">
            <span className="font-medium">Version {v.version_number}</span>
            <span className="text-xs text-[var(--muted-foreground)]">
              {v.case_count} cases · {v.created_by_name ?? 'someone'} · {when(v.created_at)}
              {v.note ? ` · ${v.note}` : ''}
            </span>
            {canRestore && v.version_number !== suite.current_version && (
              <Button type="button" variant="outline" size="sm" className="max-md:min-h-11" disabled={restore.isPending} onClick={() => restore.mutate(v.version_number)}>
                Restore version {v.version_number}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {list.length > 1 && (
        <div className="flex flex-col gap-2">
          <div className="flex items-end gap-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="suite-cmp">Compare version</Label>
              <Select id="suite-cmp" className="w-40" value={String(fromV)} onChange={(e) => setFrom(Number(e.target.value))}>
                {list
                  .filter((v) => v.version_number !== suite.current_version)
                  .map((v) => (
                    <option key={v.version_number} value={v.version_number}>
                      Version {v.version_number}
                    </option>
                  ))}
              </Select>
            </div>
            <span className="pb-2 text-xs">with the current version</span>
          </div>
          {compare.data && (
            <div aria-label="Suite version comparison" className="flex flex-col gap-1 text-xs">
              {compare.data.added.map((c) => (
                <p key={c.test_case_id} className="rounded-md bg-[var(--status-good-bg)] px-2 py-1 text-[var(--status-good)]">
                  Added: {c.display_id} {c.title}
                </p>
              ))}
              {compare.data.removed.map((c) => (
                <p key={c.test_case_id} className="rounded-md bg-[var(--status-serious-bg)] px-2 py-1 text-[var(--status-serious)]">
                  Removed: {c.display_id} {c.title}
                </p>
              ))}
              {compare.data.reordered && <p>The order changed.</p>}
              {!compare.data.added.length && !compare.data.removed.length && !compare.data.reordered && <p>No difference.</p>}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
