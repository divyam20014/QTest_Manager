import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { GLOSSARY, glossaryDefinition } from '@/lib/glossary'
import { InfoRow } from '@/routes/execution/console/consoleShared'
import { GlossaryTerm } from './GlossaryTerm'

describe('glossary (3.11)', () => {
  it('defines the eight terms the audit named, each in a sentence or two', () => {
    const terms = GLOSSARY.map((g) => g.term)
    for (const t of [
      'Allocation',
      'Allocation group',
      'Quarantine',
      'Global Library',
      'Repository version',
      'Traceability matrix',
      'Shared steps',
      'Run case',
    ]) {
      expect(terms).toContain(t)
    }
    for (const g of GLOSSARY) expect(g.definition.length).toBeGreaterThan(20)
  })

  it('looks a term up ignoring case and a trailing plural s', () => {
    expect(glossaryDefinition('quarantined')).toBeUndefined()
    expect(glossaryDefinition('run cases')).toBe(glossaryDefinition('Run case'))
    expect(glossaryDefinition('ALLOCATION')).toBe(glossaryDefinition('Allocation'))
    expect(glossaryDefinition('Severity')).toBeUndefined()
  })
})

describe('GlossaryTerm', () => {
  it('shows the definition to keyboard and screen-reader users through the term', () => {
    render(<GlossaryTerm term="Quarantine">Quarantine</GlossaryTerm>)
    const trigger = screen.getByText('Quarantine', { selector: 'span[tabindex]' })
    expect(trigger).toHaveAttribute('tabindex', '0')
    expect(screen.getByRole('tooltip', { hidden: true })).toHaveTextContent(/flaky|unreliable|out of runs/i)
  })

  it('renders an unknown term as plain text, with no tooltip', () => {
    render(<GlossaryTerm term="Severity">Severity</GlossaryTerm>)
    expect(screen.queryByRole('tooltip', { hidden: true })).toBeNull()
  })

  it('explains the label of a details row automatically when the label is a glossary term', () => {
    render(
      <dl>
        <InfoRow label="Repository version" value="v2" />
        <InfoRow label="Assignee" value="Ada" />
      </dl>,
    )
    expect(screen.getAllByRole('tooltip', { hidden: true })).toHaveLength(1)
  })
})
