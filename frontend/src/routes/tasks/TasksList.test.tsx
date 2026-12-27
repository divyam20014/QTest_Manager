import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { MeResponse } from '@/api/auth'
import type { Task } from '@/api/tasks'
import { ToastProvider } from '@/lib/toast'

import { TasksList } from './TasksList'

let me: MeResponse
vi.mock('@/lib/auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/auth')>()),
  useAuth: () => ({ user: me }),
  useCurrentUserId: () => me.user_id,
}))

const getProjectTaskTree = vi.fn()
const listTasks = vi.fn()
const changeTaskStatus = vi.fn()
const updateTask = vi.fn()
vi.mock('@/api/tasks', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/tasks')>()),
  getProjectTaskTree: (...a: unknown[]) => getProjectTaskTree(...a),
  listTasks: (...a: unknown[]) => listTasks(...a),
  changeTaskStatus: (...a: unknown[]) => changeTaskStatus(...a),
  updateTask: (...a: unknown[]) => updateTask(...a),
  listTaskStatuses: () =>
    Promise.resolve([
      { id: 's1', code: 'todo', label: 'To Do', category: 'todo', color: '#64748b', sort_order: 0, is_default: true, task_count: 0 },
    ]),
  getTask: () => Promise.reject(new Error('not used')),
}))
vi.mock('@/api/projects', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/projects')>()),
  getProject: () => Promise.resolve({ id: 'p1', name: 'Apex' }),
  listProjectMembers: () => Promise.resolve([]),
}))

vi.mock('./Backlog', () => ({ Backlog: () => <p>Backlog view</p> }))
vi.mock('./Sprints', () => ({ Sprints: () => <p>Sprints view</p> }))
vi.mock('./RequirementsView', () => ({ RequirementsView: () => <p>Requirements view</p> }))

function task(id: string, title: string, parent: string | null, depth: number, over: Partial<Task> = {}): Task {
  return {
    id,
    project_id: 'p1',
    parent_task_id: parent,
    depth,
    display_id: `TASK_00000${id}`,
    title,
    description: null,
    status: { id: 's1', code: 'todo', label: 'To Do', category: 'todo', color: '#64748b' },
    priority: 'Medium',
    assignee_id: null,
    assignee_name: null,
    release_id: null,
    start_date: null,
    due_date: null,
    completed_at: null,
    is_overdue: false,
    created_by: 'u',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    sub_task_count: 0,
    sub_tasks_done: 0,
    requirement_count: 0,
    defect_count: 0,
    test_case_count: 0,
    is_requirements_home: false,
    ...over,
  }
}

const TREE = [
  task('1', 'Checkout flow', null, 0, { sub_task_count: 2, sub_tasks_done: 1 }),
  task('2', 'Payment form', '1', 1, { is_overdue: true, due_date: '2026-01-02' }),
  task('3', 'Receipt email', '1', 1),
  task('4', 'Search', null, 0),
]

function user(permissions: string[]): MeResponse {
  return { user_id: 'u', tenant_id: 't', email: 'u@example.com', name: 'U', role: 'manager', permissions }
}

function setup(path = '/projects/p1/tasks') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/projects/:projectId/tasks" element={<TasksList />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const titles = () =>
  within(screen.getByRole('table', { name: 'Work items' }))
    .getAllByRole('row')
    .slice(1)
    .map((r) => r.textContent ?? '')

beforeEach(() => {
  me = user(['task.manage', 'task.transition'])
  getProjectTaskTree.mockReset()
  listTasks.mockReset()
  changeTaskStatus.mockReset()
  updateTask.mockReset()
  getProjectTaskTree.mockResolvedValue({ items: TREE, total: TREE.length })
  listTasks.mockResolvedValue({ items: [TREE[3]], total: 1 })
})

