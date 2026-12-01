import { ChevronRight } from 'lucide-react'

import type { Hierarchy } from '@/api/repository'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'

import type { Position } from './scope'

function pathLabel<T extends { id: string; name: string; parent_id: string | null }>(
  all: T[],
  node: T,
): string {
  const names = [node.name]
  let parent = node.parent_id
  while (parent) {
    const up = all.find((n) => n.id === parent)
    if (!up) break
    names.unshift(up.name)
    parent = up.parent_id
  }
  return names.join(' › ')
}

/** Domain, then a product of it, then a module of that product. Choosing a higher level clears
 * the lower ones, so the three never disagree (the API refuses a mismatch anyway). Under the
 * three lists the chosen location is written out in full, wrapping, so a long name that a list
 * has to shorten can still be read. */
export function PositionPicker({
  hierarchy,
  value,
  onChange,
  idPrefix,
}: {
  hierarchy: Hierarchy
  value: Position
  onChange: (next: Position) => void
  idPrefix: string
}) {
  const products = hierarchy.products.filter((p) => p.domain_id === value.domainId)
  const modules = hierarchy.modules.filter((m) => m.product_id === value.productId)
  const domain = hierarchy.domains.find((d) => d.id === value.domainId)
  const product = hierarchy.products.find((p) => p.id === value.productId)
  const module = hierarchy.modules.find((m) => m.id === value.moduleId)
  const trail = [
    domain?.name,
    product ? pathLabel(hierarchy.products, product) : undefined,
    module ? pathLabel(hierarchy.modules, module) : undefined,
  ].filter((n): n is string => !!n)
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="grid gap-3 md:grid-cols-3">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={`${idPrefix}-domain`}>Domain</Label>
          <Select
            id={`${idPrefix}-domain`}
            value={value.domainId}
            onChange={(e) => onChange({ domainId: e.target.value, productId: '', moduleId: '' })}
          >
            <option value="">Unclassified</option>
            {hierarchy.domains.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={`${idPrefix}-product`}>Product</Label>
          <Select
            id={`${idPrefix}-product`}
            value={value.productId}
            disabled={!value.domainId}
            onChange={(e) => onChange({ ...value, productId: e.target.value, moduleId: '' })}
          >
            <option value="">{value.domainId ? 'None' : 'Choose a domain first'}</option>
            {products.map((p) => (
              <option key={p.id} value={p.id}>
                {pathLabel(hierarchy.products, p)}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor={`${idPrefix}-module`}>Module</Label>
          <Select
            id={`${idPrefix}-module`}
            value={value.moduleId}
            disabled={!value.productId}
            onChange={(e) => onChange({ ...value, moduleId: e.target.value })}
          >
            <option value="">{value.productId ? 'None' : 'Choose a product first'}</option>
            {modules.map((m) => (
              <option key={m.id} value={m.id}>
                {pathLabel(hierarchy.modules, m)}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {trail.length > 0 && (
        <p
          aria-label="Chosen location"
          className="flex min-w-0 flex-wrap items-center gap-x-1 gap-y-0.5 text-xs text-[var(--muted-foreground)]"
        >
          {trail.map((name, i) => (
            <span key={i} className="inline-flex min-w-0 items-center gap-1">
              {i > 0 && <ChevronRight className="size-3 shrink-0" aria-hidden="true" />}
              <span className="break-words [overflow-wrap:anywhere]">{name}</span>
            </span>
          ))}
        </p>
      )}
    </div>
  )
}
