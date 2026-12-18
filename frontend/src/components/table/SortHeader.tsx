import { ArrowDown, ArrowUp, ChevronsUpDown } from 'lucide-react'

import { cn } from '@/lib/utils'

export type SortState = 'ascending' | 'descending' | 'none'

/** Next-state label for assistive tech, e.g. "Sort by Name, ascending". */
export function sortLabel(label: string, state: SortState): string {
  return `Sort by ${label}${state === 'none' ? '' : `, ${state}`}`
}

/**
 * The one sortable column header (ADR-202). Pair it with `sort` on the
 * ResponsiveColumn, which puts `aria-sort` on the <th>: the button toggles, the
 * icon shows the current direction (an unsorted column shows the neutral arrows).
 */
export function SortHeader({
  label,
  state,
  onSort,
  className,
}: {
  label: string
  state: SortState
  onSort: () => void
  className?: string
}) {
  const Icon = state === 'ascending' ? ArrowUp : state === 'descending' ? ArrowDown : ChevronsUpDown
  return (
    <button
      type="button"
      onClick={onSort}
      aria-label={sortLabel(label, state)}
      className={cn(
        'inline-flex items-center gap-1 rounded-md hover:text-[var(--foreground)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]',
        state !== 'none' && 'text-[var(--foreground)]',
        className,
      )}
    >
      {label}
      <Icon aria-hidden="true" className={cn('size-3.5', state === 'none' && 'text-[var(--muted-foreground)]')} />
    </button>
  )
}
