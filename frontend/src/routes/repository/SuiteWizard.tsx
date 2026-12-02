import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { createSuite, listCollections, type SuiteDetail } from '@/api/repositoryAllocation'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'

import { SelectedCaseList, SuiteCasePicker, type Member } from './SuiteCasePicker'

type Step = 'details' | 'cases' | 'review' | 'done'
const STEPS: { key: Exclude<Step, 'done'>; label: string }[] = [
  { key: 'details', label: 'Details' },
  { key: 'cases', label: 'Test cases' },
  { key: 'review', label: 'Review' },
]

/** Create a suite in steps: describe it, add and order its test cases, review, then (optionally)
 * allocate it to a project straight away. */
export function SuiteWizard({
  onClose,
  onAllocate,
}: {
  onClose: () => void
  /** Open the allocation wizard for the suite that was just created. */
  onAllocate: (suite: SuiteDetail) => void
}) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show } = useToast()
  const canAllocate = hasPermission(user, 'allocation.create')

  const [step, setStep] = useState<Step>('details')
  const [name, setName] = useState('')
  const [collection, setCollection] = useState('')
  const [description, setDescription] = useState('')
  const [members, setMembers] = useState<Member[]>([])
  const [note, setNote] = useState('')
  const [created, setCreated] = useState<SuiteDetail | null>(null)

  const collections = useQuery({ queryKey: ['repo-suite-collections'], queryFn: listCollections })
  const create = useMutation({
    mutationFn: () =>
      createSuite({
        name: name.trim(),
        description: description.trim() || null,
        collection: collection.trim() || null,
        test_case_ids: members.map((m) => m.id),
        note: note.trim() || null,
      }),
    onSuccess: (suite) => {
      for (const key of ['repo-suites', 'repo-suite-collections']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      show('success', 'Suite created')
      setCreated(suite)
      setStep('done')
    },
  })
  const error = create.error instanceof ApiError ? create.error.message : null

  const detailsOk = name.trim().length >= 3
  const notReady = members.filter((m) => m.problem)
  const ready = members.length - notReady.length

  return (
    <Dialog open onClose={onClose} title="New suite" className="max-w-3xl">
      <div className="flex flex-col gap-4 overflow-y-auto text-sm">
        <ol className="flex flex-wrap gap-2 text-xs" aria-label="Steps">
          {STEPS.map((s, i) => (
            <li key={s.key}>
              <Badge tone={step === s.key ? 'info' : step === 'done' || STEPS.findIndex((x) => x.key === step) > i ? 'positive' : 'neutral'}>
                {i + 1}. {s.label}
              </Badge>
            </li>
          ))}
        </ol>

        {step === 'details' && (
          <div className="grid gap-3 md:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="suite-name">Name</Label>
              <Input id="suite-name" required minLength={3} maxLength={120} autoFocus value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="suite-coll">Collection (optional)</Label>
              <Input id="suite-coll" maxLength={80} list="suite-collections" value={collection} onChange={(e) => setCollection(e.target.value)} />
              <datalist id="suite-collections">
                {(collections.data ?? [])
                  .filter((c) => c.name)
                  .map((c) => (
                    <option key={c.name} value={c.name as string} />
                  ))}
              </datalist>
            </div>
            <div className="flex flex-col gap-1.5 md:col-span-2">
              <Label htmlFor="suite-desc">Description (optional)</Label>
              <Textarea id="suite-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
            </div>
            <p className="text-xs text-[var(--muted-foreground)] md:col-span-2">
              A suite is a named, ordered set of repository test cases you run together. Every change to its test cases is kept as a new version.
            </p>
          </div>
        )}

        {step === 'cases' && (
          <div className="flex flex-col gap-3">
            <SuiteCasePicker members={members} onChange={setMembers} />
            <section aria-labelledby="suite-cases-h" className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <h3 id="suite-cases-h" className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                  In this suite ({members.length})
                </h3>
                {members.length > 0 && (
                  <Button type="button" variant="ghost" size="sm" onClick={() => setMembers([])}>
                    Clear all
                  </Button>
                )}
              </div>
              <SelectedCaseList members={members} onChange={setMembers} />
            </section>
          </div>
        )}

        {step === 'review' && (
          <div className="flex flex-col gap-3" aria-label="Suite summary">
            <dl className="grid gap-x-4 gap-y-1 md:grid-cols-[10rem_1fr]">
              <dt className="text-[var(--muted-foreground)]">Name</dt>
              <dd className="font-medium">{name.trim()}</dd>
              <dt className="text-[var(--muted-foreground)]">Collection</dt>
              <dd>{collection.trim() || '—'}</dd>
              <dt className="text-[var(--muted-foreground)]">Description</dt>
              <dd>{description.trim() || '—'}</dd>
              <dt className="text-[var(--muted-foreground)]">Test cases</dt>
              <dd>
                {members.length} ({ready} can be allocated now)
              </dd>
            </dl>
            {members.length === 0 && (
              <p className="text-xs text-[var(--status-warning)]">The suite has no test cases yet. You can add them later.</p>
            )}
            {notReady.length > 0 && (
              <p className="text-xs text-[var(--status-warning)]">
                {notReady.length} test case{notReady.length === 1 ? ' is' : 's are'} not approved yet and cannot be allocated until approved.
              </p>
            )}
            <SelectedCaseList members={members} onChange={setMembers} readOnly />
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="suite-note">Note for the version history (optional)</Label>
              <Input id="suite-note" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
          </div>
        )}

        {step === 'done' && created && (
          <div className="flex flex-col gap-2 py-2" role="status">
            <p className="text-base font-medium">“{created.name}” was created.</p>
            <p className="text-[var(--muted-foreground)]">
              {created.case_count} test case{created.case_count === 1 ? '' : 's'}, {created.allocatable_count} ready to allocate.
              {canAllocate
                ? ' Allocate it now to give it to a project and its testers, or do it later from the suite list.'
                : ''}
            </p>
            {canAllocate && created.allocatable_count === 0 && (
              <p className="text-xs text-[var(--status-warning)]">Nothing in this suite can be allocated yet; approve its test cases first.</p>
            )}
          </div>
        )}

        {error && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {error}
          </p>
        )}
      </div>
      <DialogFooter>
        {step === 'done' ? (
          <>
            <Button type="button" variant="outline" size="sm" onClick={onClose}>
              Done
            </Button>
            {canAllocate && created && created.allocatable_count > 0 && (
              <Button type="button" size="sm" onClick={() => onAllocate(created)}>
                Allocate this suite
              </Button>
            )}
          </>
        ) : (
          <>
            <Button type="button" variant="outline" size="sm" onClick={onClose}>
              Cancel
            </Button>
            {step !== 'details' && (
              <Button type="button" variant="outline" size="sm" onClick={() => setStep(step === 'review' ? 'cases' : 'details')}>
                Back
              </Button>
            )}
            {step === 'details' && (
              <Button type="button" size="sm" disabled={!detailsOk} onClick={() => setStep('cases')}>
                Next
              </Button>
            )}
            {step === 'cases' && (
              <Button type="button" size="sm" onClick={() => setStep('review')}>
                {members.length === 0 ? 'Skip for now' : 'Review'}
              </Button>
            )}
            {step === 'review' && (
              <Button type="button" size="sm" disabled={create.isPending} onClick={() => create.mutate()}>
                {create.isPending ? 'Creating…' : 'Create suite'}
              </Button>
            )}
          </>
        )}
      </DialogFooter>
    </Dialog>
  )
}
