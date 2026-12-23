import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { executionStatusLabel } from '@/api/testCases'

import { ExecutionStatusBadge } from './ExecutionStatusBadge'

describe('execution status wording (3.2)', () => {
  it('shows the API value Skipped as N/A, the one word for not applicable', () => {
    render(<ExecutionStatusBadge status="Skipped" />)
    expect(screen.getByText('N/A')).toBeInTheDocument()
    expect(screen.queryByText('Skipped')).toBeNull()
  })

  it('leaves the other statuses as they were, and unknown ones as Not Run', () => {
    expect(executionStatusLabel('Pass')).toBe('Pass')
    expect(executionStatusLabel('Not Run')).toBe('Not Run')
    render(<ExecutionStatusBadge status="Fail" />)
    expect(screen.getByText('Fail')).toBeInTheDocument()
    render(<ExecutionStatusBadge status={null} />)
    expect(screen.getByText('Not Run')).toBeInTheDocument()
  })
})