describe('TasksList', () => {
  it('shows the hierarchy with sub-tasks under their parent, progress and an overdue flag', async () => {
    setup()
    expect(await screen.findByText('Receipt email')).toBeInTheDocument()
    const rows = titles()
    expect(rows[0]).toContain('Checkout flow')
    expect(rows[0]).toContain('1 of 2')
    expect(rows[1]).toContain('Payment form')
    expect(rows[1]).toContain('Overdue')
    expect(rows[2]).toContain('Receipt email')
    expect(rows[3]).toContain('Search')
    expect(listTasks).not.toHaveBeenCalled()
  })

  it('collapses and expands the sub-tasks of a task', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByText('Payment form')
    await user.click(screen.getByRole('button', { name: 'Collapse sub-tasks of Checkout flow' }))
    expect(screen.queryByText('Payment form')).toBeNull()
    expect(titles().some((row) => row.includes('Search'))).toBe(true)
    await user.click(screen.getByRole('button', { name: 'Expand sub-tasks of Checkout flow' }))
    expect(screen.getByText('Payment form')).toBeInTheDocument()
  })

  it('switches to a flat server-filtered list when searching', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByText('Payment form')
    await user.type(screen.getByLabelText('Search'), 'search')
    await waitFor(() => expect(listTasks).toHaveBeenCalled())
    expect(listTasks.mock.calls.at(-1)?.[1]).toMatchObject({ q: 'search', page: 1 })
    await waitFor(() => expect(screen.queryByText('Payment form')).toBeNull())
    expect(titles().some((row) => row.includes('Search'))).toBe(true)
  })

  it('offers New Task only with task.manage', async () => {
    setup()
    await screen.findByText('Payment form')
    expect(screen.getByRole('button', { name: 'New Task' })).toBeInTheDocument()
  })

  it('hides New Task from someone without task.manage', async () => {
    me = user(['task.transition'])
    setup()
    await screen.findByText('Payment form')
    expect(screen.queryByRole('button', { name: 'New Task' })).toBeNull()
  })

  it('shows the empty state when the project has no tasks', async () => {
    getProjectTaskTree.mockResolvedValue({ items: [], total: 0 })
    setup()
    expect(await screen.findByText('No tasks yet')).toBeInTheDocument()
  })

  it('shows a board of the tasks by status', async () => {
    listTasks.mockResolvedValue({ items: [TREE[0], TREE[3]], total: 2 })
    setup('/projects/p1/tasks?view=board')
    expect(await screen.findByText('Checkout flow')).toBeInTheDocument()
    expect(screen.getByText('To Do')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Search/ })).toHaveAttribute('href', '/projects/p1/tasks/4')
    // The board asks the server for one column's tasks by status, not for the whole tree.
    expect(getProjectTaskTree).not.toHaveBeenCalled()
    expect(listTasks.mock.calls[0][1]).toMatchObject({ status_id: 's1' })
    // The hierarchy-only controls are gone.
    expect(screen.queryByLabelText('Status')).toBeNull()
  })

  it('says so when the hierarchy holds only the first tasks of a larger project', async () => {
    getProjectTaskTree.mockResolvedValue({ items: TREE, total: 5000 })
    setup()
    const note = await screen.findByRole('note')
    expect(note).toHaveTextContent('Showing the first 4 of 5000 tasks')
  })

  it('shows no such note when the whole project is listed', async () => {
    setup()
    await screen.findByText('Payment form')
    expect(screen.queryByRole('note')).toBeNull()
  })

  it('marks the default task for requirements and links to the traceability matrix (ADR-128)', async () => {
    const home = task('9', 'Unassigned requirements', null, 0, { is_requirements_home: true })
    getProjectTaskTree.mockResolvedValue({ items: [...TREE, home], total: 5 })
    setup()
    expect(await screen.findByText('Default for requirements')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Traceability matrix' })).toHaveAttribute(
      'href',
      '/projects/p1/traceability-matrix',
    )
  })

  it('creates a requirement from the Tasks tab, and opens the dialog from the quick-create link', async () => {
    me = user(['task.manage', 'requirement.manage'])
    setup('/projects/p1/tasks?action=new-requirement')
    const dialog = await screen.findByRole('dialog', { name: 'New Requirement' })
    expect(within(dialog).getByLabelText('Title', { exact: false })).toBeInTheDocument()
    // The task is optional here: without one the requirement goes to "Unassigned requirements".
    expect(within(dialog).getByText(/Unassigned requirements/)).toBeInTheDocument()
  })

  it('opens the New Task dialog from the quick-create link, only for people who manage tasks (2.2)', async () => {
    me = user(['task.manage'])
    setup('/projects/p1/tasks?action=new-task')
    expect(await screen.findByRole('dialog', { name: 'New task' })).toBeInTheDocument()
  })

  it('does not open the New Task dialog without task.manage', async () => {
    me = user([])
    setup('/projects/p1/tasks?action=new-task')
    await screen.findByText('Payment form')
    expect(screen.queryByRole('dialog', { name: 'New task' })).toBeNull()
  })

  it('offers New Requirement only with requirement.manage', async () => {
    me = user(['task.manage'])
    setup()
    await screen.findByText('Payment form')
    expect(screen.queryByRole('button', { name: 'New Requirement' })).toBeNull()
  })

  it('changes the status of the selected tasks and reports the ones that fail', async () => {
    const user = userEvent.setup()
    changeTaskStatus.mockImplementation((id: string) =>
      id === '3' ? Promise.reject(new Error('Blocked by an open dependency')) : Promise.resolve({}),
    )
    setup()
    await screen.findByText('Payment form')
    await user.click(screen.getByRole('checkbox', { name: 'Select Payment form' }))
    await user.click(screen.getByRole('checkbox', { name: 'Select Receipt email' }))
    expect(await screen.findByText('2 selected')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Change status' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('combobox'))
    await user.click(await screen.findByRole('option', { name: 'To Do' }))
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(changeTaskStatus).toHaveBeenCalledTimes(2))
    expect(changeTaskStatus).toHaveBeenCalledWith('2', 's1')
    expect(changeTaskStatus).toHaveBeenCalledWith('3', 's1')
    // The one that failed stays selected for a retry; the other is released.
    await waitFor(() => expect(screen.getByText('1 selected')).toBeInTheDocument())
  })

  it('offers no bulk bar to someone who can neither manage nor move tasks', async () => {
    me = user([])
    setup()
    await screen.findByText('Payment form')
    expect(screen.queryByRole('checkbox', { name: 'Select Payment form' })).toBeNull()
  })
})

