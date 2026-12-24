import type { SortState } from '@/components/table/SortHeader'

/**
 * 4.4: the sort a click on a column header asks for, for a list whose sort is one string (`title`
 * ascending, `-title` descending): a new column starts ascending, the same column flips. `same` lets
 * two keys count as one column (the Defects list shows `created_at` under the `date_reported` header).
 */
export function nextSort(
  current: string,
  key: string,
  same: (currentKey: string, key: string) => boolean = (a, b) => a === b,
): string {
  const currentKey = current.replace(/^-/, '')
  if (!same(currentKey, key)) return key
  return current.startsWith('-') ? key : `-${key}`
}

/** How a column header shows the current sort. */
export function sortStateOf(
  current: string,
  key: string,
  same: (currentKey: string, key: string) => boolean = (a, b) => a === b,
): SortState {
  if (!same(current.replace(/^-/, ''), key)) return 'none'
  return current.startsWith('-') ? 'descending' : 'ascending'
}
