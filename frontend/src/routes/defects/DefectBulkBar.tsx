import { useState } from 'react'

import { updateDefect } from '@/api/defects'
import type { User } from '@/api/users'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { FormField } from '@/components/ui/form-field'
import { Select } from '@/components/ui/select'
import { runLimited, summarizeOutcomes, type BulkItemOutcome } from '@/lib/bulkActions'
import { useToast } from '@/lib/toast'

// ADR-186: the Defects bulk action bar. Assignee, severity and priority call the single-defect
// update three at a time (ADR-105), so each defect's own rules (permissions, locks, access rules)
// apply; failures are reported and stay selected. Status changes stay one at a time because they
// ask for a resolution or a note. There is deliberately no bulk delete.

type Kind = 'assign' | 'severity' | 'priority'
type Option = { code: string; label: string }

const TITLE: Record<Kind, string> = {
  assign: 'Assign selected defects',
  severity: 'Change severity',
  priority: 'Change priority',
}

export function DefectBulkBar({
  selected,
  severities,
  priorities,
  users,
  canEdit,
  canAssign,
  onClear,
  onFinished,
}: {
  /** id -> label (the Defect ID or title). */
  selected: Map<string, string>
  severities: Option[]
  priorities: Option[]
  /** null when the viewer cannot list users (Assign is then hidden). */
  users: User[] | null
  canEdit: boolean
  canAssign: boolean
  onClear: () => void
  /** Called with the ids that failed so they stay selected for a retry. */
  onFinished: (failedIds: string[]) => void
}) {
  const [kind, setKind] = useState<Kind | null>(null)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const { show } = useToast()
  const ids = [...selected.keys()]

  function open(next: Kind) {
    setValue('')
    setKind(next)
  }

  function finish(outcomes: BulkItemOutcome[]) {
    const { message, failed } = summarizeOutcomes(outcomes, 'updated')
    show(failed > 0 ? 'error' : 'success', message)
    setKind(null)
    onFinished(outcomes.filter((o) => !o.ok).map((o) => o.id))
  }

  async function apply() {
    if (!kind) return
    setBusy(true)
    try {
      const body =
        kind === 'assign'
          ? { assigned_to: value === '' ? null : value }
          : kind === 'severity'
            ? { severity: value }
            : { priority: value }
      finish(await runLimited(ids, (id) => updateDefect(id, body)))
    } finally {
      setBusy(false)
    }
  }

  const btn = 'max-md:min-h-11'
  const options = kind === 'severity' ? severities : priorities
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
        {canAssign && users && (
          <Button variant="outline" size="sm" className={btn} onClick={() => open('assign')}>
            Assign
          </Button>
        )}
        {canEdit && (
          <Button variant="outline" size="sm" className={btn} onClick={() => open('severity')}>
            Change severity
          </Button>
        )}
        {canEdit && (
          <Button variant="outline" size="sm" className={btn} onClick={() => open('priority')}>
            Change priority
          </Button>
        )}
        <Button variant="ghost" size="sm" className={btn} onClick={onClear}>
          Clear
        </Button>
      </div>

      <Dialog open={kind !== null} onClose={() => !busy && setKind(null)} title={kind ? TITLE[kind] : ''}>
        <div className="flex flex-col gap-4 text-sm">
          <p className="text-[var(--muted-foreground)]">
            Applies to {ids.length} selected defect{ids.length === 1 ? '' : 's'}. Each change is audited; defects you
            cannot change are reported afterwards and stay selected.
          </p>
          {kind === 'assign' ? (
            <FormField id="bulk-defect-assignee" label="Assignee">
              {(field) => (
                <Select {...field} value={value} onChange={(e) => setValue(e.target.value)}>
                  <option value="">Unassigned</option>
                  {(users ?? [])
                    .filter((u) => u.is_active)
                    .map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name}
                      </option>
                    ))}
                </Select>
              )}
            </FormField>
          ) : kind ? (
            <FormField id="bulk-defect-value" label={kind === 'severity' ? 'Severity' : 'Priority'} required>
              {(field) => (
                <Select {...field} value={value} onChange={(e) => setValue(e.target.value)}>
                  <option value="">Choose…</option>
                  {options.map((o) => (
                    <option key={o.code} value={o.code}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          ) : null}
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
