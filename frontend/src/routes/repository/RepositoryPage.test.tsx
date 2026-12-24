// 3.8: the ten Test Library tabs are three groups (Library, Plan, Govern).
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { RepositoryPage } from './RepositoryPage'

let permissions: string[] = []
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'custom', permissions } }),
}))
vi.mock('./OverviewTab', () => ({ OverviewTab: () => <p>Overview content</p> }))
vi.mock('./MyRepositoryTab', () => ({ MyRepositoryTab: () => <p>My Library content</p> }))
vi.mock('./SuitesTab', () => ({ SuitesTab: () => <p>Suites content</p> }))
vi.mock('./ApprovalsTab', () => ({ ApprovalsTab: () => <p>Approvals content</p> }))
vi.mock('./AllocationsTab', () => ({ AllocationsTab: () => <p>Allocation content</p> }))
vi.mock('./WorkloadTab', () => ({ WorkloadTab: () => <p>Workload content</p> }))
vi.mock('./GlobalLibraryTab', () => ({ GlobalLibraryTab: () => <p>Global content</p> }))
vi.mock('./TrashTab', () => ({ TrashTab: () => <p>Trash content</p> }))
vi.mock('./ImportExportTab', () => ({ ImportExportTab: () => <p>Import content</p> }))
vi.mock('./SettingsTab', () => ({ SettingsTab: () => <p>Settings content</p> }))

const EVERYTHING = [
  'repository.view',
  'repository.edit',
  'repository.global.view',
  'repository.settings.manage',
  'repository.import',
  'repository.export',
  'allocation.view',
]

function page(path = '/repository') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <RepositoryPage />
    </MemoryRouter>,
  )
}

const names = (label?: string) =>
  screen
    .getAllByRole('tab')
    .map((t) => t.textContent)
    .filter((t) => !label || t === label)

beforeEach(() => {
  permissions = EVERYTHING
})

describe('RepositoryPage tab groups', () => {
  it('opens on Library and shows only that group\'s tabs under the three group tabs', () => {
    page()
    expect(names()).toEqual([
      'Library',
      'Plan',
      'Govern',
      'Overview',
      'My Library',
      'Test Suites',
      'Global Library',
      'Trash',
    ])
    expect(screen.getByText('Overview content')).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Allocation' })).toBeNull()
  })

  it('opens the first tab of a group when the group is chosen', async () => {
    page()
    await userEvent.click(screen.getByRole('tab', { name: 'Plan' }))
    expect(screen.getByRole('tab', { name: 'Allocation' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tab', { name: 'Workload' })).toBeInTheDocument()
    expect(screen.getByText('Allocation content')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('tab', { name: 'Govern' }))
    expect(screen.getByText('Approvals content')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Import / Export' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Settings' })).toBeInTheDocument()
  })

  it('keeps old links working: ?tab=approvals opens Govern with Approvals selected', () => {
    page('/repository?tab=approvals')
    expect(screen.getByRole('tab', { name: 'Govern' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tab', { name: 'Approvals' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('Approvals content')).toBeInTheDocument()
  })

  it('shows no group strip when the person has a single group', () => {
    permissions = ['repository.global.view']
    page()
    expect(screen.getByRole('tab', { name: 'Global Library' })).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Library' })).toBeNull()
    expect(screen.queryByRole('tab', { name: 'Govern' })).toBeNull()
  })
})
