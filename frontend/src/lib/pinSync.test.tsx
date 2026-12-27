import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { type PinnedItem, pinStorageKey, readPinned, resetPinnedStoreForTests, updatePinned } from '@/lib/pinnedItems'
import { mergePins, usePinSync } from '@/lib/pinSync'

const getPins = vi.fn()
const savePins = vi.fn()
vi.mock('@/api/pins', () => ({
  getPins: (...a: unknown[]) => getPins(...a),
  savePins: (...a: unknown[]) => savePins(...a),
}))
vi.mock('@/lib/auth', () => ({ useAuth: () => ({ user: { tenant_id: 't1', user_id: 'u1' } }) }))

function pin(id: string, at: number, title = `Defect ${id}`): PinnedItem {
  return { type: 'defect', id, title, url: `/defects/${id}`, at }
}

const FAV = pinStorageKey('favourites', 't1', 'u1')
const REC = pinStorageKey('recents', 't1', 'u1')

describe('mergePins', () => {
  it('keeps every record once, the newest copy winning, newest first', () => {
    const local = [pin('a', 30), pin('b', 10)]
    const server = [pin('b', 20, 'Renamed b'), pin('c', 5)]
    const merged = mergePins(local, server, 30)
    expect(merged.map((i) => i.id)).toEqual(['a', 'b', 'c'])
    expect(merged.find((i) => i.id === 'b')?.title).toBe('Renamed b')
  })

  it('applies the cap after merging', () => {
    const merged = mergePins([pin('a', 3), pin('b', 2)], [pin('c', 1)], 2)
    expect(merged.map((i) => i.id)).toEqual(['a', 'b'])
  })
})

describe('usePinSync (2.5)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    localStorage.clear()
    resetPinnedStoreForTests()
    getPins.mockReset()
    savePins.mockReset()
    savePins.mockResolvedValue({ items: [] })
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('on the first sync merges this browser’s pins with the server’s and uploads the union', async () => {
    updatePinned(FAV, () => [pin('local', 50)])
    getPins.mockResolvedValue({ favourites: [pin('remote', 10)], recents: [] })
    renderHook(() => usePinSync())
    await waitFor(() => expect(readPinned(FAV).map((i) => i.id)).toEqual(['local', 'remote']))
    await waitFor(() =>
      expect(savePins).toHaveBeenCalledWith('favourites', [expect.objectContaining({ id: 'local' }), expect.objectContaining({ id: 'remote' })]),
    )
  })

  it('after the first sync the server list replaces the browser’s, so a removal elsewhere sticks', async () => {
    updatePinned(FAV, () => [pin('old', 50)])
    getPins.mockResolvedValue({ favourites: [], recents: [] })
    const first = renderHook(() => usePinSync())
    await waitFor(() => expect(savePins).toHaveBeenCalled())
    first.unmount()

    updatePinned(FAV, () => [pin('removed-elsewhere', 60)])
    getPins.mockResolvedValue({ favourites: [pin('kept', 70)], recents: [] })
    renderHook(() => usePinSync())
    await waitFor(() => expect(readPinned(FAV).map((i) => i.id)).toEqual(['kept']))
  })

  it('a visit not yet uploaded survives a reload that happens inside the upload delay', async () => {
    getPins.mockResolvedValue({ favourites: [], recents: [] })
    const first = renderHook(() => usePinSync())
    await waitFor(() => expect(savePins).not.toHaveBeenCalled())
    await waitFor(() => expect(getPins).toHaveBeenCalled())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50)
    })
    // The person opens a record, then reloads before the 1.5 s upload fires.
    updatePinned(REC, () => [pin('just-visited', 90)])
    first.unmount()
    resetPinnedStoreForTests()
    savePins.mockClear()

    getPins.mockResolvedValue({ favourites: [], recents: [pin('older', 10)] })
    renderHook(() => usePinSync())
    await waitFor(() => expect(readPinned(REC).map((i) => i.id)).toEqual(['just-visited', 'older']))
    await waitFor(() => expect(savePins).toHaveBeenCalledWith('recents', expect.any(Array)))
  })

  it('a pin made while the first load is still pending is kept, not overwritten', async () => {
    // A browser that has synced before, so the server list normally replaces the local one.
    getPins.mockResolvedValue({ favourites: [], recents: [] })
    const first = renderHook(() => usePinSync())
    await waitFor(() => expect(getPins).toHaveBeenCalled())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50)
    })
    first.unmount()
    resetPinnedStoreForTests()
    savePins.mockClear()

    let release: (v: unknown) => void = () => {}
    getPins.mockReturnValue(new Promise((resolve) => (release = resolve)))
    renderHook(() => usePinSync())
    // The person stars something before the slow response arrives.
    updatePinned(FAV, () => [pin('starred-while-loading', 80)])
    await act(async () => {
      release({ favourites: [pin('server', 10)], recents: [] })
    })
    await waitFor(() => expect(readPinned(FAV).map((i) => i.id)).toEqual(['starred-while-loading', 'server']))
  })

  it('uploads a later change after a short delay, once', async () => {
    getPins.mockResolvedValue({ favourites: [], recents: [] })
    renderHook(() => usePinSync())
    await waitFor(() => expect(getPins).toHaveBeenCalled())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100)
    })
    savePins.mockClear()
    act(() => updatePinned(REC, () => [pin('x', 1)]))
    expect(savePins).not.toHaveBeenCalled()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(savePins).toHaveBeenCalledTimes(1)
    expect(savePins).toHaveBeenCalledWith('recents', [expect.objectContaining({ id: 'x' })])
  })

  it('keeps the browser copy when the server cannot be reached', async () => {
    updatePinned(FAV, () => [pin('local', 50)])
    getPins.mockRejectedValue(new Error('offline'))
    renderHook(() => usePinSync())
    await waitFor(() => expect(getPins).toHaveBeenCalled())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000)
    })
    expect(readPinned(FAV).map((i) => i.id)).toEqual(['local'])
    expect(savePins).not.toHaveBeenCalled()
  })
})
