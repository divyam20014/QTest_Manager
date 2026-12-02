import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { listProjects } from '@/api/projects'
import {
  deleteAllocationTemplate,
  listAllocationTemplates,
  runAllocationTemplate,
  type AllocationDetail,
  type AllocationTemplate,
} from '@/api/repositoryAllocation'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useToast } from '@/lib/toast'

/** ADR-176: saved allocation setups. Run one again with a new name and dates, or delete it. */
export function TemplatesDialog({
  canEdit,
  onClose,
  onCreated,
}: {
  canEdit: boolean
  onClose: () => void
  onCreated: (a: AllocationDetail) => void
}) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const templates = useQuery({ queryKey: ['repo-alloc-templates'], queryFn: listAllocationTemplates })
  const [using, setUsing] = useState<AllocationTemplate | null>(null)
  const [deleting, setDeleting] = useState<AllocationTemplate | null>(null)
  const remove = useMutation({
    mutationFn: (id: string) => deleteAllocationTemplate(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['repo-alloc-templates'] })
      setDeleting(null)
      show('success', 'Template deleted')
    },
    onError: (err) => {
      setDeleting(null)
      show('error', err instanceof ApiError ? err.message : 'Could not delete')
    },
  })
  const rows = templates.data ?? []
  const count = (t: AllocationTemplate) => t.body.suites.length + t.body.test_case_ids.length
  return (
    <Dialog open onClose={onClose} title="Allocation templates" className="max-w-2xl">
      <div className="flex flex-col gap-3 overflow-y-auto text-sm">
        {templates.isLoading && <p className="py-4 text-center text-[var(--muted-foreground)]">Loading…</p>}
        {templates.isError && (
          <p role="alert" className="py-4 text-center text-[var(--status-serious)]">
            Could not load the templates.
          </p>
        )}
        {templates.isSuccess && rows.length === 0 && (
          <p className="py-4 text-center text-[var(--muted-foreground)]">
            No templates yet. Tick “Save this setup as a template” when you review a new allocation.
          </p>
        )}
        <ul className="flex flex-col gap-2" aria-label="Templates">
          {rows.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--border)] p-2">
              <span className="flex min-w-0 flex-col">
                <span className="truncate font-medium">{t.name}</span>
                <span className="truncate text-xs text-[var(--muted-foreground)]">
                  {t.description ? `${t.description} · ` : ''}
                  {count(t)} suite{t.body.suites.length === 1 ? '' : 's'} / test case selection{count(t) === 1 ? '' : 's'} · {t.body.assignment.strategy.replace('_', ' ')}
                  {t.created_by_name ? ` · by ${t.created_by_name}` : ''}
                </span>
              </span>
              {canEdit && (
                <span className="flex gap-2">
                  <Button size="sm" className="max-md:min-h-11" aria-label={`Use ${t.name}`} onClick={() => setUsing(t)}>
                    Use
                  </Button>
                  <Button size="sm" variant="ghost" className="max-md:min-h-11" aria-label={`Delete ${t.name}`} onClick={() => setDeleting(t)}>
                    Delete
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          Close
        </Button>
      </DialogFooter>
      {using && (
        <UseDialog
          template={using}
          onClose={() => setUsing(null)}
          onCreated={(a) => {
            for (const key of ['repo-allocations', 'repo-workload', 'repo-alloc-testers']) {
              void queryClient.invalidateQueries({ queryKey: [key] })
            }
            setUsing(null)
            onCreated(a)
          }}
        />
      )}
      <ConfirmDialog
        open={deleting !== null}
        title="Delete this template?"
        description="Allocations already made from it are not affected."
        confirmLabel="Delete template"
        destructive
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
        onClose={() => setDeleting(null)}
      />
    </Dialog>
  )
}

function UseDialog({
  template,
  onClose,
  onCreated,
}: {
  template: AllocationTemplate
  onClose: () => void
  onCreated: (a: AllocationDetail) => void
}) {
  const { show } = useToast()
  const [name, setName] = useState('')
  const [projectId, setProjectId] = useState(template.body.project_id ?? '')
  const [start, setStart] = useState('')
  const [due, setDue] = useState('')
  const [skipDuplicates, setSkipDuplicates] = useState(false)
  const projects = useQuery({ queryKey: ['alloc-projects'], queryFn: () => listProjects({ page_size: 100 }) })
  const run = useMutation({
    mutationFn: () =>
      runAllocationTemplate(template.id, {
        name,
        project_id: projectId || null,
        start_date: start || null,
        due_date: due || null,
        ...(skipDuplicates ? { duplicates: 'skip' as const } : {}),
      }),
    onSuccess: (data) => {
      show('success', `Allocated ${data.progress.total} test cases`)
      onCreated(data)
    },
  })
  const error = run.error instanceof ApiError ? run.error.message : null
  return (
    <Dialog open onClose={onClose} title={`Use “${template.name}”`}>
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          run.mutate()
        }}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="tpl-name">Allocation name</Label>
          <Input id="tpl-name" required minLength={3} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="tpl-project">Project</Label>
          <Select id="tpl-project" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
            <option value="">Choose a project…</option>
            {(projects.data?.items ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="tpl-start">Start date</Label>
            <Input id="tpl-start" type="date" value={start} onChange={(e) => setStart(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="tpl-due">Due date</Label>
            <Input id="tpl-due" type="date" value={due} min={start || undefined} onChange={(e) => setDue(e.target.value)} />
          </div>
        </div>
        {error && (
          <div role="alert" className="flex flex-col gap-1 text-xs text-[var(--destructive)]">
            <p>{error}</p>
            {error.includes('would duplicate open work') && (
              <label className="flex items-center gap-2 text-[var(--foreground)]">
                <input type="checkbox" className="size-4 accent-[var(--brand)]" checked={skipDuplicates} onChange={(e) => setSkipDuplicates(e.target.checked)} />
                Leave out what a tester already has open, and try again
              </label>
            )}
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={run.isPending || name.trim().length < 3 || projectId === ''}>
            {run.isPending ? 'Allocating…' : 'Allocate'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}
