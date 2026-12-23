import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import { HomeLanding } from '@/routes/HomeLanding'

let currentUser: MeResponse | null = null
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: currentUser }) }))

function user(role: string, permissions: string[] = []): MeResponse {
  return { user_id: 'u1', tenant_id: 't1', email: 'a@b.c', name: 'A', role, permissions }
}

function renderHome() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<HomeLanding home={<div>Dashboard page</div>} />} />
        <Route path="/my-work" element={<div>My Work page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('HomeLanding (2.5)', () => {
  beforeEach(() => {
    sessionStorage.clear()
    currentUser = null
  })

  it('sends a tester to My Work the first time they open the home page', () => {
    currentUser = user('tester')
    renderHome()
    expect(screen.getByText('My Work page')).toBeInTheDocument()
  })

  it('shows the Dashboard to a tester on later visits in the same session', () => {
    currentUser = user('tester')
    renderHome().unmount()
    renderHome()
    expect(screen.getByText('Dashboard page')).toBeInTheDocument()
  })

  it.each([
    ['manager', []],
    ['admin', []],
    ['Lead QA', ['project.view.all']],
  ])('keeps the Dashboard for %s', (role, perms) => {
    currentUser = user(role, perms)
    renderHome()
    expect(screen.getByText('Dashboard page')).toBeInTheDocument()
  })

  it('shows the Dashboard while the user is still loading', () => {
    renderHome()
    expect(screen.getByText('Dashboard page')).toBeInTheDocument()
  })
})
