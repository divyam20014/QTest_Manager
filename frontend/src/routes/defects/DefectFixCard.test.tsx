import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Defect } from '@/api/defects'
import { ToastProvider } from '@/lib/toast'

import { DefectFixCard } from './DefectFixCard'

const updateDefect = vi.fn()
vi.mock('@/api/defects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/defects')>()),
  updateDefect: (...a: unknown[]) => updateDefect(...a),
}))
vi.mock('@/api/testAssets', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testAssets')>()),
  listBuilds: () => Promise.resolve([{ id: 'b1', name: 'build-7', release_id: null }]),
  listReleases: () => Promise.resolve([{ id: 'r1', name: 'Release 1.0' }]),
}))

const defect = {
  id: 'd1',
  project_id: 'p1',
  row_version: 4,
  target_release_id: 'r1',
  target_release_name: 'Release 1.0',
  fixed_in_build_id: null,
  fixed_in_build_name: null,
  fixed_in_release_id: null,
  fixed_in_release_name: null,
} as unknown as Defect

function setup(canEdit: boolean) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <DefectFixCard defect={defect} canEdit={canEdit} />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => updateDefect.mockReset().mockResolvedValue({}))

describe('DefectFixCard', () => {
  it('shows what is recorded and what is not', () => {
    setup(false)
    expect(screen.getByText('Release 1.0')).toBeInTheDocument()
    expect(screen.getAllByText('Not recorded')).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
  })

  it('saves against the version it was read at', async () => {
    setup(true)
    await userEvent.click(screen.getByRole('button', { name: 'Edit' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(updateDefect).toHaveBeenCalledWith('d1', {
        target_release_id: 'r1',
        fixed_in_build_id: null,
        fixed_in_release_id: null,
        expected_version: 4,
      }),
    )
  })
})
