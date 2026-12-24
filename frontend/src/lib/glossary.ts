// 3.11: words the product uses that a new person may not know. Each is explained in a sentence or two, shown
// as a tooltip by `GlossaryTerm` and listed in the user guide's glossary. Keep both in step.
export interface GlossaryEntry {
  term: string
  definition: string
}

export const GLOSSARY: GlossaryEntry[] = [
  {
    term: 'Allocation',
    definition:
      'Handing a set of approved Test Library test cases to a project and its testers, with a plan and dates, so each tester gets run cases to work on.',
  },
  {
    term: 'Allocation group',
    definition:
      'The allocations made together when every tester does all of the cases: one allocation per tester, opened side by side so progress can be compared and cancelled as one.',
  },
  {
    term: 'Quarantine',
    definition:
      'Marking a flaky, unreliable test case so it can be left out of new runs without deleting it. Unquarantine it when it is trustworthy again.',
  },
  {
    term: 'Global Library',
    definition:
      'Test cases maintained by the platform and shared with organizations whose plan includes them. You read them and copy them into your own library; you cannot change the originals.',
  },
  {
    term: 'Repository version',
    definition:
      'The version of a Test Library case that a project copy was made from. It shows when the library has a newer approved version.',
  },
  {
    term: 'Traceability matrix',
    definition:
      'A grid that links each requirement to the test cases that cover it and the defects found, so you can see what is untested.',
  },
  {
    term: 'Shared steps',
    definition:
      'A named set of steps you write once and insert into several test cases. Each test case gets its own copy, so changing the shared set later does not change cases already written.',
  },
  {
    term: 'Run case',
    definition:
      'One test case inside one test run, with its own assignee, due date and result. Retesting makes a new run case; the earlier one is kept.',
  },
]

/** The definition for a label (ignoring case and a plural "s"), or undefined when the label is not a glossary term. */
export function glossaryDefinition(label: string): string | undefined {
  const key = label.trim().toLowerCase()
  const singular = key.endsWith('s') ? key.slice(0, -1) : key
  return GLOSSARY.find((g) => {
    const t = g.term.toLowerCase()
    return t === key || t === singular
  })?.definition
}
