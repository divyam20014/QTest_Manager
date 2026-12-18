import { useQuery } from '@tanstack/react-query'

import { listMetrics } from '@/api/deliveryReports'
import { ErrorState } from '@/components/ui/empty-state'
import { PageHeader } from '@/components/ui/PageHeader'
import { Skeleton } from '@/components/ui/skeleton'

/** ADR-159: every figure the reports show is defined once, here. */
export function Metrics() {
  const q = useQuery({ queryKey: ['metrics'], queryFn: listMetrics })
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Metric definitions" description="How each figure on the dashboards and reports is worked out." />
      {q.isLoading && <Skeleton className="h-40 w-full" />}
      {q.isError && <ErrorState message="Couldn't load the definitions" onRetry={() => void q.refetch()} />}
      {q.data && (
        <dl className="flex flex-col gap-3">
          {q.data.map((m) => (
            <div key={m.key} id={m.key} className="rounded-[var(--radius-card)] border border-[var(--border)] p-3">
              <dt className="font-medium">{m.name}</dt>
              <dd className="mt-1 text-sm">{m.formula}</dd>
              <dd className="mt-1 text-xs text-[var(--muted-foreground)]">Shown in: {m.shown_in}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}
