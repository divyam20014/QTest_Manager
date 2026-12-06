import { useCallback, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'

// ADR-186 (deep-linkable state): keeps a screen's filters in the address bar, so a reload, the
// Back button and a copied link all restore them. A value equal to its default is left out of
// the URL, other parameters (such as ?tab=) are kept, and typing replaces the history entry
// instead of adding one per keystroke.

export function useUrlState<T extends Record<string, string>>(defaults: T) {
  const [params, setParams] = useSearchParams()
  // Several setters can run in one event (a filter plus "page 1"); each must build on the
  // previous one, not on the stale render, so the latest parameters are tracked here.
  const latest = useRef(params)
  latest.current = params

  const values = { ...defaults } as Record<string, string>
  for (const key of Object.keys(defaults)) values[key] = params.get(key) ?? defaults[key]

  const patch = useCallback(
    (changes: Partial<T>) => {
      const next = new URLSearchParams(latest.current)
      for (const [key, value] of Object.entries(changes) as [string, string][]) {
        if (value === defaults[key] || value === '') next.delete(key)
        else next.set(key, value)
      }
      latest.current = next
      setParams(next, { replace: true })
    },
    // `defaults` is a fresh literal on every render; its values are constants by contract.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [setParams],
  )

  return [values as T, patch] as const
}
