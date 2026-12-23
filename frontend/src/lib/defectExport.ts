// The Defects list's Export menu (3.5): two formats by two field sets, and ticked rows narrow all four
// instead of adding two more items. "Shown columns" is what the list displays; "all fields" is the
// full 22-field standard (the file that round-trips through Import).
import { defectExportPath, type DefectListFilters } from '@/api/defects'
import type { ExportMenuItem } from '@/components/ui/ExportMenu'

export function defectExportItems(args: {
  filters: DefectListFilters
  sort?: string
  shownKeys: string[]
  selectedIds: string[]
}): ExportMenuItem[] {
  const { filters, sort, shownKeys, selectedIds } = args
  const picked = selectedIds.length > 0
  const suffix = picked ? ` (${selectedIds.length} selected)` : ''
  const scope = picked ? {} : filters
  const ids = picked ? selectedIds : undefined
  const item = (format: 'xlsx' | 'csv', name: string, columns?: string[]): ExportMenuItem => ({
    label: `${format === 'xlsx' ? 'Excel' : 'CSV'}: ${name}${suffix}`,
    path: defectExportPath(format, scope, { sort, columns, ids }),
    fallbackName: `defects_export.${format}`,
  })
  return [
    item('xlsx', 'all fields'),
    item('xlsx', 'shown columns', shownKeys),
    item('csv', 'all fields'),
    item('csv', 'shown columns', shownKeys),
  ]
}
