// ADR-186: the Defects bulk bar applies one change to each selected defect and keeps failures selected.
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { User } from '@/api/users'
import { ToastProvider } from '@/lib/toast'

import { DefectBulkBar } from './DefectBulkBar'

vi.setConfig({ testTimeout: 20_000 })

const updateDefect = vi.fn()
vi.mock('@/api/defects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/defects')>()),
  updateDefect: (...a: unknown[]) => updateDefect(...a),
}))

const users = [{ id: 'u1', name: 'Ana', is_active: true }] as User[]
const severities = [
  { code: 'Minor', label: 'Minor' },
  { code: 'Major', label: 'Major' },
]

function renderBar(over: Partial<React.ComponentProps<typeof DefectBulkBar>> = {}) {
  const onFinished = vi.fn()
  render(
    <ToastProvider>
      <DefectBulkBar
        selected={
          new Map([
            ['d1', 'BUG_000001'],
            ['d2', 'BUG_000002'],
          ])
        }
        severities={severities}
        priorities={[{ code: 'High', label: 'High' }]}
        users={users}
        canEdit
        canAssign
        onClear={() => undefined}
        onFinished={onFinished}
        {...over}
      />
    </ToastProvider>,
  )
  return onFinished
}

beforeEach(() => updateDefect.mockReset())

describe('DefectBulkBar', () => {
  it('changes the severity of each selected defect and reports the failures', async () => {
    const user = userEvent.setup()
    updateDefect.mockImplementation((id: string) => (id === 'd2' ? Promise.reject(new Error('Locked')) : Promise.resolve({})))
    const onFinished = renderBar()
    expect(screen.getByText('2 selected')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Change severity' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('combobox'))
    await user.click(await screen.findByRole('option', { name: 'Major' }))
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(['d2']))
    expect(updateDefect).toHaveBeenCalledWith('d1', { severity: 'Major' })
    expect(updateDefect).toHaveBeenCalledWith('d2', { severity: 'Major' })
  })

  it('shows only the actions the person may use', () => {
    renderBar({ canEdit: false, users: null })
    expect(screen.queryByRole('button', { name: 'Assign' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Change severity' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Clear' })).toBeInTheDocument()
  })
})
