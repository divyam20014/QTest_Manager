import { type InputHTMLAttributes, forwardRef } from 'react'

import { cn } from '@/lib/utils'

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  ({ className, type, ...props }, ref) => (
    <input
      ref={ref}
      type={type}
      className={cn(
        // Dashboard redesign Phase 3: a light inset "well" (smallest
        // pressed token -- dense forms stay calm, this isn't the dramatic
        // Dashboard treatment) plus an outline-based focus state instead
        // of the old ring, since a box-shadow ring would visually fight
        // the new inset shadow (both animate the same CSS property).
        ' flex h-10 w-full rounded-[var(--radius-control)] border border-[var(--control-border,var(--border))] bg-[var(--surface)] px-3 py-1 text-sm transition-[border-color,box-shadow] duration-[var(--motion-base)] hover:border-[var(--primary)]',
        'placeholder:text-[var(--muted-foreground)] focus-visible:outline-2 focus-visible:outline-offset-1',
        'focus-visible:outline-[var(--ring)] disabled:cursor-not-allowed disabled:opacity-50',
        // Mobile redesign Phase 2: phone-size fields are 44px tall with 16px
        // text -- anything under 16px makes iOS Safari zoom the page on focus.
        'max-md:h-11 max-md:text-base',
        // Validation failed: red border (the message sits under the field).
        'aria-[invalid=true]:border-[var(--destructive)]',
        className,
      )}
      {...props}
    />
  ),
)
Input.displayName = 'Input'
