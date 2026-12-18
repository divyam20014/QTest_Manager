import { useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Pencil, Plus, Search, Trash2 } from 'lucide-react'

import { ApiError } from '@/api/client'
import {
  createDomain,
  createModule,
  createProduct,
  deleteDomain,
  deleteModule,
  deleteProduct,
  renameDomain,
  renameModule,
  renameProduct,
  type Hierarchy,
} from '@/api/repository'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useToast } from '@/lib/toast'
import { cn } from '@/lib/utils'

import { sameScope, type Scope } from './scope'

type NodeKind = 'domain' | 'product' | 'module'

type Action =
  | { type: 'create'; kind: NodeKind; parentLabel: string; domainId?: string; productId?: string; parentId?: string }
  | { type: 'rename'; kind: NodeKind; id: string; current: string }
  | { type: 'delete'; kind: NodeKind; id: string; name: string }

const KIND_LABEL: Record<NodeKind, string> = { domain: 'domain', product: 'product', module: 'module' }
const NAME_MAX = 120
// A name this long is shortened where it is only a label; the full name is always in the tooltip.
const SHORT = 60
// Deeper levels share the same indent so a deep path never squeezes the name out of the row.
const MAX_INDENT_LEVELS = 5
// The filter is only worth its space once the structure has some size.
const FILTER_FROM = 8

const shorten = (name: string) => (name.length > SHORT ? `${name.slice(0, SHORT - 1)}…` : name)

/** Domain > Product > Sub-product, with Module > Submodule under a product. A long name wraps
 * onto a second line (then ends in an ellipsis) inside its own row and never runs under the
 * counts or the row's buttons; the full name is the tooltip. Levels fold, and a filter finds a
 * name in a large structure. */
