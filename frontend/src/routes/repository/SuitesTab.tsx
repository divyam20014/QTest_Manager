import { LoadingBlock } from '@/components/ui/skeleton'
import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import {
  archiveSuite,
  compareSuiteVersions,
  getSuite,
  listAllocations,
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
import { formatDay } from '@/lib/formatWhen'

import { AllocationWizard } from './AllocationWizard'
import { SelectedCaseList, SuiteCasePicker, type Member } from './SuiteCasePicker'
import { SuiteWizard } from './SuiteWizard'

const when = (iso: string) => formatDay(iso)

/** Reusable collections of repository test cases, with a history of what each held. */
export function SuitesTab() {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'repository.suite.manage')
  const canAllocate = hasPermission(user, 'allocation.create')
  const queryClient = useQueryClient()
  const { show } = useToast()
  const [search, setSearch] = useState('')
  const [collection, setCollection] = useState('')
  const [archived, setArchived] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [allocating, setAllocating] = useState<{ id: string; name: string } | null>(null)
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
          <button type="button" className="text-left font-medium leading-6 text-[var(--brand)] hover:underline" onClick={() => setOpenId(r.id)}>
            {r.name}
          </button>
          {r.description && <div className="text-xs text-[var(--muted-foreground)]">{r.description}</div>}
        </>
      ),
      cardCell: (r) => (
        <button type="button" className="min-h-11 rounded-[var(--radius-control)] text-left text-base font-medium hover:underline" onClick={() => setOpenId(r.id)}>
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
    ...(canAllocate && !archived
      ? [
          {
            key: 'allocate',
            header: 'Actions',
            cell: (r: SuiteSummary) => (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="max-md:min-h-11"
                disabled={r.allocatable_count === 0}
                aria-label={'Allocate ' + r.name}
                onClick={() => setAllocating({ id: r.id, name: r.name })}
              >
                Allocate
              </Button>
            ),
          } satisfies ResponsiveColumn<SuiteSummary>,
        ]
      : []),
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-end gap-2">
        <div className="min-w-0 flex-1">
      <FilterBar
        activeCount={(collection ? 1 : 0) + (archived ? 1 : 0)}
        onClear={() => {
          setCollection('')
          setArchived(false)
        }}
        desktopClear={false}
        primary={
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="suite-search" className="md:sr-only">Search</Label>
            <Input id="suite-search" className="w-64 max-md:w-full" placeholder="Suite name" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
        }
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="suite-collection" className="md:sr-only">Collection</Label>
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
        </div>
        <div className="flex flex-wrap gap-2">
        {canManage && (
          <Button size="sm" className="max-md:min-h-11" onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" className="size-4" /> New suite
          </Button>
        )}
      </div>
      </div>
      <ResponsiveTable
        fill
        label="Test suites"
        rows={rows}
        rowKey={(r) => r.id}
        columns={columns}
        stateCellClassName="px-4"
        state={
          list.isLoading ? (
            <LoadingBlock label="Loading…" />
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
      {creating && (
        <SuiteWizard
          onClose={() => setCreating(false)}
          onAllocate={(suite) => {
            setCreating(false)
            setAllocating({ id: suite.id, name: suite.name })
          }}
        />
      )}
      {openId && (
        <SuiteDialog
          id={openId}
          canManage={canManage}
          canAllocate={canAllocate}
          onClose={() => setOpenId(null)}
          onAllocate={(suite) => {
            setOpenId(null)
            setAllocating({ id: suite.id, name: suite.name })
          }}
        />
      )}
      {allocating && (
        <AllocationWizard
          initialSuites={[allocating]}
          onClose={() => setAllocating(null)}
          onCreated={(a) => {
            setAllocating(null)
            void queryClient.invalidateQueries({ queryKey: ['repo-allocations'] })
            show('success', 'Allocated ' + a.name + '. Find it on the Allocation tab.')
          }}
        />
      )}
    </div>
  )
}

function SuiteDialog({
  id,
  canManage,
  canAllocate,
  onClose,
  onAllocate,
}: {
  id: string
  canManage: boolean
  canAllocate: boolean
  onClose: () => void
  onAllocate: (suite: SuiteDetail) => void
}) {
  const detail = useQuery({ queryKey: ['repo-suite', id], queryFn: () => getSuite(id) })
  if (detail.isLoading) {
    return (
      <Dialog open onClose={onClose} title="Test suite">
        <LoadingBlock label="Loading…" />
      </Dialog>
    )
  }
  if (!detail.data) {
    return (
      <Dialog open onClose={onClose} title="Test suite">
        <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
          Could not load this suite.
        </p>
      </Dialog>
    )
  }
  return <SuiteForm key={id} suite={detail.data} canManage={canManage} canAllocate={canAllocate} onClose={onClose} onAllocate={onAllocate} />
}

type Section = 'cases' | 'allocations' | 'history'

function SuiteForm({
  suite,
  canManage,
  canAllocate,
  onClose,
  onAllocate,
}: {
  suite: SuiteDetail
  canManage: boolean
  canAllocate: boolean
  onClose: () => void
  onAllocate: (suite: SuiteDetail) => void
}) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const [name, setName] = useState(suite.name)
  const [description, setDescription] = useState(suite.description ?? '')
  const [collection, setCollection] = useState(suite.collection ?? '')
  const [note, setNote] = useState('')
  const [members, setMembers] = useState<Member[]>(
    suite.cases.map((c) => ({
      id: c.test_case_id,
      label: `${c.display_id ?? ''} ${c.title ?? '(no longer exists)'}`.trim(),
      problem: c.problem,
    })),
  )
  const [section, setSection] = useState<Section>('cases')
  const readOnly = !canManage || suite.archived_at !== null

  const original = useMemo(() => suite.cases.map((c) => c.test_case_id), [suite])
  const casesChanged = members.map((m) => m.id).join() !== original.join()
  const detailsChanged =
    name !== suite.name || (description || null) !== suite.description || (collection.trim() || null) !== suite.collection
  const dirty = casesChanged || detailsChanged

  const refresh = () => {
    for (const key of ['repo-suites', 'repo-suite', 'repo-suite-collections', 'repo-suite-versions']) {
      void queryClient.invalidateQueries({ queryKey: [key] })
    }
  }
  const save = useMutation({
    mutationFn: async () => {
      let result = suite
      if (detailsChanged) {
        result = await updateSuite(suite.id, {
          name,
          description: description || null,
          collection: collection.trim() || null,
        })
      }
      if (casesChanged) {
        result = await setSuiteCases(suite.id, {
          test_case_ids: members.map((m) => m.id),
          note: note || null,
          expected_version: suite.current_version,
        })
      }
      return result
    },
    onSuccess: () => {
      refresh()
      show('success', 'Suite saved')
      onClose()
    },
  })
  const archive = useMutation({
    mutationFn: () => (suite.archived_at ? restoreSuite(suite.id) : archiveSuite(suite.id)),
    onSuccess: () => {
      refresh()
      show('success', suite.archived_at ? 'Restored' : 'Archived')
      onClose()
    },
    onError: (err) => show('error', err instanceof ApiError ? err.message : 'That did not work'),
  })
  const error = save.error instanceof ApiError ? save.error.message : null
  const sections: { key: Section; label: string }[] = [
    { key: 'cases', label: `Test cases (${members.length})` },
    { key: 'allocations', label: 'Allocations' },
    { key: 'history', label: `Version history (v${suite.current_version})` },
  ]

  return (
    <Dialog open onClose={onClose} title="Test suite" className="max-w-3xl">
      <form
        className="flex flex-col gap-4 overflow-y-auto text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (!readOnly && dirty) save.mutate()
        }}
      >
        {suite.archived_at && <p className="rounded-[var(--radius-control)] bg-[var(--muted)] p-2 text-xs">This suite is archived. Restore it to change it.</p>}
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

        <div role="group" aria-label="Suite sections" className="flex flex-wrap gap-2">
          {sections.map((s) => (
            <Button
              key={s.key}
              type="button"
              size="sm"
              variant={section === s.key ? 'default' : 'outline'}
              aria-pressed={section === s.key}
              className="max-md:min-h-11"
              onClick={() => setSection(s.key)}
            >
              {s.label}
            </Button>
          ))}
        </div>

        {section === 'cases' && (
          <section aria-label="Suite test cases" className="flex flex-col gap-2">
            <SelectedCaseList members={members} onChange={setMembers} readOnly={readOnly} />
            {!readOnly && <SuiteCasePicker members={members} onChange={setMembers} />}
            {!readOnly && casesChanged && (
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="suite-note">Note for the version history (optional)</Label>
                <Input id="suite-note" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
              </div>
            )}
          </section>
        )}
        {section === 'allocations' && <SuiteAllocations suiteId={suite.id} />}
        {section === 'history' && <VersionHistory suite={suite} canRestore={!readOnly} onRestored={refresh} />}

        {error && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {error}
          </p>
        )}
        <DialogFooter>
          {canManage && (
            <Button type="button" variant="outline" size="sm" className="mr-auto max-md:min-h-11" disabled={archive.isPending} onClick={() => archive.mutate()}>
              {suite.archived_at ? 'Restore suite' : 'Archive suite'}
            </Button>
          )}
          {canAllocate && !suite.archived_at && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              disabled={suite.allocatable_count === 0 || dirty}
              title={dirty ? 'Save your changes first' : suite.allocatable_count === 0 ? 'No approved test cases to allocate' : undefined}
              onClick={() => onAllocate(suite)}
            >
              Allocate
            </Button>
          )}
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            {readOnly ? 'Close' : 'Cancel'}
          </Button>
          {!readOnly && (
            <Button type="submit" size="sm" disabled={save.isPending || !dirty}>
              {save.isPending ? 'Saving…' : 'Save'}
            </Button>
          )}
        </DialogFooter>
      </form>
    </Dialog>
  )
}

