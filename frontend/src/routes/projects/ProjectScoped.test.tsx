import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, useSearchParams } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import { ProjectScoped } from './ProjectChrome'

vi.mock('@/api/projects', () => ({ getProject: vi.fn(() => new Promise(() => {})) }))
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: null }) }))
vi.mock('./ProjectHeader', () => ({ ProjectHeader: () => <div>project header</div> }))
vi.mock('./ProjectNav', () => ({ ProjectNav: () => null }))

const ID = '11111111-1111-4111-8111-111111111111'

function Page() {
  const [, setParams] = useSearchParams()
  return (
    <>
      <input aria-label="dates" />
      <button onClick={() => setParams({ project: ID })}>choose</button>
      <button onClick={() => setParams({})}>clear</button>
    </>
  )
}

it('keeps the page and what was entered in it when a project is chosen or cleared', () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/reporting']}>
        <ProjectScoped param="project">
          <Page />
        </ProjectScoped>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  const dates = () => screen.getByLabelText('dates')
  fireEvent.change(dates(), { target: { value: 'Last 30 days' } })
  expect(screen.queryByText('project header')).toBeNull()

  fireEvent.click(screen.getByText('choose'))
  expect(screen.getByText('project header')).toBeInTheDocument()
  expect(dates()).toHaveValue('Last 30 days')

  fireEvent.click(screen.getByText('clear'))
  expect(screen.queryByText('project header')).toBeNull()
  expect(dates()).toHaveValue('Last 30 days')
})
