import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { useUrlState } from './useUrlState'

const DEFAULTS = { q: '', status: '', page: '1' }

function setup(initial: string) {
  const wrapper = ({ children }: { children: ReactNode }) => <MemoryRouter initialEntries={[initial]}>{children}</MemoryRouter>
  return renderHook(
    () => {
      const state = useUrlState(DEFAULTS)
      return { state, search: useLocation().search }
    },
    { wrapper },
  )
}

describe('useUrlState', () => {
  it('reads values from the address and falls back to the defaults', () => {
    const { result } = setup('/x?status=draft&tab=cases')
    expect(result.current.state[0]).toEqual({ q: '', status: 'draft', page: '1' })
  })

  it('writes changes, drops defaults and keeps other parameters', () => {
    const { result } = setup('/x?tab=cases')
    act(() => result.current.state[1]({ status: 'draft', page: '3' }))
    expect(new URLSearchParams(result.current.search).toString()).toBe('tab=cases&status=draft&page=3')
    act(() => result.current.state[1]({ status: '', page: '1' }))
    expect(result.current.search).toBe('?tab=cases')
  })

  it('combines several changes made in the same event', () => {
    const { result } = setup('/x')
    act(() => {
      result.current.state[1]({ status: 'draft' })
      result.current.state[1]({ page: '2' })
    })
    expect(new URLSearchParams(result.current.search).toString()).toBe('status=draft&page=2')
  })
})
