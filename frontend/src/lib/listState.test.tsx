// 4.4: the pieces the Defects list and the Test Cases list both need.
import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { nextSort, sortStateOf } from './listSort'
import { useKeyedSelection } from './useKeyedSelection'

describe('nextSort', () => {
  it('sorts a new column ascending, then flips it, then flips back', () => {
    expect(nextSort('-created_at', 'title')).toBe('title')
    expect(nextSort('title', 'title')).toBe('-title')
    expect(nextSort('-title', 'title')).toBe('title')
  })

  it('treats an alias as the same column', () => {
    const same = (current: string, key: string) => current === key || (key === 'date_reported' && current === 'created_at')
    expect(nextSort('-created_at', 'date_reported', same)).toBe('date_reported')
    expect(nextSort('created_at', 'date_reported', same)).toBe('-date_reported')
  })
})

describe('sortStateOf', () => {
  it('says which way a column is sorted', () => {
    expect(sortStateOf('title', 'title')).toBe('ascending')
    expect(sortStateOf('-title', 'title')).toBe('descending')
    expect(sortStateOf('-title', 'status')).toBe('none')
  })
})

describe('useKeyedSelection', () => {
  it('keeps the chosen items while the key is the same', () => {
    const { result, rerender } = renderHook(({ k }) => useKeyedSelection<string>(k), { initialProps: { k: 'a' } })
    act(() => result.current.update((m) => m.set('1', 'one')))
    expect([...result.current.selected.keys()]).toEqual(['1'])
    rerender({ k: 'a' })
    expect(result.current.selected.size).toBe(1)
  })

  it('forgets the choice as soon as the key changes (the filters moved on)', () => {
    const { result, rerender } = renderHook(({ k }) => useKeyedSelection<string>(k), { initialProps: { k: 'a' } })
    act(() => result.current.update((m) => m.set('1', 'one')))
    rerender({ k: 'b' })
    expect(result.current.selected.size).toBe(0)
    act(() => result.current.update((m) => m.set('2', 'two')))
    expect([...result.current.selected.keys()]).toEqual(['2'])
  })

  it('can remove items and clear them', () => {
    const { result } = renderHook(() => useKeyedSelection<string>('a'))
    act(() => result.current.update((m) => { m.set('1', 'x'); m.set('2', 'y') }))
    act(() => result.current.update((m) => m.delete('1')))
    expect([...result.current.selected.keys()]).toEqual(['2'])
    act(() => result.current.update((m) => m.clear()))
    expect(result.current.selected.size).toBe(0)
  })
})
