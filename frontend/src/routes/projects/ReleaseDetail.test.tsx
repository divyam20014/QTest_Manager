import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import type { ReleaseReadiness } from '@/api/releaseMgmt'
import { ToastProvider } from '@/lib/toast'

import { ReleaseDetail } from './ReleaseDetail'

let me: MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
}))

const getReleaseReadiness = vi.fn()
const getReleaseScope = vi.fn()
const signOffRelease = vi.fn()
vi.mock('@/api/releaseMgmt', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/releaseMgmt')>()),
  getReleaseReadiness: (...a: unknown[]) => getReleaseReadiness(...a),
  getReleaseScope: (...a: unknown[]) => getReleaseScope(...a),
  listSignOffs: () => Promise.resolve([]),
  signOffRelease: (...a: unknown[]) => signOffRelease(...a),
}))

function readiness(over: Partial<ReleaseReadiness> = {}): ReleaseReadiness {
  return {
    release_id: 'r1',
    release_name: 'Release 1.0',
    project_id: 'p1',
    status: 'In Progress',
    figures: {
      scope: { tasks: 4, requirements: 2, runs: 1, plans: 0, defects: 3, cases: 5 },
      tasks_done: 3,
      requirements_covered: 1,
      cases: { passed: 3, failed: 1, blocked: 0, not_run: 1, not_applicable: 0 },
      defects: { open_by_severity: { Critical: 1, Major: 1 }, open_total: 2, open_critical: 1, awaiting_verification: 1, deferred: 0 },
    },
    checklist: [{ id: 'c1', position: 1, text: 'Release notes', done: false, done_at: null, done_by: null, done_by_name: null }],
    checklist_open: 1,
    last_sign_off: null,
    can_sign_off: true,
    ...over,
  }
}

function setup(permissions = ['planning.manage']) {
  me = { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role: 'qa_lead', permissions }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/projects/p1/releases/r1']}>
          <Routes>
            <Route path="/projects/:projectId/releases/:releaseId" element={<ReleaseDetail />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  getReleaseReadiness.mockReset().mockResolvedValue(readiness())
  getReleaseScope.mockReset().mockResolvedValue({ kind: 'defects', total: 1, items: [{ id: 'd1', display_id: 'BUG_000001', title: 'Crash on save', status: 'Open' }] })
  signOffRelease.mockReset().mockResolvedValue({})
})

describe('ReleaseDetail', () => {
  it('shows the figures for this release only and opens the records behind a number', async () => {
    setup()
    expect(await screen.findByRole('button', { name: /Work items: 3 of 4 done/ })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Defects: 2 open of 3/ }))
    const list = await screen.findByRole('list', { name: 'Defects in this release' })
    expect(within(list).getByRole('link', { name: 'Crash on save' })).toHaveAttribute('href', '/projects/p1/defects/d1')
    expect(getReleaseScope).toHaveBeenCalledWith('r1', 'defects')
  })

  it('shows defects waiting for a retest and parked ones next to the open count, and says how defects are counted', async () => {
    setup()
    const tile = await screen.findByRole('button', { name: /Defects: 2 open of 3/ })
    expect(tile).toHaveTextContent('1 awaiting verification')
    expect(tile).not.toHaveTextContent(/deferred/i)
    expect(screen.getByRole('note', { name: /How defects are counted/i })).toHaveTextContent(/runs and tasks/i)
  })

  it('asks for a reason before signing with things open, then sends it', async () => {
    setup()
    await userEvent.click(await screen.findByRole('button', { name: 'Sign off' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('1 checklist item is not done; 1 critical defect is open')
    const sign = within(dialog).getByRole('button', { name: 'Sign off' })
    expect(sign).toBeDisabled()

    await userEvent.type(within(dialog).getByLabelText(/Reason for signing off anyway/), 'Workaround agreed')
    await userEvent.click(sign)

    await waitFor(() => expect(signOffRelease).toHaveBeenCalledWith('r1', { note: null, override_reason: 'Workaround agreed' }))
  })

  it('offers no sign-off without the permission, and says when the scope changed', async () => {
    getReleaseReadiness.mockResolvedValue(
      readiness({
        can_sign_off: false,
        last_sign_off: { id: 's', signed_by: 'x', signed_by_name: 'Sam', signed_at: '2026-11-01T00:00:00Z', note: null, override_reason: null, scope_changed_since: true, snapshot: {} as never },
      }),
    )
    setup()
    expect(await screen.findByText(/has changed since it was signed off/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sign off' })).not.toBeInTheDocument()
  })

  it('lets only those who plan edit the checklist', async () => {
    setup(['report.view'])
    expect(await screen.findByLabelText('Checklist')).toBeInTheDocument()
    expect(screen.getByRole('checkbox')).toBeDisabled()
    expect(screen.queryByLabelText('New checklist item')).not.toBeInTheDocument()
  })
})
