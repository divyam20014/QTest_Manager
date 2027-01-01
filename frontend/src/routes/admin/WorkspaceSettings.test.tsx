import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { WorkspaceConfig } from '@/api/workspace'
import { ToastProvider } from '@/lib/toast'

import { WorkspaceSettings } from './WorkspaceSettings'

const getWorkspaceConfig = vi.fn()
const putWorkspaceConfig = vi.fn()
vi.mock('@/api/workspace', () => ({
  getWorkspaceConfig: () => getWorkspaceConfig(),
  putWorkspaceConfig: (...args: unknown[]) => putWorkspaceConfig(...args),
}))

const DEFAULTS: WorkspaceConfig = {
  sidebar: { order: [], hidden: [] },
  project_tabs: { order: [], hidden: [] },
  view_modes: {},
  sidebar_layout: 'single',
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <WorkspaceSettings />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const rows = (name: string) =>
  within(screen.getByRole('list', { name }))
    .getAllByRole('listitem')
    .map((li) => li.getAttribute('data-testid'))

beforeEach(() => {
  getWorkspaceConfig.mockReset()
  putWorkspaceConfig.mockReset()
  getWorkspaceConfig.mockResolvedValue(DEFAULTS)
  putWorkspaceConfig.mockImplementation((c: WorkspaceConfig) => Promise.resolve(c))
})

describe('WorkspaceSettings', () => {
  it('shows a loading state, then the defaults with nothing to save or reset', async () => {
    setup()
    expect(document.querySelector('[aria-busy="true"]')).not.toBeNull()
    expect(await screen.findByRole('heading', { name: 'Navigation & layout' })).toBeInTheDocument()
    expect(await screen.findByRole('list', { name: 'Sidebar entry order' })).toBeInTheDocument()
    expect(rows('Sidebar entry order')[0]).toBe('nav-row-home')
    expect(rows('Sidebar entry order')).toHaveLength(10)
    expect(rows('Project tab order')).toHaveLength(8)
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Reset to defaults' })).toBeDisabled()
  })

  it('shows an error state with a retry when the defaults cannot be loaded', async () => {
    getWorkspaceConfig.mockRejectedValueOnce(new Error('boom'))
    const user = userEvent.setup()
    setup()
    expect(await screen.findByText(/Could not load the workspace defaults/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /retry|try again/i }))
    expect(await screen.findByRole('list', { name: 'Sidebar entry order' })).toBeInTheDocument()
  })

  it('offers no way to hide core sidebar entries or core project tabs', async () => {
    setup()
    await screen.findByRole('list', { name: 'Sidebar entry order' })
    const inList = (name: string) => within(screen.getByRole('list', { name }))
    for (const label of ['Dashboard', 'Projects', 'My Work', 'Admin']) {
      expect(screen.queryByRole('checkbox', { name: `Show ${label}` })).toBeNull()
    }
    for (const label of ['Overview', 'Test Cases', 'Test Runs', 'Defects', 'Reports', 'Settings']) {
      expect(inList('Project tab order').queryByRole('checkbox', { name: `Show ${label}` })).toBeNull()
    }
    // The sidebar entries of the same names may be hidden.
    for (const label of ['Test Cases', 'Test Runs', 'Defects', 'Reports']) {
      expect(inList('Sidebar entry order').getByRole('checkbox', { name: `Show ${label}` })).toBeChecked()
    }
    for (const label of ['Work items', 'Releases', 'Team']) {
      expect(screen.getByRole('checkbox', { name: `Show ${label}` })).toBeChecked()
    }
    // The list view cannot be switched off: it has no control at all.
    expect(screen.getAllByText('List (always on)')).toHaveLength(3)
    expect(screen.queryByRole('checkbox', { name: /^List view/ })).toBeNull()
  })

  it('saves sidebar order and hidden entries, project tabs and list views in one PUT', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByRole('list', { name: 'Sidebar entry order' })
    // Defects is both a sidebar entry and a (core) project tab: pick the sidebar's.
    const sidebar = () => within(screen.getByRole('list', { name: 'Sidebar entry order' }))
    await user.click(sidebar().getByRole('button', { name: 'Move Defects up' }))
    expect(rows('Sidebar entry order').slice(6, 8)).toEqual(['nav-row-defects', 'nav-row-test-runs'])
    expect(sidebar().getByRole('button', { name: 'Move Defects up' })).toHaveFocus()
    expect(screen.getByRole('status')).toHaveTextContent('Defects moved to position 7 of 10')
    await user.click(sidebar().getByRole('checkbox', { name: 'Show Reports' }))
    await user.click(screen.getByRole('checkbox', { name: 'Show Releases' }))
    await user.click(screen.getByRole('checkbox', { name: 'Calendar view for Test runs' }))
    await user.click(screen.getByRole('checkbox', { name: 'Board view for Defects' }))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(putWorkspaceConfig).toHaveBeenCalledTimes(1))
    const body = putWorkspaceConfig.mock.calls[0][0] as WorkspaceConfig
    expect(body.sidebar.hidden).toEqual(['reports'])
    expect(body.sidebar.order.slice(0, 8)).toEqual([
      'home',
      'my-work',
      'ai',
      'projects',
      'test-cases',
      'repository',
      'defects',
      'test-runs',
    ])
    expect(body.project_tabs).toEqual({ order: [], hidden: ['planning'] })
    expect(body.view_modes).toEqual({ defects: ['list'], test_runs: ['list', 'board'] })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled())
  })

  it('works from the keyboard', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByRole('list', { name: 'Sidebar entry order' })
    const sidebar = within(screen.getByRole('list', { name: 'Sidebar entry order' }))
    sidebar.getByRole('button', { name: 'Move Reports up' }).focus()
    await user.keyboard('{Enter}')
    expect(rows('Sidebar entry order').slice(7, 9)).toEqual(['nav-row-reports', 'nav-row-defects'])
    expect(sidebar.getByRole('button', { name: 'Move Reports up' })).toHaveFocus()
  })

  it('shows a saved config and resets to the defaults after confirming', async () => {
    getWorkspaceConfig.mockResolvedValue({
      sidebar: { order: ['defects'], hidden: ['reports'] },
      project_tabs: { order: [], hidden: ['team'] },
      view_modes: { test_runs: ['list'] },
    })
    const user = userEvent.setup()
    setup()
    // The list can appear before the saved config is applied, so wait for the saved order.
    await waitFor(() => expect(rows('Sidebar entry order')[0]).toBe('nav-row-defects'))
    expect(within(screen.getByRole('list', { name: 'Sidebar entry order' })).getByRole('checkbox', { name: 'Show Reports' })).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'Show Team' })).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'Calendar view for Test runs' })).not.toBeChecked()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Reset to defaults' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reset to defaults' }))
    await waitFor(() => expect(putWorkspaceConfig).toHaveBeenCalledWith(DEFAULTS))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reset to defaults' })).toBeDisabled())
  })

  it('shows the server message when saving is refused', async () => {
    putWorkspaceConfig.mockRejectedValueOnce(new ApiError('These sidebar entries cannot be hidden: home', 'validation_error', 422))
    const user = userEvent.setup()
    setup()
    await screen.findByRole('list', { name: 'Sidebar entry order' })
    await user.click(screen.getByRole('checkbox', { name: 'Show Defects' }))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText(/cannot be hidden/)).toBeInTheDocument()
  })
})

