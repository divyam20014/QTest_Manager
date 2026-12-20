import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, apiFetch } from '@/api/client'

function respond(body: string, init: ResponseInit = {}) {
  return vi.fn().mockResolvedValue(new Response(body === '' ? null : body, init))
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('apiFetch', () => {
  it('returns the envelope data on success', async () => {
    vi.stubGlobal('fetch', respond(JSON.stringify({ data: { id: 1 }, error: null }), { status: 200 }))
    await expect(apiFetch('/x')).resolves.toEqual({ id: 1 })
  })

  it('turns an API error envelope into an ApiError with code, status and fields', async () => {
    vi.stubGlobal(
      'fetch',
      respond(
        JSON.stringify({ data: null, error: { code: 'validation_error', message: 'Bad', fields: { a: 'x' } } }),
        { status: 422 },
      ),
    )
    const error = await apiFetch('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ code: 'validation_error', status: 422, fields: { a: 'x' } })
  })

  it('maps a proxy HTML error page to an ApiError, not a SyntaxError', async () => {
    vi.stubGlobal('fetch', respond('<html>502 Bad Gateway</html>', { status: 502 }))
    const error = await apiFetch('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 502, code: 'unknown' })
    expect((error as ApiError).message).toContain('502')
  })

  it('treats an empty body (204) as no data', async () => {
    vi.stubGlobal('fetch', respond('', { status: 204 }))
    await expect(apiFetch('/x')).resolves.toBeNull()
  })

  it('rejects a successful response that is not JSON', async () => {
    vi.stubGlobal('fetch', respond('<html>login</html>', { status: 200 }))
    await expect(apiFetch('/x')).rejects.toMatchObject({ code: 'invalid_response' })
  })

  it('times out a request that never answers', async () => {
    vi.useFakeTimers()
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init: RequestInit) => {
        return new Promise((_resolve, reject) => {
          init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
        })
      }),
    )
    const pending = apiFetch('/x', undefined, { timeoutMs: 1000 }).catch((e: unknown) => e)
    await vi.advanceTimersByTimeAsync(1001)
    expect(await pending).toMatchObject({ code: 'timeout' })
  })

  it("passes the caller's abort signal through", async () => {
    const controller = new AbortController()
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init: RequestInit) => {
        return new Promise((_resolve, reject) => {
          init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
        })
      }),
    )
    const pending = apiFetch('/x', { signal: controller.signal }).catch((e: unknown) => e)
    controller.abort()
    expect(await pending).toMatchObject({ name: 'AbortError' })
  })
})
