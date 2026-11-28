import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { listProjectMembers, getProject } from '@/api/projects'
import { createAllocation, deleteAllocation, getWorkload, listAllocations } from '@/api/resources'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ErrorState } from '@/components/ui/empty-state'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { DetailSkeleton } from '@/components/ui/skeleton'
import { useAuth } from '@/lib/auth'
import { formatHours, localToday } from '@/lib/planning'
import { loadStatus } from '@/lib/workload'
import { useToast } from '@/lib/toast'

/** ADR-158: who is planned to work on the project, and how that compares with the hours logged. */
export function ProjectResourcing({ projectId }: { projectId: string }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const project = useQuery({ queryKey: ['projects', projectId], queryFn: () => getProject(projectId) })
  const canManage = hasPermission(user, 'project.members.manage') && !project.data?.archived_at
  const [person, setPerson] = useState('')
  const [hours, setHours] = useState('')
  const [start, setStart] = useState(localToday())
  const [end, setEnd] = useState('')
  const [warnings, setWarnings] = useState<string[]>([])

  const workload = useQuery({ queryKey: ['workload', projectId], queryFn: () => getWorkload(projectId, localToday(), 8) })
  const allocations = useQuery({ queryKey: ['allocations', projectId], queryFn: () => listAllocations(projectId) })
  const members = useQuery({ queryKey: ['project-members', projectId], queryFn: () => listProjectMembers(projectId), enabled: canManage })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['workload', projectId] })
    void queryClient.invalidateQueries({ queryKey: ['allocations', projectId] })
  }

  const add = useMutation({
    mutationFn: () => createAllocation(projectId, { user_id: person, hours_per_week: Number(hours), start_date: start, end_date: end }),
    onSuccess: (made) => {
      setHours('')
      setWarnings(made.warnings.map((w) => `${w.week_start}: ${formatHours(w.allocated_hours)} allocated in all projects, capacity ${formatHours(w.capacity_hours)}`))
      refresh()
      showToast('success', 'Allocation saved')
    },
  })
  const remove = useMutation({
    mutationFn: (id: string) => deleteAllocation(id),
    onSuccess: refresh,
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not remove that allocation'),
  })
  const error = add.error instanceof ApiError ? add.error : null

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Workload, next 8 weeks</CardTitle>
          <p className="text-xs text-[var(--muted-foreground)]">
            Planned hours against logged hours, per person and week.
            {workload.data?.own_only && ' You see only your own row.'}
          </p>
        </CardHeader>
        <CardContent className="overflow-x-auto text-sm">
          {workload.isLoading ? (
            <DetailSkeleton />
          ) : workload.isError ? (
            <ErrorState message="Could not load the workload." error={workload.error} onRetry={() => workload.refetch()} />
          ) : workload.data?.rows.length === 0 ? (
            <p className="text-[var(--muted-foreground)]">Nothing planned or logged yet.</p>
          ) : (
            <table aria-label="Workload" className="w-full min-w-[40rem]">
              <thead>
                <tr>
                  <th scope="col" className="px-2 py-1 text-left text-xs font-medium text-[var(--muted-foreground)]">
                    Person
                  </th>
                  {workload.data?.week_starts.map((w) => (
                    <th key={w} scope="col" className="px-2 py-1 text-left text-xs font-medium text-[var(--muted-foreground)]">
                      Week of {w.slice(5)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {workload.data?.rows.map((row) => (
                  <tr key={row.user_id} className="border-t border-[var(--border)]">
                    <th scope="row" className="px-2 py-1 text-left font-medium">
                      {row.user_name}
                    </th>
                    {row.weeks.map((c) => {
                      const status = loadStatus(Number(c.allocated_hours), Number(c.logged_hours), Number(row.capacity_hours))
                      return (
                        <td key={c.week_start} className="px-2 py-1 tabular-nums">
                          {formatHours(c.logged_hours)} of {formatHours(c.allocated_hours)}
                          {status && <Badge tone="warning" className="ml-1">{status}</Badge>}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Allocations</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 text-sm">
          {(allocations.data ?? []).length === 0 && <p className="text-[var(--muted-foreground)]">No allocations yet.</p>}
          <ul aria-label="Allocations" className="flex flex-col gap-1">
            {allocations.data?.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{a.user_name}</span>
                <span className="tabular-nums">{formatHours(a.hours_per_week)} a week</span>
                <span className="text-[var(--muted-foreground)]">
                  {a.start_date} to {a.end_date}
                </span>
                {canManage && (
                  <Button variant="ghost" size="sm" aria-label={`Remove the allocation of ${a.user_name}`} onClick={() => remove.mutate(a.id)}>
                    Remove
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {warnings.length > 0 && (
            <div role="note" className="rounded-md bg-[var(--status-warning-bg)] px-3 py-2">
              <p>Saved, but this person is allocated more than their capacity:</p>
              <ul className="list-disc pl-5">
                {warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}
          {canManage && (
            <form
              className="flex flex-wrap items-end gap-2 border-t border-[var(--border)] pt-3"
              onSubmit={(e) => {
                e.preventDefault()
                add.mutate()
              }}
            >
              <FormField id="alloc-person" label="Person" error={error?.fields?.user_id}>
                {(f) => (
                  <Select {...f} value={person} onChange={(e) => setPerson(e.target.value)}>
                    <option value="">Choose…</option>
                    {(members.data ?? []).map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
              <FormField id="alloc-hours" label="Hours a week" error={error?.fields?.hours_per_week}>
                {(f) => <Input {...f} type="number" min={0.25} max={168} step={0.25} className="w-28" value={hours} onChange={(e) => setHours(e.target.value)} />}
              </FormField>
              <FormField id="alloc-start" label="From">
                {(f) => <Input {...f} type="date" value={start} onChange={(e) => setStart(e.target.value)} />}
              </FormField>
              <FormField id="alloc-end" label="To" error={error?.fields?.end_date}>
                {(f) => <Input {...f} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />}
              </FormField>
              <Button type="submit" size="sm" loading={add.isPending} disabled={!person || !Number(hours) || !start || !end}>
                Allocate
              </Button>
            </form>
          )}
          <FormError>{error && !error.fields ? error.message : null}</FormError>
        </CardContent>
      </Card>
    </div>
  )
}
