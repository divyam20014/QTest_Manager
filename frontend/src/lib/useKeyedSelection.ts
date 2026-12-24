import { useState } from 'react'

/**
 * 4.4: the rows a person has ticked in a list. The choice is kept across pages while the filters stay
 * the same and is dropped as soon as `key` changes (build it from the filters and the sort), so a bulk
 * action never reaches rows that are no longer on the list. `update` edits a copy of the map.
 */
export function useKeyedSelection<T>(key: string): {
  selected: Map<string, T>
  update: (change: (next: Map<string, T>) => void) => void
} {
  const [state, setState] = useState<{ key: string; items: Map<string, T> }>({ key, items: new Map() })
  const selected = state.key === key ? state.items : new Map<string, T>()
  function update(change: (next: Map<string, T>) => void) {
    const next = new Map(selected)
    change(next)
    setState({ key, items: next })
  }
  return { selected, update }
}
