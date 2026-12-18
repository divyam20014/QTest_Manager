import { type ReactNode } from 'react'

/** A titled run of related cards (ADR-191): the Fields tab is three of these instead of eleven loose cards. */
export function SettingsGroup({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <div>
        <h2 className="text-base font-semibold">{title}</h2>
        <p className="text-sm text-[var(--muted-foreground)]">{description}</p>
      </div>
      {children}
    </section>
  )
}
