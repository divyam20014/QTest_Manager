import type { ReportDefinition } from '@/api/reportBuilder'

// 3.10: ready-made reports for the Report builder. Each one is an ordinary report definition, so it can be
// run in one click and then changed under "Advanced" or saved under a name.
export interface ReportPreset {
  key: string
  label: string
  description: string
  definition: ReportDefinition
}

export const REPORT_PRESETS: ReportPreset[] = [
  {
    key: 'defects-by-severity',
    label: 'Defects by severity',
    description: 'How many defects there are at each severity.',
    definition: { source: 'defects', fields: [], filters: [], group_by: ['severity'], sort: null },
  },
  {
    key: 'defects-by-status',
    label: 'Defects by status',
    description: 'Where defects are in their life cycle.',
    definition: { source: 'defects', fields: [], filters: [], group_by: ['status'], sort: null },
  },
  {
    key: 'defects-by-release',
    label: 'Defects by release',
    description: 'Defects grouped by the release that fixes them.',
    definition: { source: 'defects', fields: [], filters: [], group_by: ['release'], sort: null },
  },
  {
    key: 'run-summary',
    label: 'Run summary',
    description: 'Every test run with its passed and failed cases, newest first.',
    definition: {
      source: 'test_runs',
      fields: ['name', 'run_type', 'status', 'total_cases', 'passed_cases', 'failed_cases'],
      filters: [],
      group_by: [],
      sort: { field: 'created_at', dir: 'desc' },
    },
  },
  {
    key: 'cases-by-priority',
    label: 'Test cases by priority',
    description: 'How many test cases there are at each priority.',
    definition: { source: 'test_cases', fields: [], filters: [], group_by: ['priority'], sort: null },
  },
]
