/**
 * The views of the Reports page (ADR-191). They share one route and one filter bar and differ by `?view=`;
 * only the open view's data is requested.
 */
export const REPORT_VIEWS = [
  { key: 'execution', label: 'Execution' },
  { key: 'defects', label: 'Defects' },
  { key: 'quality', label: 'Quality' },
  { key: 'aggregate', label: 'Aggregate' },
] as const

export type ReportView = (typeof REPORT_VIEWS)[number]['key']

export const DEFAULT_REPORT_VIEW: ReportView = 'execution'

export function parseReportView(raw: string | null): ReportView {
  return REPORT_VIEWS.find((v) => v.key === raw)?.key ?? DEFAULT_REPORT_VIEW
}
