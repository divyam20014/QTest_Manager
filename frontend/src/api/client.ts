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

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
  options?: ApiFetchOptions,
): Promise<T> {
  // Let the browser set multipart/form-data (with boundary) itself; only
  // default to JSON when the caller isn't already sending FormData.
  const isFormData = init?.body instanceof FormData

  // One abort path for both the caller's signal (React Query cancels stale queries) and
  // our own timeout.
  const controller = new AbortController()
  const callerSignal = init?.signal
  const onCallerAbort = () => controller.abort(callerSignal?.reason)
  if (callerSignal?.aborted) controller.abort(callerSignal.reason)
  else callerSignal?.addEventListener('abort', onCallerAbort, { once: true })
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, options?.timeoutMs ?? DEFAULT_TIMEOUT_MS)

  let response: Response
  let body: ApiEnvelope<T> | null
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      credentials: 'include',
      headers: { ...(isFormData ? {} : { 'Content-Type': 'application/json' }), ...init?.headers },
      ...init,
      signal: controller.signal,
    })
    body = await readEnvelope<T>(response)
  } catch (error) {
    if (timedOut) throw new ApiError('The request timed out. Please try again.', 'timeout')
    throw error
  } finally {
    clearTimeout(timer)
    callerSignal?.removeEventListener('abort', onCallerAbort)
  }

  if (!response.ok || body?.error) {
    const code = body?.error?.code ?? 'unknown'
    const message =
      body?.error?.message ??
      (response.status >= 500
        ? `The server is not responding properly (${response.status}). Please try again.`
        : 'Request failed')
    logger.error(`API ${init?.method ?? 'GET'} ${path} failed (${response.status})`, {
      code,
      message,
    })
    throw new ApiError(message, code, response.status, body?.error?.fields)
  }

  return (body?.data ?? null) as T
}

function filenameFromDisposition(header: string | null, fallback: string): string {
  const match = header?.match(/filename="?([^";]+)"?/i)
  return match?.[1] ?? fallback
}

/**
 * Downloads a binary file (e.g. an .xlsx export) through the same
 * cookie-authenticated channel as every other request, so a failure (403,
 * 500, network) can be shown to the user instead of the browser navigating
 * to a raw JSON error page. Throws `ApiError` like `apiFetch`.
 */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const response = await fetch(`${API_BASE_URL}${path}`, { credentials: 'include' })
  if (!response.ok) {
    let code = 'unknown'
    let message = 'Download failed'
    try {
      const body = (await response.json()) as ApiEnvelope<unknown>
      code = body.error?.code ?? code
      message = body.error?.message ?? message
    } catch {
      // Non-JSON error body: keep the generic message.
    }
    logger.error(`API GET ${path} failed (${response.status})`, { code, message })
    throw new ApiError(message, code, response.status)
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filenameFromDisposition(response.headers.get('Content-Disposition'), fallbackName)
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Revoke on the next tick so the browser has started the download.
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
