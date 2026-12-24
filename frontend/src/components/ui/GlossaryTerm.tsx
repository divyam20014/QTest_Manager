import type { ReactNode } from 'react'

import { glossaryDefinition } from '@/lib/glossary'
import { Tooltip } from './tooltip'

/**
 * 3.11: shows a short explanation of a product word (Allocation, Quarantine...) on hover and on keyboard
 * focus. A word that is not in the glossary renders as plain text, so it is safe to wrap any label.
 */
export function GlossaryTerm({ term, children }: { term: string; children: ReactNode }) {
  const definition = glossaryDefinition(term)
  if (!definition) return <>{children}</>
  return (
    <Tooltip content={definition} wide>
      <span tabIndex={0} className="cursor-help underline decoration-dotted underline-offset-2">
        {children}
      </span>
    </Tooltip>
  )
}
