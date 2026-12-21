/** A highlighted region of a screenshot, as percentages of the image. */
export interface Callout {
  x: number
  y: number
  w: number
  h: number
  label: string
}

export interface WalkthroughStep {
  id: string
  image: string
  width: number
  height: number
  alt: string
  title: string
  body: string
  scope?: string
  callouts: Callout[]
}

/** Every callout was placed by measuring the real screenshot in
 * /public/marketing, so each ring sits on the UI element its label names. */
export const WALKTHROUGH_STEPS: WalkthroughStep[] = [
  {
    id: 'dashboard',
    image: '/marketing/dashboard.jpg',
    width: 1440,
    height: 900,
    alt: 'Q-Vera dashboard with project, test case and defect counts, an execution pass-rate gauge and a list of critical items needing attention',
    title: 'Start with the big picture',
    body: 'The dashboard shows testing status and project health across every project at a glance.',
    scope: 'Sample data · all projects',
    callouts: [
      { x: 19.0, y: 18.6, w: 18.8, h: 14.7, label: 'Execution pass rate across all executed steps' },
      { x: 19.0, y: 72.8, w: 38.6, h: 27.2, label: 'Critical defects that need attention first' },
    ],
  },
  {
    id: 'traceability',
    image: '/marketing/traceability.jpg',
    width: 1440,
    height: 900,
    alt: 'Q-Vera requirements traceability matrix with linked test cases, passed, failed, blocked and not-executed counts and coverage per requirement',
    title: 'Trace requirements to test results',
    body: 'Every requirement is linked to the test cases that verify it, with the latest results rolled up.',
    scope: 'Sample data · one project',
    callouts: [
      { x: 89.9, y: 54.7, w: 7.8, h: 45.3, label: 'Coverage for each requirement' },
      { x: 19.0, y: 34.7, w: 78.7, h: 9.8, label: 'Overall coverage: requirements with at least one linked test' },
    ],
  },
  {
    id: 'repository',
    image: '/marketing/repository.jpg',
    width: 1440,
    height: 900,
    alt: 'Q-Vera test repository with search and filters, saved filters, column controls and test cases across projects with status, priority and assignee',
    title: 'Keep every test case in one repository',
    body: 'Search and filter across projects, save views and choose columns. Each case moves through review before it is approved.',
    scope: 'Sample data · all projects',
    callouts: [
      { x: 19.0, y: 17.6, w: 78.7, h: 10.9, label: 'Search, filter, save views and choose columns' },
      { x: 83.9, y: 31.1, w: 9.5, h: 68.9, label: 'The latest execution status of every case' },
    ],
  },
  {
    id: 'run',
    image: '/marketing/run-detail.jpg',
    width: 1440,
    height: 900,
    alt: 'Q-Vera test run for a sprint regression listing test cases with status, step progress and an assignee for each',
    title: 'Plan a run and assign the work',
    body: 'Group test cases into a run, such as a sprint regression, and assign each case to a tester.',
    scope: 'Sample data · one project',
    callouts: [
      { x: 19.0, y: 23.9, w: 78.7, h: 9.5, label: 'An active regression run, with controls to add cases, pause or finish' },
      { x: 61.0, y: 40.0, w: 10.0, h: 60.0, label: 'Each test case is assigned to a team member' },
    ],
  },
  {
    id: 'execution',
    image: '/marketing/execution.jpg',
    width: 1440,
    height: 900,
    alt: 'Q-Vera execution console with a run case list, step-by-step instructions with expected results, and pass, fail, N/A and block buttons',
    title: 'Execute step by step',
    body: 'Work through each step against its expected result, and record the outcome as you go.',
    scope: 'Sample data · one test case',
    callouts: [
      { x: 39.0, y: 27.2, w: 36.5, h: 20.4, label: 'Each step shows its expected result, with attachments and comments' },
      { x: 53.1, y: 89.6, w: 22.6, h: 3.8, label: 'Pass, fail, N/A or block the step, with keyboard shortcuts' },
    ],
  },
  {
    id: 'defects',
    image: '/marketing/defects.jpg',
    width: 1440,
    height: 900,
    alt: 'Q-Vera defect list with filters and severity, priority, status and reporter columns',
    title: 'Track defects from report to close',
    body: 'Log defects with severity and priority, and move each one through a controlled status workflow.',
    scope: 'Sample data · all projects',
    callouts: [
      { x: 19.0, y: 17.6, w: 78.7, h: 10.9, label: 'Filter by status, severity, reporter and date' },
      { x: 48.6, y: 31.1, w: 16.7, h: 68.9, label: 'Severity, priority and status for every defect' },
    ],
  },
  {
    id: 'readiness',
    image: '/marketing/readiness.jpg',
    width: 1136,
    height: 462,
    alt: 'Q-Vera release readiness with test cases, execution completion, pass rate, requirement coverage and open defects by severity, beside workload and flaky tests',
    title: 'Bring it together for release decisions',
    body: 'Release readiness reports execution completion, pass rate, requirement coverage and open defects by severity. The release decision stays with your team.',
    scope: 'Sample data · one project',
    callouts: [
      { x: 0.2, y: 0.5, w: 32.0, h: 98.0, label: 'Readiness evidence for one project' },
      { x: 67.8, y: 0.5, w: 32.0, h: 98.0, label: 'Tests whose results keep flipping' },
    ],
  },
]
