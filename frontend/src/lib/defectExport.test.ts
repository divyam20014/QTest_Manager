import { describe, expect, it } from 'vitest'

import type { ExportMenuItem } from '@/components/ui/ExportMenu'
import { defectExportItems } from './defectExport'

// Every defect export item is a file (it has a path); the type also allows a plain action.
const pathOf = (item: ExportMenuItem): string => ('path' in item ? item.path : '')

const base = { filters: { status: ['New'] }, sort: '-display_id', shownKeys: ['display_id', 'title'] }

describe('defect export menu', () => {
  it('offers two formats by two field sets, named for what they hold', () => {
    const items = defectExportItems({ ...base, selectedIds: [] })
    expect(items.map((i) => i.label)).toEqual([
      'Excel: all fields',
      'Excel: shown columns',
      'CSV: all fields',
      'CSV: shown columns',
    ])
    expect(pathOf(items[0])).toContain('/defects/export.xlsx')
    expect(pathOf(items[0])).toContain('status=New')
    expect(pathOf(items[0])).not.toContain('columns=')
    expect(pathOf(items[1])).toContain('columns=display_id%2Ctitle')
    expect(pathOf(items[2])).toContain('/defects/export.csv')
  })

  it('with rows ticked, the same four items cover just those rows', () => {
    const items = defectExportItems({ ...base, selectedIds: ['a', 'b'] })
    expect(items).toHaveLength(4)
    expect(items.map((i) => i.label)).toEqual([
      'Excel: all fields (2 selected)',
      'Excel: shown columns (2 selected)',
      'CSV: all fields (2 selected)',
      'CSV: shown columns (2 selected)',
    ])
    for (const item of items) {
      expect(pathOf(item)).toContain('ids=a%2Cb')
      // The ticked rows replace the filters.
      expect(pathOf(item)).not.toContain('status=New')
    }
  })
})
