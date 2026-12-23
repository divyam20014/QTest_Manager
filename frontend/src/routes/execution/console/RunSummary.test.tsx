import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeAll, describe, expect, it } from 'vitest'

import type { TestRun } from '@/api/execution'

import { RunSummary } from './RunSummary'

beforeAll(() => {
  // jsdom does not implement scrollIntoView.
  Element.prototype.scrollIntoView = () => {}
})

function runWith(statuses: string[]): TestRun {
  return {
    id: 'r1',
    cases: statuses.map((status, i) => ({ id: `c${i}`, status, started_at: null, completed_at: null })),
  } as unknown as TestRun
}

describe('RunSummary wording (3.2)', () => {
  it('counts N/A cases under the one word N/A, never "Ignored"', () => {
    render(
      <MemoryRouter>
        <RunSummary run={runWith(['passed', 'ignored', 'ignored'])} runId="r1" projectId="p1" defectCount={0} othersRemaining={0} />
      </MemoryRouter>,
    )
    expect(screen.getByText('N/A')).toBeInTheDocument()
    expect(screen.queryByText(/ignored/i)).toBeNull()
  })
})