/** Where this suite has been allocated, with progress. */
function SuiteAllocations({ suiteId }: { suiteId: string }) {
  const list = useQuery({ queryKey: ['repo-allocations', 'suite', suiteId], queryFn: () => listAllocations({ suite_id: suiteId }) })
  const rows = list.data?.items ?? []
  if (list.isLoading) return <LoadingBlock label="Loading…" />
  if (list.isError) return <p role="alert" className="text-[var(--status-serious)]">Could not load the allocations.</p>
  if (rows.length === 0) return <p className="text-[var(--muted-foreground)]">This suite has not been allocated yet.</p>
  return (
    <ul aria-label="Suite allocations" className="flex max-h-72 flex-col gap-1 overflow-y-auto">
      {rows.map((a) => (
        <li key={a.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[var(--radius-control)] border border-[var(--border)] px-2 py-1.5">
          <span className="font-medium">{a.name}</span>
          <Badge tone={a.status === 'active' ? 'info' : a.status === 'completed' ? 'positive' : 'neutral'}>{a.status}</Badge>
          <span className="text-xs text-[var(--muted-foreground)]">
            {a.project_name ?? 'Project'} · {a.progress.total} test cases
            {a.testers.length ? ` · ${a.testers.join(', ')}` : ''} · {when(a.created_at)}
          </span>
        </li>
      ))}
    </ul>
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
    <div className="mt-2 flex flex-col gap-3 rounded-[var(--radius-control)] border border-[var(--border)] p-3">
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
                <p key={c.test_case_id} className="rounded-[var(--radius-control)] bg-[var(--status-good-bg)] px-2 py-1 text-[var(--status-good)]">
                  Added: {c.display_id} {c.title}
                </p>
              ))}
              {compare.data.removed.map((c) => (
                <p key={c.test_case_id} className="rounded-[var(--radius-control)] bg-[var(--status-serious-bg)] px-2 py-1 text-[var(--status-serious)]">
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
