// Open / closed state of the numbered sections of the long full-page forms (Test Case, Defect).
// Sections that hold required fields start open. The optional ones start closed, open by themselves
// when the record already has something in them, and remember what each user last chose (per form,
// per user, in this browser). A section the user collapses or expands is the only thing stored;
// errors still force a section open when saving, and "Expand all" / "Collapse all" are not stored.
import { useCallback, useRef, useState } from 'react'

import { useCurrentUserId } from '@/lib/auth'

export type SectionState = Record<number, boolean>

function storageKey(formKey: string, userId: string | null): string {
  return userId ? `qtesthub:form-sections:${formKey}:u:${userId}` : `qtesthub:form-sections:${formKey}`
}

function readRemembered(key: string): SectionState {
  try {
    const parsed = JSON.parse(localStorage.getItem(key) ?? '{}')
    if (!parsed || typeof parsed !== 'object') return {}
    const out: SectionState = {}
    for (const [k, v] of Object.entries(parsed)) if (typeof v === 'boolean') out[Number(k)] = v
    return out
  } catch {
    return {}
  }
}

function hasValue(value: unknown): boolean {
  if (Array.isArray(value)) return value.length > 0
  if (typeof value === 'string') return value.trim() !== ''
  return value !== null && value !== undefined && value !== false
}

/** The sections of `sectionOf` in which `values` already holds something. */
export function sectionsWithData(values: object, sectionOf: Record<string, number>): number[] {
  const found = new Set<number>()
  const record = values as Record<string, unknown>
  for (const [field, section] of Object.entries(sectionOf)) {
    if (hasValue(record[field])) found.add(section)
  }
  return [...found].sort((a, b) => a - b)
}

/** The starting state: remembered choice (optional sections only), else the default; data forces open. */
export function initialSections(
  defaults: SectionState,
  remembered: SectionState,
  optional: number[],
  withData: number[],
): SectionState {
  const out: SectionState = {}
  for (const key of Object.keys(defaults)) {
    const n = Number(key)
    const base = optional.includes(n) && n in remembered ? remembered[n] : defaults[n]
    out[n] = base || withData.includes(n)
  }
  return out
}

/**
 * @param formKey   storage name of the form ("defect", "test-case")
 * @param defaults  the starting state with nothing remembered
 * @param optional  the sections whose choice is remembered (the others always follow `defaults`)
 * @param withData  sections to open because the record already has data in them
 */
export function useFormSections(formKey: string, defaults: SectionState, optional: number[], withData: number[]) {
  const userId = useCurrentUserId()
  const key = storageKey(formKey, userId)
  const remembered = useRef<SectionState | null>(null)
  if (remembered.current === null) remembered.current = readRemembered(key)
  const [open, setOpen] = useState<SectionState>(() => initialSections(defaults, remembered.current ?? {}, optional, withData))

  /** The user opened or closed a section: remember it when it is an optional one. */
  const toggle = useCallback(
    (n: number) => {
      const next = !open[n]
      setOpen((o) => ({ ...o, [n]: next }))
      if (!optional.includes(n)) return
      remembered.current = { ...(remembered.current ?? {}), [n]: next }
      try {
        localStorage.setItem(key, JSON.stringify(remembered.current))
      } catch {
        // Storage blocked: the choice just is not kept.
      }
    },
    [open, optional, key],
  )

  return { open, setOpen, toggle }
}
