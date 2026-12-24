// 4.1: binary downloads go through the same client as every other call (timeout, ApiError).
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, apiFetchBlob, downloadFile } from './client'
import { downloadExport } from './export'
import { fetchAttachmentBlobUrl } from './attachments'

function stub(response: Response | (() => Promise<Response>)) {
  const fn = typeof response === 'function' ? vi.fn(response) : vi.fn().mockResolvedValue(response)
  vi.stubGlobal('fetch', fn)
  return fn
}

const json = (body: unknown, status: number) => new Response(JSON.stringify(body), { status })

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('apiFetchBlob', () => {
  it('returns the bytes and the file name the server suggested', async () => {
    const fetchMock = stub(
      new Response('zipbytes', { status: 200, headers: { 'Content-Disposition': 'attachment; filename="a.zip"' } }),
    )
    const result = await apiFetchBlob('/export/jobs/1/download')
    expect(await result.blob.text()).toBe('zipbytes')
    expect(result.filename).toBe('a.zip')
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ credentials: 'include' })
  })

  it('turns a JSON error into an ApiError with code and status', async () => {
    stub(json({ data: null, error: { code: 'forbidden', message: 'No access' } }, 403))
    const error = await apiFetchBlob('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ code: 'forbidden', status: 403, message: 'No access' })
  })

  it('turns a proxy HTML error page into an ApiError', async () => {
    stub(new Response('<html>502</html>', { status: 502 }))
    const error = await apiFetchBlob('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 502 })
  })

  it('gives up on a download that never answers', async () => {
    vi.useFakeTimers()
    // Like a real fetch: it only ends when the request is aborted.
    vi.stubGlobal(
      'fetch',
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
          }),
      ),
    )
    const pending = apiFetchBlob('/x', undefined, { timeoutMs: 1000 }).catch((e: unknown) => e)
    await vi.advanceTimersByTimeAsync(1001)
    expect(await pending).toMatchObject({ code: 'timeout' })
  })
})

describe('callers of the blob client', () => {
  it('downloadFile reports a failed download as an ApiError', async () => {
    stub(json({ data: null, error: { code: 'not_found', message: 'Gone' } }, 404))
    await expect(downloadFile('/x', 'f.xlsx')).rejects.toMatchObject({ code: 'not_found', status: 404 })
  })

  it('downloadExport reports a failed download as an ApiError, not a bare Error', async () => {
    stub(json({ data: null, error: { code: 'forbidden', message: 'No' } }, 403))
    const error = await downloadExport('job1').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
  })

  it('fetchAttachmentBlobUrl reports a failed preview as an ApiError', async () => {
    stub(json({ data: null, error: { code: 'not_found', message: 'Gone' } }, 404))
    const error = await fetchAttachmentBlobUrl('a1').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 404 })
  })
})
