import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'

import { ApiError } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { useReportDirty } from '@/components/ui/dirtyForm'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'

export interface ListChoice {
  id: string
  label: string
  /** Shown after the label, and searched too (an ID, a run type). */
  detail?: string | null
}

interface CreateFromListProps {
  title: string
  description: string
  nameLabel: string
  namePlaceholder: string
  /** What is picked, in the plural: "test cases". */
  noun: string
  choices: ListChoice[] | undefined
  /** Why the choices could not be loaded, and how to try again. */
  loadError: unknown
  onRetry: () => void
  submitLabel: string
  onCreate: (name: string, ids: string[]) => Promise<unknown>
  onClose: () => void
}

/** ADR-240: a name and a searchable pick list, in a dialog. Creates a test suite (from cases) or a test plan (from runs). */
export function CreateFromListDialog({ open, ...props }: CreateFromListProps & { open: boolean }) {
  return (
    <Dialog open={open} onClose={props.onClose} title={props.title} className="max-w-xl">
      {open && <CreateFromListForm {...props} />}
    </Dialog>
  )
}

function CreateFromListForm({
  description,
  nameLabel,
  namePlaceholder,
  noun,
  choices,
  loadError,
  onRetry,
  submitLabel,
  onCreate,
  onClose,
}: CreateFromListProps) {
  const [name, setName] = useState('')
  const [search, setSearch] = useState('')
  const [picked, setPicked] = useState<string[]>([])
  useReportDirty(name.trim() !== '' || picked.length > 0)
  const create = useMutation({ mutationFn: () => onCreate(name.trim(), picked), onSuccess: onClose })
  const term = search.trim().toLowerCase()
  const shown = (choices ?? []).filter((c) => !term || `${c.label} ${c.detail ?? ''}`.toLowerCase().includes(term))

  return (
    <form
      className="flex flex-col gap-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault()
        create.mutate()
      }}
    >
      <p className="text-xs text-[var(--muted-foreground)]">{description}</p>
      <FormField id="create-name" label={nameLabel} required>
        {(f) => <Input {...f} autoFocus placeholder={namePlaceholder} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1.5 text-sm font-medium">
          Choose {noun}{' '}
          <span className="font-normal text-[var(--muted-foreground)]" aria-live="polite">
            ({picked.length} chosen)
          </span>
        </legend>
        {loadError ? (
          <ErrorState error={loadError} onRetry={onRetry} />
        ) : !choices ? (
          <p role="status" className="text-[var(--muted-foreground)]">
            Loading {noun}…
          </p>
        ) : choices.length === 0 ? (
          <EmptyState title={`This project has no ${noun} yet`} description={`Add ${noun} first, then come back here.`} />
        ) : (
          <>
            <Input type="search" aria-label={`Search ${noun}`} placeholder={`Search ${noun}…`} value={search} onChange={(e) => setSearch(e.target.value)} />
            <ul className="max-h-64 overflow-y-auto rounded-[var(--radius-card)] border border-[var(--border)] p-2" aria-label={`Available ${noun}`}>
              {shown.length === 0 && <li className="py-1 text-[var(--muted-foreground)]">Nothing matches.</li>}
              {shown.map((c) => (
                <li key={c.id}>
                  <label className="flex min-h-8 items-center gap-2 max-md:min-h-11">
                    <input
                      type="checkbox"
                      className="shrink-0"
                      checked={picked.includes(c.id)}
                      onChange={(e) => setPicked((prev) => (e.target.checked ? [...prev, c.id] : prev.filter((id) => id !== c.id)))}
                    />
                    <span className="min-w-0 break-words">
                      {c.label} {c.detail && <span className="text-xs text-[var(--muted-foreground)]">{c.detail}</span>}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </>
        )}
      </fieldset>
      <FormError>
        {create.isError ? (create.error instanceof ApiError ? create.error.message : 'Could not save. Your entries are still here; try again.') : null}
      </FormError>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" loading={create.isPending} disabled={!name.trim() || picked.length === 0}>
          {submitLabel}
        </Button>
      </DialogFooter>
    </form>
  )
}