describe('WorkspaceSettings sidebar layout (2.6)', () => {
  it('offers the three layouts with Single sidebar selected, and nothing to save at first', async () => {
    setup()
    const group = await screen.findByRole('radiogroup', { name: 'Sidebar layout' })
    expect(within(group).getByRole('radio', { name: /Single sidebar/ })).toBeChecked()
    expect(within(group).getByRole('radio', { name: /By area/ })).not.toBeChecked()
    expect(within(group).getByRole('radio', { name: /By lifecycle/ })).not.toBeChecked()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
  })

  it('names the Plan tab as the chosen layout does', async () => {
    const user = userEvent.setup()
    setup()
    expect(await screen.findByRole('checkbox', { name: 'Show Releases' })).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: /By area/ }))
    expect(screen.getByRole('checkbox', { name: 'Show Plan' })).toBeInTheDocument()
    expect(screen.queryByRole('checkbox', { name: 'Show Releases' })).toBeNull()
  })

  it('saves the lifecycle layout', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(await screen.findByRole('radio', { name: /By lifecycle/ }))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() =>
      expect(putWorkspaceConfig).toHaveBeenCalledWith(expect.objectContaining({ sidebar_layout: 'lifecycle' })),
    )
  })

  it('saves By area', async () => {
    const user = userEvent.setup()
    setup()
    await user.click(await screen.findByRole('radio', { name: /By area/ }))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() =>
      expect(putWorkspaceConfig).toHaveBeenCalledWith(expect.objectContaining({ sidebar_layout: 'areas' })),
    )
  })

  it('shows a stored lifecycle layout as selected and lets Reset bring back the single sidebar', async () => {
    getWorkspaceConfig.mockResolvedValue({ ...DEFAULTS, sidebar_layout: 'lifecycle' })
    const user = userEvent.setup()
    setup()
    expect(await screen.findByRole('radio', { name: /By lifecycle/ })).toBeChecked()
    await user.click(screen.getByRole('button', { name: 'Reset to defaults' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reset to defaults' }))
    await waitFor(() =>
      expect(putWorkspaceConfig).toHaveBeenCalledWith(expect.objectContaining({ sidebar_layout: 'single' })),
    )
  })
})
