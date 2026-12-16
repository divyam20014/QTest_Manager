import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { MoreFilters } from './MoreFilters'

const field = <input aria-label="Fix version" />

describe('MoreFilters', () => {
  it('starts closed when none of its filters is set, and opens on click', () => {
    render(<MoreFilters activeCount={0}>{field}</MoreFilters>)
    const button = screen.getByRole('button', { name: 'More filters' })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('textbox', { name: 'Fix version' })).toBeNull()
    fireEvent.click(button)
    expect(screen.getByRole('textbox', { name: 'Fix version' })).toBeInTheDocument()
  })

  it('starts open and shows the count when a filter inside is set', () => {
    render(<MoreFilters activeCount={2}>{field}</MoreFilters>)
    expect(screen.getByRole('button', { name: /More filters\s*2\s*active/ })).toHaveAttribute('aria-expanded', 'true')
  })

  it('keeps what was typed while it is closed and reopened', () => {
    render(<MoreFilters activeCount={0}>{field}</MoreFilters>)
    const button = screen.getByRole('button', { name: 'More filters' })
    fireEvent.click(button)
    fireEvent.change(screen.getByRole('textbox', { name: 'Fix version' }), { target: { value: '2.5' } })
    fireEvent.click(button)
    fireEvent.click(button)
    expect(screen.getByRole('textbox', { name: 'Fix version' })).toHaveValue('2.5')
  })
})
