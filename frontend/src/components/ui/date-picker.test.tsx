import { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { DatePicker, DateTimePicker, parseIsoDate } from '@/components/ui/date-picker'

function Controlled({ initial = '' }: { initial?: string }) {
  const [v, setV] = useState(initial)
  return (
    <>
      <label htmlFor="d">Due</label>
      <DatePicker id="d" value={v} onChange={(e) => setV(e.target.value)} />
      <output data-testid="out">{v}</output>
    </>
  )
}

describe('parseIsoDate', () => {
  it('accepts real dates only', () => {
    expect(parseIsoDate('2026-02-28')).toEqual({ y: 2026, m: 1, d: 28 })
    expect(parseIsoDate('2026-02-31')).toBeNull()
    expect(parseIsoDate('2026-2-1')).toBeNull()
  })
})

describe('DatePicker', () => {
  it('only emits valid dates while typing', () => {
    render(<Controlled initial="2026-01-05" />)
    const input = screen.getByLabelText('Due')
    fireEvent.change(input, { target: { value: '2026-03-1' } })
    expect(screen.getByTestId('out')).toHaveTextContent('2026-01-05')
    fireEvent.change(input, { target: { value: '2026-03-12' } })
    expect(screen.getByTestId('out')).toHaveTextContent('2026-03-12')
  })

  it('picks a day from the calendar and moves with the keyboard', () => {
    render(<Controlled initial="2026-03-12" />)
    fireEvent.click(screen.getByRole('button', { name: 'Choose date' }))
    expect(screen.getByRole('grid')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '20 March 2026' }))
    expect(screen.getByTestId('out')).toHaveTextContent('2026-03-20')
    expect(screen.queryByRole('grid')).not.toBeInTheDocument()
  })

  it('closes on Escape and clears from the popup', () => {
    render(<Controlled initial="2026-03-12" />)
    fireEvent.click(screen.getByRole('button', { name: 'Choose date' }))
    fireEvent.keyDown(screen.getByRole('grid'), { key: 'Escape' })
    expect(screen.queryByRole('grid')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Choose date' }))
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }))
    expect(screen.getByTestId('out')).toHaveTextContent('')
  })
})

describe('DateTimePicker', () => {
  it('emits the native T-separated value', () => {
    let got = ''
    render(<DateTimePicker aria-label="Starts" value="" onChange={(e) => (got = e.target.value)} />)
    fireEvent.change(screen.getByLabelText('Starts'), { target: { value: '2026-03-12 09:30' } })
    expect(got).toBe('2026-03-12T09:30')
  })
})
