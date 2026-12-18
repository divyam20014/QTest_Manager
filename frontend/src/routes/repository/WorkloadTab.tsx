import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { listProjects } from '@/api/projects'
import { getWorkload, type WorkloadRow } from '@/api/repositoryAllocation'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { EmptyState } from '@/components/ui/empty-state'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'

/** Open, overdue and finished work per tester, for one project or all the projects you can see. */
export function WorkloadTab() {
  const [projectId, setProjectId] = useState('')
  const projects = useQuery({ queryKey: ['alloc-projects'], queryFn: () => listProjects({ page_size: 100 }) })
  const workload = useQuery({
    queryKey: ['repo-workload', projectId],
    queryFn: () => getWorkload(projectId || undefined),
  })
  const warnOver = workload.data?.warn_over ?? 40
  const rows = workload.data?.testers ?? []

  const columns: ResponsiveColumn<WorkloadRow>[] = [
    {
      key: 'name',
      header: 'Tester',
      card: 'title',
      cell: (r) => (
        <>
          <div className="font-medium">{r.name}</div>
          {r.projects.length > 0 && <div className="text-xs text-[var(--muted-foreground)]">{r.projects.join(', ')}</div>}
        </>
      ),
    },
    {
      key: 'open',
      header: 'Open',
      card: 'badge',
      cell: (r) => (
        <Badge tone={r.open_cases > warnOver ? 'critical' : r.open_cases === 0 ? 'neutral' : 'info'}>
          {r.open_cases}
          {r.open_cases > warnOver ? ' · heavy' : ''}
        </Badge>
      ),
    },
    { key: 'progress', header: 'In progress', cell: (r) => r.in_progress },
    {
      key: 'overdue',
      header: 'Overdue',
      cell: (r) => (r.overdue > 0 ? <span className="font-medium text-[var(--status-serious)]">{r.overdue}</span> : 0),
    },
    { key: 'week', header: 'Due in 7 days', cell: (r) => r.due_this_week },
    { key: 'done', header: 'Done in 30 days', cell: (r) => r.completed_30d },
    { key: 'allocs', header: 'Allocations', cell: (r) => r.allocations },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-end justify-between gap-x-4 gap-y-2">
      <p className="max-w-xl text-sm text-[var(--muted-foreground)]">
        Every assigned test case counts. More than {warnOver} open is flagged as a heavy load.
      </p>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="wl-project" className="md:sr-only">Project</Label>
        <Select id="wl-project" className="w-56" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
          <option value="">All projects I can see</option>
          {(projects.data?.items ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      </div>
      </div>
      <ResponsiveTable
        fill
        label="Tester workload"
        rows={rows}
        rowKey={(r) => r.user_id}
        columns={columns}
        stateCellClassName="px-4"
        state={
          workload.isLoading ? (
            <LoadingBlock label="Loading…" />
          ) : workload.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
              Could not load the workload.
            </p>
          ) : rows.length === 0 ? (
            <EmptyState title="No assigned work" description="Nobody has been given test cases to execute yet." />
          ) : undefined
        }
      />
    </div>
  )
}
