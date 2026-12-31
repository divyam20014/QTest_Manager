// ADR-240: a new defect asks for what it needs, and keeps the optional fields out of the way.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { DefectCreatePage } from './DefectFormPage'

vi.mock('@/api/defects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/defects')>()),
  getDefectColumns: () => Promise.resolve(undefined),
}))
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: { user_id: 'u1', role: 'admin', permissions: ['defect.create', 'defect.assign'] } }),
}))

function open(path = '/defects/new?projectId=p1') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [
      { path: '/defects/new', element: <DefectCreatePage /> },
      { path: '*', element: <p>Elsewhere</p> },
    ],
    { initialEntries: [path] },
  )
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const more = () => screen.getByRole('button', { name: /More details/ })

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal('fetch', () => Promise.reject(new Error('offline')))
})

describe('New Defect form', () => {
  it('shows every required field and keeps More details closed', () => {
    open()
    for (const id of ['title', 'description', 'expected', 'actual', 'severity', 'priority']) {
      const field = document.getElementById(`df-${id}`)
      expect(field, id).not.toBeNull()
      expect(field!.closest('[hidden]'), id).toBeNull()
    }
    expect(more()).toHaveAttribute('aria-expanded', 'false')
  })

  it('goes to the first field that needs fixing', async () => {
    open()
    await userEvent.click(screen.getByRole('button', { name: 'Create defect' }))
    await waitFor(() => expect(document.activeElement).toHaveAttribute('aria-invalid', 'true'))
    expect(document.activeElement).toHaveAttribute('id', 'df-title')
    // Nothing required is hidden, so the optional part stays closed.
    expect(more()).toHaveAttribute('aria-expanded', 'false')
  })
})
