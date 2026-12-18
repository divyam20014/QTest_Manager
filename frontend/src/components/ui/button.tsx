import { type ButtonHTMLAttributes, forwardRef } from 'react'
import { Loader2 } from 'lucide-react'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '@/lib/utils'

export const buttonVariants = cva(
  [
    'inline-flex items-center justify-center gap-2 rounded-[var(--radius-control)] text-sm font-semibold transition-[background-color,box-shadow,transform,filter] duration-[var(--motion-base)] ease-[var(--ease-out)] active:scale-[0.97] motion-reduce:active:scale-100 disabled:pointer-events-none disabled:opacity-50',
    // Visible focus-visible outline on every variant.
    'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]',
    // Mobile redesign Phase 2: 44px minimum touch target on phones, whatever
    // the size variant (desktop sizes are untouched).
    'max-md:min-h-11',
  ].join(' '),
  {
    variants: {
      variant: {
        // Phone primary: 48px (min-h-12) -- the one primary action per screen is the
        // biggest target; every other variant stays at the shared 44px floor.
        default:
          'bg-[image:var(--gradient-brand)] text-white shadow-[0_1px_2px_rgb(18_20_43/0.2),inset_0_1px_0_rgb(255_255_255/0.18)] hover:brightness-110 hover:shadow-[0_6px_18px_-4px_rgb(79_70_229/0.55)] max-md:min-h-12',
        outline:
          'border border-[var(--border-strong)]/40 bg-[var(--surface)] shadow-[var(--shadow-sm)] hover:border-[var(--primary)] hover:text-[var(--primary)] active:bg-[var(--muted)]',
        destructive: 'bg-[var(--destructive)] text-[var(--destructive-foreground)] hover:brightness-110 active:brightness-95',
        // Solid positive action (Execution Console "Pass"), AA text on the green in both themes.
        success:
          ' bg-[var(--success-solid)] text-[var(--success-solid-foreground)] hover:opacity-90',
        ghost: 'hover:bg-[var(--muted)] active:bg-[var(--muted)]',
      },
      size: {
        default: 'h-9 px-4 py-2',
        sm: 'h-8 px-3',
        lg: 'h-10 px-6',
        // Design system Phase B: square icon-only button. ALWAYS pass an
        // aria-label. 44px on phones via the shared max-md:min-h-11 plus width.
        icon: 'size-9 p-0 max-md:min-w-11',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
)

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  /**
   * Pending state: shows a spinner, sets aria-busy, disables the button and keeps the
   * label (and so the width) unchanged. Use for mutation submit buttons.
   */
  loading?: boolean
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, loading, disabled, children, ...props }, ref) => (
    <button
      ref={ref}
      className={cn(buttonVariants({ variant, size }), className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading && <Loader2 aria-hidden="true" className="size-4 shrink-0 animate-spin motion-reduce:animate-none" />}
      {children}
    </button>
  ),
)
Button.displayName = 'Button'
