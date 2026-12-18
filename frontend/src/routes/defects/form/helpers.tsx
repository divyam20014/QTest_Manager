import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

export function omit<T extends object>(obj: T, key: keyof T): T {
  const next = { ...obj }
  delete next[key]
  return next
}

export function ReadOnly({ id, label, value, help }: { id: string; label: string; value: string; help?: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} readOnly value={value} aria-describedby={help ? `${id}-help` : undefined} className="bg-[var(--muted)]/40" />
      {help && (
        <p id={`${id}-help`} className="text-xs text-[var(--muted-foreground)]">
          {help}
        </p>
      )}
    </div>
  )
}
