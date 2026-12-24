import { resolveApiBase } from '@/api/apiBase'
import { logger } from '@/lib/logger'

export const API_BASE_URL = resolveApiBase(import.meta.env.VITE_API_BASE_URL)

export interface ApiEnvelope<T> {
  data: T | null
  error: { code: string; message: string; fields?: Record<string, string> } | null
}

export class ApiError extends Error {
  code: string
  /** HTTP status of the failed response (403 drives the "No access" state). */
  status?: number
  /** Per-field messages (`error.fields`) when the API names the offending fields. */
  fields?: Record<string, string>

  constructor(message: string, code: string, status?: number, fields?: Record<string, string>) {
    super(message)
    this.code = code
    this.status = status
    this.fields = fields
  }
}

/** True when the API refused the request because the signed-in user lacks
 * permission (the server stays authoritative; this only changes how the UI
 * presents the refusal). */
export function isForbidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403
}

/** Default ceiling for one request; long operations (uploads, exports) are queued as jobs. */
export const DEFAULT_TIMEOUT_MS = 60_000

export interface ApiFetchOptions {
  /** Abort the request after this many milliseconds (default {@link DEFAULT_TIMEOUT_MS}). */
  timeoutMs?: number
}

/**
 * Parses a response body that should be the API envelope. A proxy error page (502/504 HTML),
 * an empty body (204) or anything else that is not JSON must surface as an `ApiError`, not as
 * a raw `SyntaxError` the UI cannot present.
 */
async function readEnvelope<T>(response: Response): Promise<ApiEnvelope<T> | null> {
  if (response.status === 204 || response.status === 205) return null
  try {
    return (await response.json()) as ApiEnvelope<T>
  } catch {
    if (response.ok) {
      throw new ApiError('The server sent an unexpected response', 'invalid_response', response.status)
    }
    return null
  }
}

/**
 * Runs one request under a single abort path for both the caller's signal (React Query cancels stale
 * queries) and our own timeout. The timeout covers reading the body too. A timeout surfaces as an
 * `ApiError('timeout')`; any other failure is rethrown unchanged.
 */
async function withTimeout<R>(
  signal: AbortSignal | null | undefined,
  timeoutMs: number,
  run: (signal: AbortSignal) => Promise<R>,
): Promise<R> {
  const controller = new AbortController()
  const onCallerAbort = () => controller.abort(signal?.reason)
  if (signal?.aborted) controller.abort(signal.reason)
  else signal?.addEventListener('abort', onCallerAbort, { once: true })
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)
  try {
    return await run(controller.signal)
  } catch (error) {
    if (timedOut) throw new ApiError('The request timed out. Please try again.', 'timeout')
    throw error
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onCallerAbort)
  }
}

function failure(
  response: Response,
  body: ApiEnvelope<unknown> | null,
  method: string,
  path: string,
): ApiError {
  const code = body?.error?.code ?? 'unknown'
  const message =
    body?.error?.message ??
    (response.status >= 500
      ? `The server is not responding properly (${response.status}). Please try again.`
      : 'Request failed')
  logger.error(`API ${method} ${path} failed (${response.status})`, { code, message })
  return new ApiError(message, code, response.status, body?.error?.fields)
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
  options?: ApiFetchOptions,
): Promise<T> {
  // Let the browser set multipart/form-data (with boundary) itself; only
  // default to JSON when the caller isn't already sending FormData.
  const isFormData = init?.body instanceof FormData

  const { response, body } = await withTimeout(init?.signal, options?.timeoutMs ?? DEFAULT_TIMEOUT_MS, async (signal) => {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      credentials: 'include',
      headers: { ...(isFormData ? {} : { 'Content-Type': 'application/json' }), ...init?.headers },
      ...init,
      signal,
    })
    return { response, body: await readEnvelope<T>(response) }
  })

  if (!response.ok || body?.error) throw failure(response, body, init?.method ?? 'GET', path)

  return (body?.data ?? null) as T
}

/** Longer ceiling for a file download than for an ordinary call; the bytes are read inside it. */
export const DOWNLOAD_TIMEOUT_MS = 120_000

/**
 * A binary response (a file, an image) through the same cookie-authenticated channel and timeout as
 * `apiFetch`. A failure (403, 404, a proxy error page, a timeout) is an `ApiError`, never a bare
 * `Error`, so the caller can present it like any other API failure.
 */
export async function apiFetchBlob(
  path: string,
  init?: RequestInit,
  options?: ApiFetchOptions,
): Promise<{ blob: Blob; filename: string | null }> {
  const result = await withTimeout(init?.signal, options?.timeoutMs ?? DOWNLOAD_TIMEOUT_MS, async (signal) => {
    const response = await fetch(`${API_BASE_URL}${path}`, { credentials: 'include', ...init, signal })
    if (!response.ok) return { response, body: await readEnvelope<unknown>(response), blob: null }
    return { response, body: null, blob: await response.blob() }
  })
  if (!result.response.ok || !result.blob) throw failure(result.response, result.body, init?.method ?? 'GET', path)
  const match = result.response.headers.get('Content-Disposition')?.match(/filename="?([^";]+)"?/i)
  return { blob: result.blob, filename: match?.[1] ?? null }
}

/**
 * Downloads a binary file (e.g. an .xlsx export) so a failure (403, 500, network) can be shown to the
 * user instead of the browser navigating to a raw JSON error page. Throws `ApiError` like `apiFetch`.
 */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const { blob, filename } = await apiFetchBlob(path)
  saveBlob(blob, filename ?? fallbackName)
}

/** Hands a blob to the browser as a file download. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Revoke on the next tick so the browser has started the download.
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
