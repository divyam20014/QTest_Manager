import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { CreateFromListDialog, type ListChoice } from './CreateFromListDialog'

const CASES: ListChoice[] = [
  { id: 'a', label: 'Verify settlement', detail: 'TC_000001' },
  { id: 'b', label: 'Reject duplicate claim', detail: 'TC_000002' },
]

function setup(over: Partial<Parameters<typeof CreateFromListDialog>[0]> = {}) {
  const onCreate = vi.fn().mockResolvedValue(undefined)
  const onClose = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <CreateFromListDialog
        open
        title="New test suite"
        description="About suites."
        nameLabel="Suite name"
        namePlaceholder="e.g. Regression"
        noun="test cases"
        choices={CASES}
        loadError={null}
        onRetry={() => undefined}
        submitLabel="Create suite"
        onCreate={onCreate}
        onClose={onClose}
        {...over}
      />
    </QueryClientProvider>,
  )
  return { onCreate, onClose }
}

describe('CreateFromListDialog', () => {
  it('needs a name and a choice, then creates and closes; a search does not lose what is ticked', async () => {
    const { onCreate, onClose } = setup()
    const submit = screen.getByRole('button', { name: 'Create suite' })
    expect(submit).toBeDisabled()
    await userEvent.type(screen.getByRole('textbox', { name: /Suite name/ }), ' Smoke ')
    await userEvent.click(screen.getByRole('checkbox', { name: /Verify settlement/ }))
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search test cases' }), 'tc_000002')
    expect(screen.queryByRole('checkbox', { name: /Verify settlement/ })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox', { name: /Reject duplicate/ }))
    expect(screen.getByText('(2 chosen)')).toBeInTheDocument()
    await userEvent.click(submit)
    expect(onCreate).toHaveBeenCalledWith('Smoke', ['a', 'b'])
    expect(onClose).toHaveBeenCalled()
  })

  it('stays open with the entries when saving fails', async () => {
    const { onClose } = setup({ onCreate: vi.fn().mockRejectedValue(new Error('down')) })
    await userEvent.type(screen.getByRole('textbox', { name: /Suite name/ }), 'Smoke')
    await userEvent.click(screen.getByRole('checkbox', { name: /Verify settlement/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Create suite' }))
    expect(await screen.findByText(/Could not save/)).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: /Suite name/ })).toHaveValue('Smoke')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('says so when there is nothing to choose from', () => {
    setup({ choices: [] })
    expect(screen.getByText('This project has no test cases yet')).toBeInTheDocument()
  })
})
