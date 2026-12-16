import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ResponsiveTable, type ResponsiveColumn } from './ResponsiveTable'

let mobile = false
vi.mock('@/lib/useMediaQuery', () => ({ useIsMobile: () => mobile }))

type Row = { id: string; name: string }
const rows: Row[] = [
  { id: 'a', name: 'Alpha' },
  { id: 'b', name: 'Bravo' },
]
const columns: ResponsiveColumn<Row>[] = [{ key: 'name', header: 'Name', cell: (r) => r.name }]

function renderTable(openId: string | null) {
  render(
    <ResponsiveTable
      label="Things"
      rows={rows}
      rowKey={(r) => r.id}
      columns={columns}
      rowDetail={(r) => (r.id === openId ? <p>Details of {r.name}</p> : null)}
    />,
  )
}

describe('ResponsiveTable rowDetail', () => {
  beforeEach(() => {
    mobile = false
  })

  it('adds a full-width row under the open row on a desktop', () => {
    renderTable('a')
    const bodyRows = screen.getAllByRole('row').slice(1)
    expect(bodyRows.map((r) => r.textContent)).toEqual(['Alpha', 'Details of Alpha', 'Bravo'])
  })

  it('adds no row while everything is collapsed', () => {
    renderTable(null)
    expect(screen.getAllByRole('row')).toHaveLength(3)
  })

  it('shows the detail inside that row’s card on a phone', () => {
    mobile = true
    renderTable('b')
    const cards = screen.getAllByRole('listitem')
    expect(cards).toHaveLength(2)
    expect(cards[0]).not.toHaveTextContent('Details of')
    expect(cards[1]).toHaveTextContent('Details of Bravo')
  })
})
