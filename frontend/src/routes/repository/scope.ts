// Shared by the repository screens (kept out of the component files so they stay components-only).

export type Scope =
  | { kind: 'all' }
  | { kind: 'unclassified' }
  | { kind: 'domain' | 'product' | 'module'; id: string }

export function sameScope(a: Scope, b: Scope): boolean {
  return a.kind === b.kind && ('id' in a ? 'id' in b && a.id === b.id : !('id' in b))
}

export interface Position {
  domainId: string
  productId: string
  moduleId: string
}

export const NO_POSITION: Position = { domainId: '', productId: '', moduleId: '' }

/** The scope as one URL value: "all", "unclassified" or "domain:<id>" (ADR-186). */
export function encodeScope(scope: Scope): string {
  return 'id' in scope ? `${scope.kind}:${scope.id}` : scope.kind
}

export function parseScope(value: string): Scope {
  if (value === 'unclassified') return { kind: 'unclassified' }
  const [kind, id] = value.split(':')
  if ((kind === 'domain' || kind === 'product' || kind === 'module') && id) return { kind, id }
  return { kind: 'all' }
}
