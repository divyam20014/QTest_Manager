

export function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <dt className="text-[var(--muted-foreground)]">{label}</dt>
      <dd className="truncate text-right font-medium text-[var(--foreground)]">{value}</dd>
    </div>
  )
}