export function HierarchyPanel({
  hierarchy,
  scope,
  onScope,
  canCreate,
  canEdit,
  total,
}: {
  hierarchy: Hierarchy
  scope: Scope
  onScope: (scope: Scope) => void
  canCreate: boolean
  canEdit: boolean
  total: number
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [action, setAction] = useState<Action | null>(null)
  const [name, setName] = useState('')
  const [folded, setFolded] = useState<Set<string>>(new Set())
  const [query, setQuery] = useState('')

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['repo-hierarchy'] })
  const close = () => {
    setAction(null)
    setName('')
  }

  const save = useMutation({
    mutationFn: async () => {
      if (!action) return
      const value = name.trim()
      if (action.type === 'create') {
        if (action.kind === 'domain') return createDomain({ name: value })
        if (action.kind === 'product')
          return createProduct({
            domain_id: action.domainId as string,
            parent_id: action.parentId ?? null,
            name: value,
          })
        return createModule({
          product_id: action.productId as string,
          parent_id: action.parentId ?? null,
          name: value,
        })
      }
      if (action.type === 'rename') {
        if (action.kind === 'domain') return renameDomain(action.id, value)
        if (action.kind === 'product') return renameProduct(action.id, value)
        return renameModule(action.id, value)
      }
    },
    onSuccess: () => {
      refresh()
      showToast('success', action?.type === 'create' ? 'Added' : 'Renamed')
      close()
    },
  })
  const saveError = save.error instanceof ApiError ? save.error.message : null

  const remove = useMutation({
    mutationFn: async () => {
      if (action?.type !== 'delete') return
      if (action.kind === 'domain') return deleteDomain(action.id, true)
      if (action.kind === 'product') return deleteProduct(action.id, true)
      return deleteModule(action.id, true)
    },
    onSuccess: () => {
      refresh()
      // The cases under the node are gone too.
      queryClient.invalidateQueries({ queryKey: ['repo-cases'] })
      if (action?.type === 'delete' && 'id' in scope && scope.id === action.id) onScope({ kind: 'all' })
      showToast('success', 'Deleted')
      close()
    },
    onError: (err) => {
      showToast('error', err instanceof ApiError ? err.message : 'Could not delete')
      close()
    },
  })

  // What a delete takes with it: the nodes under the one chosen, and its test cases (a node's own
  // count already includes everything placed under it).
  const impact = (kind: NodeKind, id: string): { nodes: number; cases: number } => {
    const underModule = (moduleId: string): number =>
      hierarchy.modules.filter((m) => m.parent_id === moduleId).reduce((n, m) => n + 1 + underModule(m.id), 0)
    const underProduct = (productId: string): number =>
      hierarchy.modules.filter((m) => m.product_id === productId).length +
      hierarchy.products.filter((p) => p.parent_id === productId).reduce((n, p) => n + 1 + underProduct(p.id), 0)
    if (kind === 'module') {
      return { nodes: underModule(id), cases: hierarchy.modules.find((m) => m.id === id)?.case_count ?? 0 }
    }
    if (kind === 'product') {
      return { nodes: underProduct(id), cases: hierarchy.products.find((p) => p.id === id)?.case_count ?? 0 }
    }
    const products = hierarchy.products.filter((p) => p.domain_id === id)
    const nodes = products.length + hierarchy.modules.filter((m) => products.some((p) => p.id === m.product_id)).length
    return { nodes, cases: hierarchy.domains.find((d) => d.id === id)?.case_count ?? 0 }
  }
  const deleteImpact = action?.type === 'delete' ? impact(action.kind, action.id) : null
  const deleteSummary = (name: string) => {
    if (!deleteImpact) return ''
    const parts: string[] = []
    if (deleteImpact.nodes) parts.push(`${deleteImpact.nodes} item${deleteImpact.nodes === 1 ? '' : 's'} under it`)
    if (deleteImpact.cases) parts.push(`${deleteImpact.cases} test case${deleteImpact.cases === 1 ? '' : 's'}`)
    const takes = parts.length ? `This also deletes ${parts.join(' and ')}.` : 'It is empty.'
    return `${name.length > SHORT ? `${name} — ` : ''}${takes} This cannot be undone from the app.`
  }

  const q = query.trim().toLowerCase()
  const nodeCount = hierarchy.domains.length + hierarchy.products.length + hierarchy.modules.length

  // With a filter, a node is shown when its own name or the name of something under it matches,
  // so the path to a match is always visible; the folds are ignored meanwhile.
  const shown = useMemo(() => {
    if (!q) return null
    const keep = new Set<string>()
    const hit = (n: string) => n.toLowerCase().includes(q)
    const moduleHit = (id: string): boolean => {
      const m = hierarchy.modules.find((x) => x.id === id)
      if (!m) return false
      const below = hierarchy.modules.filter((x) => x.parent_id === id).map((x) => moduleHit(x.id))
      const mine = hit(m.name) || below.some(Boolean)
      if (mine) keep.add(id)
      return mine
    }
    const productHit = (id: string): boolean => {
      const p = hierarchy.products.find((x) => x.id === id)
      if (!p) return false
      const mods = hierarchy.modules
        .filter((x) => x.product_id === id && x.parent_id === null)
        .map((x) => moduleHit(x.id))
      const subs = hierarchy.products.filter((x) => x.parent_id === id).map((x) => productHit(x.id))
      const mine = hit(p.name) || mods.some(Boolean) || subs.some(Boolean)
      if (mine) keep.add(id)
      return mine
    }
    for (const d of hierarchy.domains) {
      const products = hierarchy.products.filter((p) => p.domain_id === d.id && p.parent_id === null)
      const below = products.map((p) => productHit(p.id))
      if (hit(d.name) || below.some(Boolean)) keep.add(d.id)
    }
    return keep
  }, [q, hierarchy])
  const visible = (id: string) => shown === null || shown.has(id)
  const open = (id: string) => shown !== null || !folded.has(id)
  const toggle = (id: string) =>
    setFolded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const allIds = [...hierarchy.domains, ...hierarchy.products, ...hierarchy.modules].map((n) => n.id)
  const anyOpen = allIds.some((id) => !folded.has(id))

  const row = (
    label: string,
    count: number,
    target: Scope,
    depth: number,
    controls: React.ReactNode,
    foldable?: { id: string; hasChildren: boolean },
  ) => {
    const active = sameScope(scope, target)
    const isOpen = foldable ? open(foldable.id) : true
    return (
      <li key={'id' in target ? target.id : target.kind}>
        <div
          className={cn(
            'group relative flex min-h-9 items-center gap-0.5 rounded-[var(--radius-control)] pr-1 text-sm max-md:flex-wrap',
            active ? 'bg-[var(--muted)] font-medium' : 'hover:bg-[var(--muted)]/60',
          )}
          style={{ paddingLeft: `${Math.min(depth, MAX_INDENT_LEVELS) * 12 + 2}px` }}
        >
          {foldable?.hasChildren ? (
            <button
              type="button"
              aria-label={`${isOpen ? 'Collapse' : 'Expand'} ${label}`}
              aria-expanded={isOpen}
              disabled={shown !== null}
              className="inline-flex size-6 shrink-0 items-center justify-center rounded-[var(--radius-control)] text-[var(--muted-foreground)] hover:bg-[var(--muted)] disabled:opacity-40 max-md:size-9"
              onClick={() => toggle(foldable.id)}
            >
              {isOpen ? (
                <ChevronDown className="size-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="size-3.5" aria-hidden="true" />
              )}
            </button>
          ) : (
            <span className="size-6 shrink-0 max-md:size-9" aria-hidden="true" />
          )}
          <button
            type="button"
            title={label}
            className="flex min-h-9 min-w-0 flex-1 items-center gap-2 py-1 text-left transition-colors hover:text-[var(--primary)] aria-[current=true]:font-semibold aria-[current=true]:text-[var(--primary)] max-md:min-h-11"
            aria-current={active ? 'true' : undefined}
            onClick={() => onScope(target)}
          >
            <span className="line-clamp-2 min-w-0 flex-1 break-words [overflow-wrap:anywhere]">{label}</span>
            <span className="shrink-0 text-xs tabular-nums text-[var(--muted-foreground)]">{count}</span>
          </button>
          {controls && (
            // Desktop: the buttons appear over the end of the row on hover or focus, so an idle
            // row gives its whole width to the name. Phone: they sit on their own line.
            <div
              className={cn(
                'flex shrink-0 items-center gap-0.5',
                'max-md:w-full max-md:justify-end',
                'md:absolute md:right-1 md:top-1/2 md:-translate-y-1/2 md:rounded-[var(--radius-control)] md:bg-[var(--muted)] md:shadow-sm',
                active ? 'md:opacity-100' : 'md:opacity-0',
                'md:group-focus-within:opacity-100 md:group-hover:opacity-100',
              )}
            >
              {controls}
            </div>
          )}
        </div>
      </li>
    )
  }

  const iconButton = (label: string, icon: React.ReactNode, onClick: () => void) => (
    <button
      type="button"
      aria-label={label}
      title={label}
      className="inline-flex size-7 items-center justify-center rounded-[var(--radius-control)] text-[var(--muted-foreground)] hover:bg-[var(--background)] hover:text-[var(--foreground)] max-md:size-11"
      onClick={onClick}
    >
      {icon}
    </button>
  )

  const moduleRows = (productId: string, parentId: string | null, depth: number): React.ReactNode[] =>
    hierarchy.modules
      .filter((m) => m.product_id === productId && m.parent_id === parentId && visible(m.id))
      .flatMap((m) => {
        const hasChildren = hierarchy.modules.some((x) => x.parent_id === m.id)
        return [
          row(
            m.name,
            m.case_count,
            { kind: 'module', id: m.id },
            depth,
            <>
              {canCreate &&
                iconButton(`Add submodule to ${shorten(m.name)}`, <Plus className="size-3.5" aria-hidden="true" />, () =>
                  setAction({ type: 'create', kind: 'module', parentLabel: m.name, productId, parentId: m.id }),
                )}
              {canEdit && (
                <>
                  {iconButton(`Rename ${shorten(m.name)}`, <Pencil className="size-3.5" aria-hidden="true" />, () => {
                    setName(m.name)
                    setAction({ type: 'rename', kind: 'module', id: m.id, current: m.name })
                  })}
                  {iconButton(`Delete ${shorten(m.name)}`, <Trash2 className="size-3.5" aria-hidden="true" />, () =>
                    setAction({ type: 'delete', kind: 'module', id: m.id, name: m.name }),
                  )}
                </>
              )}
            </>,
            { id: m.id, hasChildren },
          ),
          ...(open(m.id) ? moduleRows(productId, m.id, depth + 1) : []),
        ]
      })

  const productRows = (domainId: string, parentId: string | null, depth: number): React.ReactNode[] =>
    hierarchy.products
      .filter((p) => p.domain_id === domainId && p.parent_id === parentId && visible(p.id))
      .flatMap((p) => {
        const hasChildren =
          hierarchy.products.some((x) => x.parent_id === p.id) || hierarchy.modules.some((x) => x.product_id === p.id)
        return [
          row(
            p.name,
            p.case_count,
            { kind: 'product', id: p.id },
            depth,
            <>
              {canCreate && (
                <>
                  {iconButton(`Add sub-product to ${shorten(p.name)}`, <Plus className="size-3.5" aria-hidden="true" />, () =>
                    setAction({ type: 'create', kind: 'product', parentLabel: p.name, domainId, parentId: p.id }),
                  )}
                  {iconButton(`Add module to ${shorten(p.name)}`, <span className="text-xs font-semibold">M+</span>, () =>
                    setAction({ type: 'create', kind: 'module', parentLabel: p.name, productId: p.id }),
                  )}
                </>
              )}
              {canEdit && (
                <>
                  {iconButton(`Rename ${shorten(p.name)}`, <Pencil className="size-3.5" aria-hidden="true" />, () => {
                    setName(p.name)
                    setAction({ type: 'rename', kind: 'product', id: p.id, current: p.name })
                  })}
                  {iconButton(`Delete ${shorten(p.name)}`, <Trash2 className="size-3.5" aria-hidden="true" />, () =>
                    setAction({ type: 'delete', kind: 'product', id: p.id, name: p.name }),
                  )}
                </>
              )}
            </>,
            { id: p.id, hasChildren },
          ),
          ...(open(p.id) ? [...moduleRows(p.id, null, depth + 1), ...productRows(domainId, p.id, depth + 1)] : []),
        ]
      })

  const title =
    action?.type === 'create'
      ? `Add ${KIND_LABEL[action.kind]} to ${shorten(action.parentLabel) || 'the repository'}`
      : action?.type === 'rename'
        ? `Rename ${KIND_LABEL[action.kind]}`
        : ''
  const current = action?.type === 'rename' ? action.current : null

  return (
    <nav aria-label="Repository structure" className="flex min-w-0 flex-col gap-2 md:h-full md:min-h-0">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <h2 className="shrink-0 text-sm font-semibold">Structure</h2>
        <div className="flex min-w-0 flex-wrap items-center gap-1">
          {nodeCount > 0 && (
            <Button
              variant="ghost"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setFolded(anyOpen ? new Set(allIds) : new Set())}
              disabled={shown !== null}
            >
              {anyOpen ? 'Collapse all' : 'Expand all'}
            </Button>
          )}
          {canCreate && (
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setAction({ type: 'create', kind: 'domain', parentLabel: '' })}
            >
              <Plus aria-hidden="true" className="size-4" /> Domain
            </Button>
          )}
        </div>
      </div>
      {nodeCount >= FILTER_FROM && (
        <div className="relative">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--muted-foreground)]"
          />
          <Input
            type="search"
            aria-label="Find in the structure"
            placeholder="Find a domain, product or module"
            className="pl-8"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      )}
      <ul className="flex flex-col gap-0.5 md:min-h-0 md:flex-1 md:overflow-y-auto">
        {row('All test cases', total, { kind: 'all' }, 0, null)}
        {hierarchy.domains
          .filter((d) => visible(d.id))
          .flatMap((d) => {
            const hasChildren = hierarchy.products.some((p) => p.domain_id === d.id)
            return [
              row(
                d.name,
                d.case_count,
                { kind: 'domain', id: d.id },
                0,
                <>
                  {canCreate &&
                    iconButton(`Add product to ${shorten(d.name)}`, <Plus className="size-3.5" aria-hidden="true" />, () =>
                      setAction({ type: 'create', kind: 'product', parentLabel: d.name, domainId: d.id }),
                    )}
                  {canEdit && (
                    <>
                      {iconButton(`Rename ${shorten(d.name)}`, <Pencil className="size-3.5" aria-hidden="true" />, () => {
                        setName(d.name)
                        setAction({ type: 'rename', kind: 'domain', id: d.id, current: d.name })
                      })}
                      {iconButton(`Delete ${shorten(d.name)}`, <Trash2 className="size-3.5" aria-hidden="true" />, () =>
                        setAction({ type: 'delete', kind: 'domain', id: d.id, name: d.name }),
                      )}
                    </>
                  )}
                </>,
                { id: d.id, hasChildren },
              ),
              ...(open(d.id) ? productRows(d.id, null, 1) : []),
            ]
          })}
        {hierarchy.unclassified_count > 0 &&
          !q &&
          row('Unclassified', hierarchy.unclassified_count, { kind: 'unclassified' }, 0, null)}
      </ul>
      {q && shown !== null && shown.size === 0 && (
        <p className="text-xs text-[var(--muted-foreground)]">Nothing in the structure matches &quot;{query.trim()}&quot;.</p>
      )}
      {hierarchy.domains.length === 0 && (
        <p className="text-xs text-[var(--muted-foreground)]">
          No structure yet. Add a domain to organise test cases by domain, product and module.
        </p>
      )}

      <Dialog open={action?.type === 'create' || action?.type === 'rename'} onClose={close} title={title}>
        <form
          className="flex flex-col gap-4 text-sm"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          {current && (
            <p className="min-w-0 break-words text-xs text-[var(--muted-foreground)] [overflow-wrap:anywhere]">
              Current name: <span className="text-[var(--foreground)]">{current}</span>
            </p>
          )}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="repo-node-name">Name</Label>
            <Input
              id="repo-node-name"
              autoFocus
              required
              maxLength={NAME_MAX}
              aria-describedby="repo-node-name-count"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <p
              id="repo-node-name-count"
              className={cn(
                'text-right text-xs tabular-nums text-[var(--muted-foreground)]',
                name.length >= NAME_MAX && 'text-[var(--destructive)]',
              )}
            >
              {name.length}/{NAME_MAX}
            </p>
          </div>
          {saveError && (
            <p role="alert" className="text-xs text-[var(--destructive)]">
              {saveError}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" size="sm" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={save.isPending || !name.trim()}>
              {save.isPending ? 'Saving…' : action?.type === 'create' ? 'Add' : 'Rename'}
            </Button>
          </DialogFooter>
        </form>
      </Dialog>

      <ConfirmDialog
        open={action?.type === 'delete'}
        title={action?.type === 'delete' ? `Delete ${KIND_LABEL[action.kind]} "${shorten(action.name)}"?` : ''}
        description={action?.type === 'delete' ? deleteSummary(action.name) : ''}
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        onConfirm={() => remove.mutate()}
        onClose={close}
      />
    </nav>
  )
}
