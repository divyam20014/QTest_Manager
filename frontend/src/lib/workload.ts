// Phase 6 (ADR-158): reading one cell of the workload table.

/** Words for a week that needs a look, or null: planned over capacity, or logged over what was planned. */
export function loadStatus(allocated: number, logged: number, capacity: number): string | null {
  if (allocated > capacity) return 'Over capacity'
  if (allocated > 0 && logged > allocated) return 'Over plan'
  return null
}
