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
 * the lower ones, so the three never disagree (the API refuses a mismatch anyway). */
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
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <div className="flex flex-col gap-1.5">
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
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${idPrefix}-product`}>Product</Label>
        <Select
          id={`${idPrefix}-product`}
          value={value.productId}
          disabled={!value.domainId}
          onChange={(e) => onChange({ ...value, productId: e.target.value, moduleId: '' })}
        >
          <option value="">None</option>
          {products.map((p) => (
            <option key={p.id} value={p.id}>
              {pathLabel(hierarchy.products, p)}
            </option>
          ))}
        </Select>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${idPrefix}-module`}>Module</Label>
        <Select
          id={`${idPrefix}-module`}
          value={value.moduleId}
          disabled={!value.productId}
          onChange={(e) => onChange({ ...value, moduleId: e.target.value })}
        >
          <option value="">None</option>
          {modules.map((m) => (
            <option key={m.id} value={m.id}>
              {pathLabel(hierarchy.modules, m)}
            </option>
          ))}
        </Select>
      </div>
    </div>
  )
}
