import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useCollapsedPreference } from '@/routes/AppShell'

function mockViewport(width: number) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => {
    const m = /min-width:\s*(\d+)px\)\s*and\s*\(max-width:\s*([\d.]+)px/.exec(query)
    const matches = m ? width >= Number(m[1]) && width <= Number(m[2]) : false
    return { matches, media: query, addEventListener: () => {}, removeEventListener: () => {} }
  }) as unknown as typeof window.matchMedia
}

describe('sidebar default (ADR-203)', () => {
  afterEach(() => localStorage.clear())

  it('is an icon rail in the tablet range when the viewer never chose', () => {
    mockViewport(900)
    expect(renderHook(() => useCollapsedPreference()).result.current[0]).toBe(true)
  })

  it('is expanded on desktop', () => {
    mockViewport(1280)
    expect(renderHook(() => useCollapsedPreference()).result.current[0]).toBe(false)
  })

  it('lets an explicit choice win in the tablet range, and stores it', () => {
    mockViewport(900)
    const { result } = renderHook(() => useCollapsedPreference())
    act(() => result.current[1](false))
    expect(result.current[0]).toBe(false)
    expect(localStorage.getItem('qtesthub:sidebar-collapsed')).toBe('0')
  })
})
