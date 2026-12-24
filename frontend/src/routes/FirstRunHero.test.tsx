import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { FirstRunHero, isFirstRun } from './FirstRunHero'

describe('isFirstRun (3.9)', () => {
  const base = { projectsLoaded: true, projectCount: 0, checklistComplete: false, canCreateProject: true }
  it('is a first run only with no project, an unfinished checklist and the right to create one', () => {
    expect(isFirstRun(base)).toBe(true)
    expect(isFirstRun({ ...base, projectCount: 1 })).toBe(false)
    expect(isFirstRun({ ...base, projectsLoaded: false })).toBe(false)
    expect(isFirstRun({ ...base, checklistComplete: true })).toBe(false)
    expect(isFirstRun({ ...base, canCreateProject: false })).toBe(false)
  })
})

describe('FirstRunHero', () => {
  it('offers one clear first step: create the first project', () => {
    render(
      <MemoryRouter>
        <FirstRunHero />
      </MemoryRouter>,
    )
    expect(screen.getByRole('heading', { name: /create your first project/i })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /create your first project/i })).toHaveAttribute('href', '/projects?action=create')
  })
})
