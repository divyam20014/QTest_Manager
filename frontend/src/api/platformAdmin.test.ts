// 4.1: platform calls go through apiFetch; the step-up retry and session-expiry event are unchanged.
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from './client'
import { PLATFORM_SESSION_EXPIRED_EVENT, getPlatformSession, setStepUpHandler } from './platformAdmin'

const envelope = (data: unknown, status = 200) => new Response(JSON.stringify({ data, error: null }), { status })
const failure = (code: string, message: string, status: number) =>
  new Response(JSON.stringify({ data: null, error: { code, message } }), { status })

afterEach(() => {
  vi.unstubAllGlobals()
  setStepUpHandler(null)
})

describe('platform requests', () => {
  it('returns the data of a successful call', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(envelope({ email: 'p@x.com', stage: 'mfa_verified' })))
    await expect(getPlatformSession()).resolves.toMatchObject({ email: 'p@x.com' })
  })

  it('raises an ApiError that now carries the HTTP status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(failure('forbidden', 'Nope', 403)))
    const error = await getPlatformSession().catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ code: 'forbidden', message: 'Nope', status: 403 })
  })

  it('retries once after a fresh step-up code', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(failure('step_up_required', 'Enter a code', 403))
      .mockResolvedValueOnce(envelope({ email: 'p@x.com', stage: 'mfa_verified' }))
    vi.stubGlobal('fetch', fetchMock)
    setStepUpHandler(async () => true)
    await expect(getPlatformSession()).resolves.toMatchObject({ email: 'p@x.com' })
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('does not retry when the step-up is cancelled', async () => {
    const fetchMock = vi.fn().mockResolvedValue(failure('step_up_required', 'Enter a code', 403))
    vi.stubGlobal('fetch', fetchMock)
    setStepUpHandler(async () => false)
    await expect(getPlatformSession()).rejects.toMatchObject({ code: 'step_up_required' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('announces an expired session so the console can sign out', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(failure('session_idle_expired', 'Idle too long', 401)))
    const seen: Array<string | null> = []
    const listener = (e: Event) => seen.push((e as CustomEvent<{ message: string | null }>).detail.message)
    window.addEventListener(PLATFORM_SESSION_EXPIRED_EVENT, listener)
    await getPlatformSession().catch(() => undefined)
    window.removeEventListener(PLATFORM_SESSION_EXPIRED_EVENT, listener)
    expect(seen).toEqual(['Idle too long'])
  })
})
