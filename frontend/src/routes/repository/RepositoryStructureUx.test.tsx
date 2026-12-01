// The structure panel and the New repository test case dialog: long names, folding, filtering,
// section navigation and step order.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { Hierarchy } from '@/api/repository'
import { ToastProvider } from '@/lib/toast'

import { HierarchyPanel } from './HierarchyPanel'
import { RepoCaseDialog } from './RepoCaseDialog'

vi.setConfig({ testTimeout: 20_000 })

const LONG = 'Retail and commercial banking, cards, payments and settlement operations for the European region'
const LONG_MODULE = 'Cross-border card payment authorisation, clearing and settlement reconciliation'

const hierarchy: Hierarchy = {
  domains: [
    { id: 'd1', name: LONG, description: null, case_count: 4 },
    { id: 'd2', name: 'Insurance', description: null, case_count: 1 },
  ],
  products: [
    { id: 'p1', domain_id: 'd1', parent_id: null, name: 'Cards', description: null, case_count: 3 },
    { id: 'p2', domain_id: 'd1', parent_id: null, name: 'Loans', description: null, case_count: 1 },
    { id: 'p3', domain_id: 'd2', parent_id: null, name: 'Motor', description: null, case_count: 1 },
  ],
  modules: [
    { id: 'm1', product_id: 'p1', parent_id: null, name: LONG_MODULE, description: null, case_count: 2 },
    { id: 'm2', product_id: 'p1', parent_id: 'm1', name: 'Disputes', description: null, case_count: 1 },
    { id: 'm3', product_id: 'p3', parent_id: null, name: 'Claims', description: null, case_count: 1 },
  ],
  unclassified_count: 0,
}

function renderUi(ui: React.ReactElement) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <ToastProvider>{ui}</ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const panel = () =>
  renderUi(
    <HierarchyPanel hierarchy={hierarchy} scope={{ kind: 'all' }} onScope={() => {}} canCreate canEdit total={5} />,
  )

describe('HierarchyPanel', () => {
  it('keeps a long name inside its row: wrapped, with the full name as the tooltip', () => {
    panel()
    const nav = screen.getByRole('navigation', { name: 'Repository structure' })
    const name = within(nav).getByText(LONG)
    expect(name.className).toContain('line-clamp-2')
    expect(name.className).toContain('min-w-0')
    expect(name.closest('button')).toHaveAttribute('title', LONG)
    // the row's own buttons are named with a shortened name, so they stay readable
    expect(within(nav).getByRole('button', { name: /^Rename Retail and commercial banking.*…$/ })).toBeInTheDocument()
  })

  it('folds a level and folds everything with one button', async () => {
    const user = userEvent.setup()
    panel()
    expect(screen.getByText('Cards')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Collapse Retail and commercial/ }))
    expect(screen.queryByText('Cards')).not.toBeInTheDocument()
    expect(screen.getByText('Insurance')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Expand Retail and commercial/ }))
    expect(screen.getByText('Cards')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Collapse all' }))
    expect(screen.queryByText('Cards')).not.toBeInTheDocument()
    expect(screen.queryByText('Motor')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Expand all' }))
    expect(screen.getByText('Motor')).toBeInTheDocument()
  })

  it('finds a name deep in the structure and keeps the path to it', async () => {
    const user = userEvent.setup()
    panel()
    await user.click(screen.getByRole('button', { name: 'Collapse all' }))
    await user.type(screen.getByRole('searchbox', { name: 'Find in the structure' }), 'disputes')
    expect(screen.getByText('Disputes')).toBeInTheDocument() // the match
    expect(screen.getByText('Cards')).toBeInTheDocument() // its product
    expect(screen.getByText(LONG)).toBeInTheDocument() // its domain
    expect(screen.queryByText('Loans')).not.toBeInTheDocument()
    expect(screen.queryByText('Insurance')).not.toBeInTheDocument()
    await user.clear(screen.getByRole('searchbox', { name: 'Find in the structure' }))
    await user.type(screen.getByRole('searchbox', { name: 'Find in the structure' }), 'zzz')
    expect(screen.getByText(/Nothing in the structure matches/)).toBeInTheDocument()
  })

  it('counts the characters of a name being added', async () => {
    const user = userEvent.setup()
    panel()
    await user.click(screen.getByRole('button', { name: /Domain/ }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'Treasury')
    expect(within(dialog).getByText('8/120')).toBeInTheDocument()
  })
})

describe('New repository test case dialog', () => {
  const open = () =>
    renderUi(<RepoCaseDialog id={null} hierarchy={hierarchy} canEdit onClose={() => {}} />)

  it('says what a draft needs, marks the required fields and counts the title', async () => {
    const user = userEvent.setup()
    open()
    const dialog = screen.getByRole('dialog', { name: 'New repository test case' })
    expect(within(dialog).getByText(/are needed to save a draft/)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Title'), 'Reject a blocked card')
    expect(within(dialog).getByText('21/255')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Title')).toHaveFocus()
  })

  it('has a section navigation and shows the chosen location in full', async () => {
    const user = userEvent.setup()
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    open()
    const nav = screen.getByRole('navigation', { name: 'Sections of the form' })
    await user.click(within(nav).getByRole('button', { name: 'Steps' }))
    expect(scrolled).toHaveBeenCalled()
    expect(within(nav).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'Details',
      'Location',
      'Content',
      'Steps',
    ])

    await user.click(screen.getByRole('combobox', { name: 'Domain' }))
    await user.click(await screen.findByRole('option', { name: LONG }))
    await user.click(screen.getByRole('combobox', { name: 'Product' }))
    await user.click(await screen.findByRole('option', { name: 'Cards' }))
    const trail = screen.getByLabelText('Chosen location')
    expect(trail).toHaveTextContent(LONG)
    expect(trail).toHaveTextContent('Cards')
  })

  it('reorders steps', async () => {
    const user = userEvent.setup()
    open()
    await user.type(screen.getByLabelText('Action'), 'First action')
    await user.click(screen.getByRole('button', { name: 'Add step' }))
    const actions = screen.getAllByLabelText('Action')
    await user.type(actions[1], 'Second action')
    expect(screen.getByRole('button', { name: 'Move step 1 up' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Move step 2 down' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Move step 2 up' }))
    expect((screen.getAllByLabelText('Action')[0] as HTMLTextAreaElement).value).toBe('Second action')
    expect((screen.getAllByLabelText('Action')[1] as HTMLTextAreaElement).value).toBe('First action')
  })
})
