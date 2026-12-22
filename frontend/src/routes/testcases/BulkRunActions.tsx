import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { createTestRun, type RunType } from '@/api/execution'
import { listTestSuites, setTestSuiteCases } from '@/api/testSuites'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { testRunPath } from '@/lib/entityRoutes'
import { useToast } from '@/lib/toast'

import type { BulkSelectedCase } from './TestCaseBulkBar'

const RUN_TYPES: RunType[] = ['Regression', 'Sanity', 'Smoke']

interface DialogProps {
  open: boolean
  projectId: string
  selected: Map<string, BulkSelectedCase>
  onClose: () => void
  /** Called after the action worked, so the list can clear its selection. */
  onDone: () => void
}

/** Bundles the selected cases into a new run. Only approved cases can be run; the rest are named and left out. */
export function BulkRunDialog({ open, projectId, selected, onClose, onDone }: DialogProps) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { show } = useToast()
  const [name, setName] = useState('')
  const [runType, setRunType] = useState<RunType>('Regression')
  const [skipQuarantined, setSkipQuarantined] = useState(false)

  const approved = [...selected.entries()].filter(([, c]) => c.status === 'approved')
  const left = selected.size - approved.length
  const quarantined = approved.filter(([, c]) => c.quarantined).length

  const create = useMutation({
    mutationFn: () =>
      createTestRun(projectId, {
        name,
        run_type: runType,
        test_case_ids: approved.map(([id]) => id),
        exclude_quarantined: skipQuarantined && quarantined > 0,
      }),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ['test-runs'] })
      show('success', 'Test run created')
      onDone()
      navigate(testRunPath(run.project_id, run.id))
    },
  })
  const error = create.error instanceof ApiError ? create.error.message : null

  return (
    <Dialog open={open} onClose={onClose} title="Create test run from selection">
      <div className="flex flex-col gap-3 text-sm">
        <p>
          {approved.length} approved test case{approved.length === 1 ? '' : 's'} will be added to the run.
          {left > 0 &&
            ` ${left} selected case${left === 1 ? ' is' : 's are'} not approved and will be left out (only approved cases can be run).`}
        </p>
        <FormField id="bulk-run-name" label="Name" required>
          {(field) => <Input {...field} value={name} onChange={(e) => setName(e.target.value)} />}
        </FormField>
        <FormField id="bulk-run-type" label="Type">
          {(field) => (
            <Select {...field} value={runType} onChange={(e) => setRunType(e.target.value as RunType)}>
              {RUN_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        {quarantined > 0 && (
          <label className="flex items-center gap-2 max-md:min-h-11">
            <input type="checkbox" checked={skipQuarantined} onChange={(e) => setSkipQuarantined(e.target.checked)} />
            Skip quarantined cases ({quarantined} selected)
          </label>
        )}
        <FormError>{error}</FormError>
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button size="sm" disabled={!name.trim() || approved.length === 0 || create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? 'Creating…' : 'Create Test Run'}
          </Button>
        </DialogFooter>
      </div>
    </Dialog>
  )
}

/** Adds the selected cases to an existing suite. The suite keeps the cases it already has. */
export function BulkSuiteDialog({ open, projectId, selected, onClose, onDone }: DialogProps) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const [suiteId, setSuiteId] = useState('')
  const suitesQuery = useQuery({ queryKey: ['test-suites', projectId], queryFn: () => listTestSuites(projectId), enabled: open })
  const suites = suitesQuery.data ?? []
  const suite = suites.find((s) => s.id === suiteId)

  const add = useMutation({
    mutationFn: () => {
      const merged = [...new Set([...(suite?.test_case_ids ?? []), ...selected.keys()])]
      return setTestSuiteCases(suiteId, merged)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-suites'] })
      show('success', `${selected.size} test case${selected.size === 1 ? '' : 's'} added to ${suite?.name ?? 'the suite'}`)
      onDone()
    },
  })
  const error = add.error instanceof ApiError ? add.error.message : null

  return (
    <Dialog open={open} onClose={onClose} title="Add selection to a suite">
      <div className="flex flex-col gap-3 text-sm">
        <FormField id="bulk-suite" label="Suite" required>
          {(field) => (
            <Select {...field} value={suiteId} onChange={(e) => setSuiteId(e.target.value)}>
              <option value="">Choose…</option>
              {suites.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.test_case_ids.length})
                </option>
              ))}
            </Select>
          )}
        </FormField>
        {!suitesQuery.isLoading && suites.length === 0 && (
          <p className="text-xs text-[var(--muted-foreground)]">This project has no suites yet. Create one on the Test Suites tab.</p>
        )}
        <FormError>{error}</FormError>
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button size="sm" disabled={!suiteId || add.isPending} onClick={() => add.mutate()}>
            {add.isPending ? 'Adding…' : 'Add to suite'}
          </Button>
        </DialogFooter>
      </div>
    </Dialog>
  )
}
