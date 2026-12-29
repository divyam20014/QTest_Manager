import { useEffect, useState } from 'react'

import type { RuleVersionStatus } from '@/api/aiKnowledge'
import { ApiError } from '@/api/client'

// Shared by the insurance rules (ADR-230), premium plans and insurance checks (ADR-232).

export const VERSION_STATUS_LABEL: Record<RuleVersionStatus, string> = {
  draft: 'Draft',
  pending_approval: 'Waiting for approval',
  approved: 'Approved',
  rejected: 'Rejected',
  retired: 'Retired',
}
export const VERSION_STATUS_TONE: Record<RuleVersionStatus, 'neutral' | 'positive' | 'warning' | 'critical' | 'info'> = {
  draft: 'info',
  pending_approval: 'warning',
  approved: 'positive',
  rejected: 'critical',
  retired: 'neutral',
}

export function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

export function parseJson(text: string): { value?: unknown; error?: string } {
  if (!text.trim()) return { value: undefined }
  try {
    return { value: JSON.parse(text) }
  } catch {
    return { error: 'This is not valid JSON' }
  }
}

export function useDebounced<T>(value: T, ms = 400): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms)
    return () => clearTimeout(timer)
  }, [value, ms])
  return debounced
}
