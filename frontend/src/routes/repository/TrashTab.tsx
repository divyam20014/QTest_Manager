import { LoadingBlock } from '@/components/ui/skeleton'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { listTrash, undeleteCase, type TrashItem } from '@/api/repository'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { useToast } from '@/lib/toast'
import { formatDay } from '@/lib/formatWhen'

/** ADR-186: deleted repository test cases, newest first, each with a Restore button. */
export function TrashTab() {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const trash = useQuery({ queryKey: ['repo-trash'], queryFn: () => listTrash() })
  const restore = useMutation({
    mutationFn: (id: string) => undeleteCase(id),
    onSuccess: (c) => {
      for (const key of ['repo-trash', 'repo-cases', 'repo-hierarchy', 'repo-analytics']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
      show('success', `Restored "${c.title}"`)
    },
    onError: (e) => show('error', e instanceof Error ? e.message : 'Could not restore the test case'),
  })
  const rows = trash.data?.items ?? []

  const columns: ResponsiveColumn<TrashItem>[] = [
    {
      key: 'title',
      header: 'Test case',
      card: 'title',
      cell: (r) => (
        <>
          <div className="font-medium">{r.title}</div>
          <div className="font-mono text-xs text-[var(--muted-foreground)]">{r.display_id}</div>
        </>
      ),
    },
    { key: 'module', header: 'Was in', cell: (r) => r.module?.name ?? 'Unclassified' },
    {
      key: 'by',
      header: 'Deleted',
      cell: (r) => `${r.deleted_by_name ?? 'someone'}, ${formatDay(r.deleted_at)}`,
    },
    {
      key: 'restore',
      header: '',
      card: 'none',
      cell: (r) => (
        <Button
          variant="outline"
          size="sm"
          className="max-md:min-h-11"
          disabled={restore.isPending}
          onClick={() => restore.mutate(r.id)}
          aria-label={`Restore ${r.title}`}
        >
          Restore
        </Button>
      ),
    },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <p className="shrink-0 text-sm text-[var(--muted-foreground)]">
        Deleted test cases stay here so they can be brought back. A case whose module was deleted since returns to
        Unclassified.
      </p>
      <ResponsiveTable
        label="Deleted test cases"
        rows={rows}
        rowKey={(r) => r.id}
        columns={columns}
        stateCellClassName="px-4"
        fill
        state={
          trash.isLoading ? (
            <LoadingBlock label="Loading…" />
          ) : trash.isError ? (
            <p role="alert" className="py-6 text-center text-sm text-[var(--status-serious)]">
              Could not load the deleted test cases.
            </p>
          ) : rows.length === 0 ? (
            <EmptyState title="Nothing deleted" description="Deleted test cases will appear here." />
          ) : undefined
        }
      />
    </div>
  )
}
