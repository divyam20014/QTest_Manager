import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApprovedCasePicker, type PickedCase } from './ApprovedCasePicker'

const listTestCases = vi.fn()
vi.mock('@/api/testCases', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testCases')>()),
  listTestCases: (...a: unknown[]) => listTestCases(...a),
}))

const tc = (n: number, extra: Record<string, unknown> = {}) => ({
  id: `c${n}`,
  title: `Case ${n}`,
  status: 'approved',
  quarantined: false,
  quarantine_reason: null,
  ...extra,
})

function Harness({ exclude }: { exclude?: Set<string> }) {
  const [selected, setSelected] = useState<Map<string, PickedCase>>(new Map())
  return (
    <div>
      <ApprovedCasePicker projectId="p1" enabled selected={selected} onChange={setSelected} excludeIds={exclude} />
      <output aria-label="picked">{[...selected.keys()].join(',')}</output>
    </div>
  )
}

function setup(exclude?: Set<string>) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Harness exclude={exclude} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  listTestCases.mockReset().mockImplementation((_p: string, params: { search?: string; page?: number }) => {
    if (params.search === 'zebra') return Promise.resolve({ items: [tc(250, { title: 'Zebra crossing' })], total: 1 })
    const page = params.page ?? 1
    const items = Array.from({ length: page === 1 ? 100 : 20 }, (_, i) => tc((page - 1) * 100 + i + 1))
    return Promise.resolve({ items, total: 120 })
  })
})

describe('ApprovedCasePicker', () => {
  it('asks the server for approved cases only, one page at a time', async () => {
    setup()
    await screen.findByText('Case 1')
    expect(listTestCases).toHaveBeenCalledWith('p1', expect.objectContaining({ status: 'approved', page: 1, page_size: 100 }))
    expect(screen.getByText('Showing 100 of 120')).toBeInTheDocument()
  })

  it('loads the next page so cases beyond the first 100 can be picked', async () => {
    setup()
    await userEvent.click(await screen.findByRole('button', { name: 'Load more' }))
    expect(await screen.findByText('Case 101')).toBeInTheDocument()
    expect(screen.getByText('Showing 120 of 120')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
  })

  it('searches on the server and keeps what was already ticked', async () => {
    setup()
    await userEvent.click(await screen.findByRole('checkbox', { name: /Case 3$/ }))
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search test cases' }), 'zebra')
    await userEvent.click(await screen.findByRole('checkbox', { name: /Zebra crossing/ }, { timeout: 4000 }))
    expect(screen.getByLabelText('picked')).toHaveTextContent('c3,c250')
    expect(screen.getByText('2 selected')).toBeInTheDocument()
  })

  it('does not offer cases that are already in the run', async () => {
    setup(new Set(['c1']))
    await screen.findByText('Case 2')
    expect(screen.queryByText('Case 1')).not.toBeInTheDocument()
  })

  it('says so when nothing matches', async () => {
    listTestCases.mockResolvedValue({ items: [], total: 0 })
    setup()
    await waitFor(() => expect(screen.getByText(/No approved test cases/)).toBeInTheDocument())
  })
})
