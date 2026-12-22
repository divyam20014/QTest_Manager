import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'

import { useProjectAccess } from './useProjectAccess'

let me: MeResponse | null
const getProject = vi.fn()

vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: me }) }))
vi.mock('@/api/projects', () => ({ getProject: (...a: unknown[]) => getProject(...a) }))

function user(role: string, permissions: string[]): MeResponse {
  return { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role, permissions }
}

function run(projectId: string | undefined) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
  return renderHook(() => useProjectAccess(projectId), { wrapper })
}

beforeEach(() => {
  getProject.mockReset()
})

describe('useProjectAccess', () => {
  it('uses what the project says the person may do there, not their organization role', async () => {
    me = user('tester', ['testcase.view'])
    getProject.mockResolvedValue({ my_access: { tier: 'manager', permissions: ['project.edit', 'testrun.finish'] } })
    const { result } = run('p1')

    await waitFor(() => expect(result.current.isManager).toBe(true))
    expect(result.current.can('project.edit')).toBe(true)
    expect(result.current.can('testcase.view')).toBe(false) // not in force on this project
  })

  it('takes manager buttons away from a manager who is only a tester on this project', async () => {
    me = user('manager', ['project.edit', 'project.view.all'])
    getProject.mockResolvedValue({ my_access: { tier: 'tester', permissions: ['testcase.view'] } })
    const { result } = run('p1')

    await waitFor(() => expect(result.current.isManager).toBe(false))
    expect(result.current.can('project.edit')).toBe(false)
  })

  it('falls back to the organization role until the project has loaded, and with no project', () => {
    me = user('manager', ['project.edit', 'project.view.all'])
    getProject.mockReturnValue(new Promise(() => {}))
    const loading = run('p1')
    expect(loading.result.current.isManager).toBe(true)
    expect(loading.result.current.can('project.edit')).toBe(true)

    const none = run(undefined)
    expect(none.result.current.can('project.edit')).toBe(true)
    expect(getProject).toHaveBeenCalledTimes(1) // no project, no request
  })
})
