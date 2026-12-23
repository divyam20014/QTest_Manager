import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { UserMenu } from './UserMenu'

vi.mock('@/components/AIAssistantPanel', () => ({ AIAssistantPanel: () => null }))
vi.mock('@/components/ThemeToggle', () => ({ AppearanceDialog: () => null }))

function setup(onShortcuts?: () => void) {
  render(
    <MemoryRouter>
      <UserMenu name="Ada" role="tester" onLogout={() => {}} onShortcuts={onShortcuts} />
    </MemoryRouter>,
  )
}

describe('account menu: keyboard shortcuts (2.2)', () => {
  it('has a visible Keyboard shortcuts item that opens the help', async () => {
    const onShortcuts = vi.fn()
    setup(onShortcuts)
    await userEvent.click(screen.getByRole('button', { name: /account menu/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Keyboard shortcuts' }))
    expect(onShortcuts).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Keyboard shortcuts' })).toBeNull() // menu closed
  })

  it('leaves the item out where nothing can open the help', async () => {
    setup()
    await userEvent.click(screen.getByRole('button', { name: /account menu/i }))
    expect(screen.queryByRole('button', { name: 'Keyboard shortcuts' })).toBeNull()
  })
})