describe('TasksList: sections and layouts are separate controls (3.6)', () => {
  const pressed = (group: string, name: string) =>
    within(screen.getByRole('group', { name: group })).getByRole('button', { name })

  it('has a section switch (Tasks, Backlog, Sprints, Requirements) and a layout switch (Hierarchy, Flat list, Board)', async () => {
    setup()
    await screen.findByText('Payment form')
    const sections = within(screen.getByRole('group', { name: 'Task section' })).getAllByRole('button')
    expect(sections.map((b) => b.textContent)).toEqual(['Work items', 'Backlog', 'Sprints', 'Requirements'])
    const layouts = within(screen.getByRole('group', { name: 'Task layout' })).getAllByRole('button')
    expect(layouts.map((b) => b.textContent)).toEqual(['Hierarchy', 'Flat list', 'Board'])
    expect(pressed('Task section', 'Work items')).toHaveAttribute('aria-pressed', 'true')
    expect(pressed('Task layout', 'Hierarchy')).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows the layout switch only inside Tasks, and returns to the layout you left', async () => {
    const user = userEvent.setup()
    setup()
    await screen.findByText('Payment form')
    await user.click(pressed('Task layout', 'Flat list'))
    await waitFor(() => expect(listTasks).toHaveBeenCalled())
    await user.click(pressed('Task section', 'Backlog'))
    expect(await screen.findByText('Backlog view')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Task layout' })).toBeNull()
    await user.click(pressed('Task section', 'Work items'))
    expect(await screen.findByRole('group', { name: 'Task layout' })).toBeInTheDocument()
    expect(pressed('Task layout', 'Flat list')).toHaveAttribute('aria-pressed', 'true')
  })

  it('opens the right section from a link that carries view=sprints', async () => {
    setup('/projects/p1/tasks?view=sprints')
    expect(await screen.findByText('Sprints view')).toBeInTheDocument()
    expect(pressed('Task section', 'Sprints')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('group', { name: 'Task layout' })).toBeNull()
  })
})

describe('TasksList: shared pagination (3.6)', () => {
  it('uses the shared footer, with the total and a Next button', async () => {
    const user = userEvent.setup()
    listTasks.mockResolvedValue({ items: [TREE[3]], total: 60 })
    setup('/projects/p1/tasks?view=flat')
    expect(await screen.findByText('Page 1 of 3 (60 tasks)')).toBeInTheDocument()
    expect(screen.getByText('Showing 1-25 of 60')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Page 2 of 3 (60 tasks)')).toBeInTheDocument()
  })
})
