import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { listFieldOptions } from '@/api/fieldCustomization'
import { changeTaskStatus, updateTask, type Task, type TaskStatus } from '@/api/tasks'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { FormField } from '@/components/ui/form-field'
import { Select } from '@/components/ui/select'
import { runLimited, summarizeOutcomes, type BulkItemOutcome } from '@/lib/bulkActions'
import { useToast } from '@/lib/toast'

// ADR-186: the Tasks bulk action bar. Status, assignee and priority call the existing per-task
// endpoints three at a time (ADR-105), so every rule of a single change (workflow, dependencies,
// access rules) applies to each task; a failure is reported by task and stays selected. There is
// deliberately no bulk delete.

type Kind = 'status' | 'assign' | 'priority'

const DIALOG_TITLE: Record<Kind, string> = {
  status: 'Change status',
  assign: 'Assign selected tasks',
  priority: 'Change priority',
}

export function TaskBulkBar({
  selected,
  statuses,
  members,
  canManage,
  canTransition,
  onClear,
  onFinished,
}: {
  selected: Map<string, Pick<Task, 'title' | 'is_requirements_home'>>
  statuses: TaskStatus[]
  /** null when the viewer cannot list the project's members (Assign is then hidden). */
  members: { user_id: string; name: string }[] | null
  canManage: boolean
  canTransition: boolean
  onClear: () => void
  /** Called with the ids that failed so they stay selected for a retry. */
  onFinished: (failedIds: string[]) => void
}) {
  const [kind, setKind] = useState<Kind | null>(null)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const { show } = useToast()
  const priorityQuery = useQuery({
    queryKey: ['field-options', 'task_priority'],
    queryFn: () => listFieldOptions('task_priority'),
    enabled: canManage,
  })
  const ids = [...selected.keys()]
  // The "Unassigned requirements" task is fixed: it cannot be edited in bulk.
  const editable = ids.filter((id) => !selected.get(id)?.is_requirements_home)

  function open(next: Kind) {
    setValue('')
    setKind(next)
  }

  function finish(outcomes: BulkItemOutcome[], verb: string) {
    const { message, failed } = summarizeOutcomes(outcomes, verb)
    show(failed > 0 ? 'error' : 'success', message)
    setKind(null)
    onFinished(outcomes.filter((o) => !o.ok).map((o) => o.id))
  }

  async function apply() {
    if (!kind) return
    setBusy(true)
    try {
      if (kind === 'status') finish(await runLimited(ids, (id) => changeTaskStatus(id, value)), 'updated')
      else if (kind === 'assign')
        finish(await runLimited(editable, (id) => updateTask(id, { assignee_id: value === '' ? null : value })), 'assigned')
      else finish(await runLimited(editable, (id) => updateTask(id, { priority: value })), 'updated')
    } finally {
      setBusy(false)
    }
  }

  const btn = 'max-md:min-h-11'
  const count = kind === 'status' ? ids.length : editable.length
  const valid = kind === 'assign' ? true : value !== ''

  return (
    <>
      <div
        role="region"
        aria-label="Bulk actions"
        className="fixed inset-x-0 bottom-[calc(4rem+env(safe-area-inset-bottom))] z-30 flex flex-wrap items-center gap-2 border-t border-[var(--border)] bg-[var(--background)] px-4 py-2 shadow-lg md:sticky md:inset-x-auto md:bottom-4 md:rounded-[var(--radius-card)] md:border"
      >
        <span role="status" aria-live="polite" className="mr-auto text-sm font-medium">
          {ids.length} selected
        </span>
        {canTransition && (
          <Button variant="outline" size="sm" className={btn} onClick={() => open('status')}>
            Change status
          </Button>
        )}
        {canManage && members && (
          <Button variant="outline" size="sm" className={btn} onClick={() => open('assign')}>
            Assign
          </Button>
        )}
        {canManage && (
          <Button variant="outline" size="sm" className={btn} onClick={() => open('priority')}>
            Change priority
          </Button>
        )}
        <Button variant="ghost" size="sm" className={btn} onClick={onClear}>
          Clear
        </Button>
      </div>

      <Dialog open={kind !== null} onClose={() => !busy && setKind(null)} title={kind ? DIALOG_TITLE[kind] : ''}>
        <div className="flex flex-col gap-4 text-sm">
          <p className="text-[var(--muted-foreground)]">
            Applies to {count} selected task{count === 1 ? '' : 's'}. Each change follows the same rules as changing a
            task by hand; tasks that cannot be changed are reported afterwards and stay selected.
          </p>
          {kind === 'status' && (
            <FormField id="bulk-task-status" label="Status" required>
              {(field) => (
                <Select {...field} value={value} onChange={(e) => setValue(e.target.value)}>
                  <option value="">Choose…</option>
                  {statuses.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.label}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          )}
          {kind === 'assign' && (
            <FormField id="bulk-task-assignee" label="Assignee">
              {(field) => (
                <Select {...field} value={value} onChange={(e) => setValue(e.target.value)}>
                  <option value="">Unassigned</option>
                  {(members ?? []).map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.name}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          )}
          {kind === 'priority' && (
            <FormField id="bulk-task-priority" label="Priority" required>
              {(field) => (
                <Select {...field} value={value} onChange={(e) => setValue(e.target.value)}>
                  <option value="">Choose…</option>
                  {(priorityQuery.data ?? []).map((p) => (
                    <option key={p.code} value={p.code}>
                      {p.label}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          )}
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setKind(null)} disabled={busy}>
              Cancel
            </Button>
            <Button size="sm" onClick={apply} disabled={!valid || busy}>
              {busy ? 'Applying…' : 'Apply'}
            </Button>
          </DialogFooter>
        </div>
      </Dialog>
    </>
  )
}
