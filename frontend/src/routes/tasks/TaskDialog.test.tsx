import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import type { MeResponse } from '@/api/auth'
import { ToastProvider } from '@/lib/toast'

import { TaskDialog } from './TaskDialog'

const me: MeResponse = {
  user_id: 'u1',
  tenant_id: 't1',
  email: 'a@b.c',
  name: 'A',
  role: 'manager',
  permissions: ['task.manage', 'task.transition'],
}
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
}))

const createTask = vi.fn()
vi.mock('@/api/tasks', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/tasks')>()),
  createTask: (...a: unknown[]) => createTask(...a),
  listTaskStatuses: () => Promise.resolve([]),
}))
vi.mock('@/api/fieldCustomization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/fieldCustomization')>()),
  listFieldOptions: () => Promise.resolve([{ code: 'Medium', label: 'Medium' }]),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  listProjectMembers: () => Promise.resolve([{ user_id: 'u2', name: 'Bo', role: 'tester' }]),
}))
vi.mock('@/api/planning', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/planning')>()),
  listMilestones: () => Promise.resolve([]),
}))
vi.mock('@/api/testAssets', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/testAssets')>()),
  listReleases: () => Promise.resolve([]),
}))
vi.mock('@/components/TaskPicker', () => ({ TaskPicker: () => <div>parent picker</div> }))

function open(props: Partial<React.ComponentProps<typeof TaskDialog>> = {}) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <TaskDialog projectId="p1" open onClose={() => {}} {...props} />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  createTask.mockReset().mockResolvedValue({ id: 't1' })
})

describe('New task: four fields, the rest under More details', () => {
  it('shows Title, Description, Assignee and Due date, and hides the others', async () => {
    open()
    expect(await screen.findByLabelText(/Title/)).toBeInTheDocument()
    expect(screen.getByLabelText('Description')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Assignee' })).toBeInTheDocument()
    expect(screen.getByLabelText('Due date')).toBeInTheDocument()
    for (const name of ['Priority', 'Type', 'Release', 'Milestone']) {
      expect(screen.queryByRole('combobox', { name })).toBeNull()
    }
    for (const name of ['Estimate (hours)', 'Start date']) expect(screen.getByLabelText(name)).not.toBeVisible()
    expect(screen.getByText('parent picker')).not.toBeVisible()
    const more = screen.getByRole('button', { name: /More details/ })
    expect(more).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(more)
    expect(more).toHaveAttribute('aria-expanded', 'true')
    for (const name of ['Priority', 'Type']) expect(screen.getByRole('combobox', { name })).toBeInTheDocument()
    for (const name of ['Estimate (hours)', 'Start date']) expect(screen.getByLabelText(name)).toBeVisible()
    expect(screen.getByText('parent picker')).toBeInTheDocument()
  })

  it('creates a task from a title alone, with the default priority and type', async () => {
    open()
    await userEvent.type(await screen.findByLabelText(/Title/), 'Write the intake form')
    await userEvent.click(screen.getByRole('button', { name: /^Create/ }))
    await waitFor(() => expect(createTask).toHaveBeenCalled())
    expect(createTask).toHaveBeenCalledWith('p1', expect.objectContaining({ title: 'Write the intake form', priority: 'Medium' }))
  })

  it('opens More details for a sub-task, so its parent is visible', async () => {
    open({ parentId: 'parent-1' })
    expect(await screen.findByRole('button', { name: /More details/ })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('parent picker')).toBeInTheDocument()
  })

  it('opens More details when the server names a field inside it', async () => {
    createTask.mockRejectedValue(new ApiError('Invalid', 'validation_error', 422, { estimate_hours: 'Must be a number' }))
    open()
    await userEvent.type(await screen.findByLabelText(/Title/), 'Write the intake form')
    await userEvent.click(screen.getByRole('button', { name: /^Create/ }))
    expect(await screen.findByText('Must be a number')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /More details/ })).toHaveAttribute('aria-expanded', 'true')
  })
})
