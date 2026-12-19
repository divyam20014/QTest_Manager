import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'

/**
 * Renders overlays (dialogs, drawers, context menus) directly under <body>. A `position: fixed`
 * overlay is positioned against the nearest ancestor that has a transform, filter or backdrop-filter
 * (the sticky top bar, a lifted card, an animating page wrapper), which clipped and offset pop-ups
 * that were opened from inside such an element. Under <body> nothing can capture it.
 */
export function Portal({ children }: { children: ReactNode }) {
  if (typeof document === 'undefined') return null
  return createPortal(children, document.body)
}
