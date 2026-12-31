import type { QueryClient } from '@tanstack/react-query'

import type { Defect, DefectPage } from '@/api/defects'

/**
 * Puts a defect the server just returned from a save into the cached copies the screens read.
 *
 * A save raises `row_version`. Until the refetch lands, a screen that still holds the old version
 * would send it with the next change, and the server would refuse the user's own second change as
 * someone else's (409). Call this before invalidating, so the next change carries the new version.
 */
export function storeDefect(queryClient: QueryClient, saved: Defect): void {
  // Only over a copy that is there: a screen that has none loads its own.
  queryClient.setQueryData<Defect>(['defects', 'detail', saved.id], (old) => (old ? { ...old, ...saved } : old))
  for (const key of ['page', 'board']) {
    queryClient.setQueriesData<DefectPage>({ queryKey: ['defects', key] }, (old) =>
      old?.items.some((d) => d.id === saved.id) ? { ...old, items: old.items.map((d) => (d.id === saved.id ? { ...d, ...saved } : d)) } : old,
    )
  }
}
