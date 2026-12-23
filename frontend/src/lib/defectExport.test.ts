import { describe, expect, it } from 'vitest'

import { defectExportItems } from './defectExport'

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
    expect(items[0].path).toContain('/defects/export.xlsx')
    expect(items[0].path).toContain('status=New')
    expect(items[0].path).not.toContain('columns=')
    expect(items[1].path).toContain('columns=display_id%2Ctitle')
    expect(items[2].path).toContain('/defects/export.csv')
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
      expect(item.path).toContain('ids=a%2Cb')
      // The ticked rows replace the filters.
      expect(item.path).not.toContain('status=New')
    }
  })
})
