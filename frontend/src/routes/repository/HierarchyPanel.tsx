import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'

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

/** Domain > Product > Sub-product, with Module > Submodule under a product. */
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
      if (action.kind === 'domain') return deleteDomain(action.id)
      if (action.kind === 'product') return deleteProduct(action.id)
      return deleteModule(action.id)
    },
    onSuccess: () => {
      refresh()
      if (action?.type === 'delete' && 'id' in scope && scope.id === action.id) onScope({ kind: 'all' })
      showToast('success', 'Deleted')
      close()
    },
    onError: (err) => {
      showToast('error', err instanceof ApiError ? err.message : 'Could not delete')
      close()
    },
  })

  const row = (
    label: string,
    count: number,
    target: Scope,
    depth: number,
    controls: React.ReactNode,
  ) => {
    const active = sameScope(scope, target)
    return (
      <li key={'id' in target ? target.id : target.kind}>
        <div
          className={cn(
            'group flex min-h-9 items-center gap-1 rounded-md pr-1 text-sm',
            active ? 'bg-[var(--muted)] font-medium' : 'hover:bg-[var(--muted)]/60',
          )}
          style={{ paddingLeft: `${depth * 14 + 4}px` }}
        >
          <button
            type="button"
            className="flex min-h-9 flex-1 items-center justify-between gap-2 text-left max-md:min-h-11"
            aria-current={active ? 'true' : undefined}
            onClick={() => onScope(target)}
          >
            <span className="truncate">{label}</span>
            <span className="text-xs tabular-nums text-[var(--muted-foreground)]">{count}</span>
          </button>
          {controls}
        </div>
      </li>
    )
  }

  const iconButton = (label: string, icon: React.ReactNode, onClick: () => void) => (
    <button
      type="button"
      aria-label={label}
      title={label}
      className="inline-flex size-7 items-center justify-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)] max-md:size-11"
      onClick={onClick}
    >
      {icon}
    </button>
  )

  const moduleRows = (productId: string, parentId: string | null, depth: number): React.ReactNode[] =>
    hierarchy.modules
      .filter((m) => m.product_id === productId && m.parent_id === parentId)
      .flatMap((m) => [
        row(
          m.name,
          m.case_count,
          { kind: 'module', id: m.id },
          depth,
          <>
            {canCreate &&
              iconButton(`Add submodule to ${m.name}`, <Plus className="size-3.5" aria-hidden="true" />, () =>
                setAction({ type: 'create', kind: 'module', parentLabel: m.name, productId, parentId: m.id }),
              )}
            {canEdit && (
              <>
                {iconButton(`Rename ${m.name}`, <Pencil className="size-3.5" aria-hidden="true" />, () => {
                  setName(m.name)
                  setAction({ type: 'rename', kind: 'module', id: m.id, current: m.name })
                })}
                {iconButton(`Delete ${m.name}`, <Trash2 className="size-3.5" aria-hidden="true" />, () =>
                  setAction({ type: 'delete', kind: 'module', id: m.id, name: m.name }),
                )}
              </>
            )}
          </>,
        ),
        ...moduleRows(productId, m.id, depth + 1),
      ])

  const productRows = (domainId: string, parentId: string | null, depth: number): React.ReactNode[] =>
    hierarchy.products
      .filter((p) => p.domain_id === domainId && p.parent_id === parentId)
      .flatMap((p) => [
        row(
          p.name,
          p.case_count,
          { kind: 'product', id: p.id },
          depth,
          <>
            {canCreate && (
              <>
                {iconButton(`Add sub-product to ${p.name}`, <Plus className="size-3.5" aria-hidden="true" />, () =>
                  setAction({ type: 'create', kind: 'product', parentLabel: p.name, domainId, parentId: p.id }),
                )}
                {iconButton(`Add module to ${p.name}`, <span className="text-xs font-semibold">M+</span>, () =>
                  setAction({ type: 'create', kind: 'module', parentLabel: p.name, productId: p.id }),
                )}
              </>
            )}
            {canEdit && (
              <>
                {iconButton(`Rename ${p.name}`, <Pencil className="size-3.5" aria-hidden="true" />, () => {
                  setName(p.name)
                  setAction({ type: 'rename', kind: 'product', id: p.id, current: p.name })
                })}
                {iconButton(`Delete ${p.name}`, <Trash2 className="size-3.5" aria-hidden="true" />, () =>
                  setAction({ type: 'delete', kind: 'product', id: p.id, name: p.name }),
                )}
              </>
            )}
          </>,
        ),
        ...moduleRows(p.id, null, depth + 1),
        ...productRows(domainId, p.id, depth + 1),
      ])

  const title =
    action?.type === 'create'
      ? `Add ${KIND_LABEL[action.kind]} to ${action.parentLabel || 'the repository'}`
      : action?.type === 'rename'
        ? `Rename ${KIND_LABEL[action.kind]}`
        : ''

  return (
    <nav aria-label="Repository structure" className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Structure</h2>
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
      <ul className="flex flex-col gap-0.5">
        {row('All test cases', total, { kind: 'all' }, 0, null)}
        {hierarchy.domains.flatMap((d) => [
          row(
            d.name,
            d.case_count,
            { kind: 'domain', id: d.id },
            0,
            <>
              {canCreate &&
                iconButton(`Add product to ${d.name}`, <Plus className="size-3.5" aria-hidden="true" />, () =>
                  setAction({ type: 'create', kind: 'product', parentLabel: d.name, domainId: d.id }),
                )}
              {canEdit && (
                <>
                  {iconButton(`Rename ${d.name}`, <Pencil className="size-3.5" aria-hidden="true" />, () => {
                    setName(d.name)
                    setAction({ type: 'rename', kind: 'domain', id: d.id, current: d.name })
                  })}
                  {iconButton(`Delete ${d.name}`, <Trash2 className="size-3.5" aria-hidden="true" />, () =>
                    setAction({ type: 'delete', kind: 'domain', id: d.id, name: d.name }),
                  )}
                </>
              )}
            </>,
          ),
          ...productRows(d.id, null, 1),
        ])}
        {hierarchy.unclassified_count > 0 &&
          row('Unclassified', hierarchy.unclassified_count, { kind: 'unclassified' }, 0, null)}
      </ul>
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
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="repo-node-name">Name</Label>
            <Input
              id="repo-node-name"
              autoFocus
              required
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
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
        title={action?.type === 'delete' ? `Delete ${KIND_LABEL[action.kind]} "${action.name}"?` : ''}
        description="Only an empty one can be deleted. Move its test cases and anything under it first."
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        onConfirm={() => remove.mutate()}
        onClose={close}
      />
    </nav>
  )
}
