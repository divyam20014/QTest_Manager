import { type HTMLAttributes, forwardRef } from 'react'

import { cn } from '@/lib/utils'

/**
 * The one card surface (ADR-201, refined by ADR-211): 1px border, soft shadow. `interactive` is for a
 * summary card that is a single link (KPI tiles): padding, a 2px lift with a deeper shadow and
 * brand border on hover (`qth-lift`, ADR-211), and a pressed tint.
 */
export const Card = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement> & { interactive?: boolean }>(
  ({ className, interactive, ...props }, ref) => (
    <div
      ref={ref}
      data-interactive={interactive ? '' : undefined}
      className={cn(
        'rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-card)]',
        interactive &&
          'flex cursor-pointer flex-col gap-2 p-4 qth-lift active:translate-y-0 active:bg-[var(--muted)] motion-reduce:transition-none sm:p-5',
        className,
      )}
      {...props}
    />
  ),
)
Card.displayName = 'Card'

export const CardHeader = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement>>(
  ({ className, ...props }, ref) => (
    <div ref={ref} className={cn('flex flex-col gap-1 p-4', className)} {...props} />
  ),
)
CardHeader.displayName = 'CardHeader'

// UX-023: the heading level is configurable (default h2, since every page has
// one h1 and card titles are its direct sections). `as="h1"` is for the
// standalone sign-in style screens whose card IS the page. Use `as="h3"` for a card
// nested under another section heading so levels never skip.
export const CardTitle = forwardRef<
  HTMLHeadingElement,
  HTMLAttributes<HTMLHeadingElement> & { as?: 'h1' | 'h2' | 'h3' | 'h4' }
>(({ className, as: Tag = 'h2', ...props }, ref) => (
  <Tag ref={ref} className={cn('text-sm font-semibold text-[var(--muted-foreground)]', className)} {...props} />
))
CardTitle.displayName = 'CardTitle'

export const CardContent = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement>>(
  ({ className, ...props }, ref) => <div ref={ref} className={cn('p-4 pt-0', className)} {...props} />,
)
CardContent.displayName = 'CardContent'
