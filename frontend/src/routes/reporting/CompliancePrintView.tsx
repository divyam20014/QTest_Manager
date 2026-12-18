import { ArrowLeft } from 'lucide-react'
import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import { fetchComplianceDetail } from '@/api/reporting'
import { NoAccess } from '@/components/NoAccess'
import { buttonVariants } from '@/components/ui/button'
import { DatePicker } from '@/components/ui/date-picker'
import { useAuth } from '@/lib/auth'
import { canAccessPath } from '@/lib/routeAccess'
import { cn } from '@/lib/utils'
import { STATUS_DISPLAY } from '@/routes/testcases/statusDisplay'

export function CompliancePrintView() {
  const { user } = useAuth()
  const [periodFrom, setPeriodFrom] = useState('')
  const [periodTo, setPeriodTo] = useState('')
  // Same rule as the sidebar entry and the route table (report.compliance_export).
  const canView = canAccessPath(user, '/reporting/print')

  const reportQuery = useQuery({
    queryKey: ['reports', 'compliance-detail', periodFrom, periodTo],
    queryFn: () =>
      fetchComplianceDetail({
        periodFrom: periodFrom ? new Date(periodFrom).toISOString() : undefined,
        periodTo: periodTo ? new Date(periodTo).toISOString() : undefined,
      }),
    enabled: canView,
  })

  if (!canView)
    return (
      <main id="main-content">
        <NoAccess />
      </main>
    )

  const report = reportQuery.data

  // A sheet of paper: fixed white/black on screen too, whatever the app theme (the
  // report is a document to print, and black text on the dark theme was unreadable).
  return (
    <main
      id="main-content"
      className="compliance-print mx-auto min-h-svh max-w-4xl bg-white p-6 text-black"
    >
      <style>{`
        @media print {
          .no-print { display: none !important; }
          body { background: white !important; }
          .compliance-print { color: #000 !important; max-width: 100% !important; }
          .compliance-print table { break-inside: avoid; }
          .compliance-print section { break-inside: avoid-page; overflow: visible !important; }
        }
        /* A wide table scrolls inside the sheet on a phone instead of spilling off it. */
        .compliance-print section { overflow-x: auto; }
        .compliance-print table { width: 100%; border-collapse: collapse; font-size: 12px; }
        .compliance-print th, .compliance-print td {
          border: 1px solid #000; padding: 4px 8px; text-align: left;
        }
        .compliance-print th { background: #e5e5e5; }
      `}</style>

      <div className="no-print mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-neutral-300 pb-4">
        <div>
          <Link to="/reporting" className="text-xs text-neutral-700 hover:underline">
            <ArrowLeft aria-hidden="true" className="mr-1 inline size-3.5" />Back to Reporting
          </Link>
          <h1 className="text-lg font-semibold">Compliance Report (Print / PDF)</h1>
        </div>
        <div className="flex items-center gap-2">
          <DatePicker
            aria-label="Period from"
            value={periodFrom}
            onChange={(e) => setPeriodFrom(e.target.value)}
            className="w-40 border-neutral-400 bg-white text-black"
          />
          <DatePicker
            aria-label="Period to"
            value={periodTo}
            onChange={(e) => setPeriodTo(e.target.value)}
            className="w-40 border-neutral-400 bg-white text-black"
          />
          <button
            type="button"
            onClick={() => window.print()}
            className={cn(
              buttonVariants({ variant: 'outline' }),
              'border-neutral-400 bg-white text-black hover:bg-neutral-100 hover:text-black',
            )}
          >
            Print / Save as PDF
          </button>
        </div>
      </div>

      {!report ? (
        <LoadingBlock label="Loading compliance report…" />
      ) : (
        <>
          <header className="mb-6">
            <h1 className="text-xl font-bold">{report.tenant_name} — Compliance Report</h1>
            <p>Generated: {new Date(report.generated_at).toLocaleString()}</p>
            <p>Reporting Officer: {report.reporting_officer_name} ({report.reporting_officer_email})</p>
            <p>
              Reporting Period: {report.period_from ? new Date(report.period_from).toLocaleDateString() : 'All time'}
              {' '}to{' '}
              {report.period_to ? new Date(report.period_to).toLocaleDateString() : 'present'}
            </p>
          </header>

          <section className="mb-6" tabIndex={0} aria-label="Summary">
            <h2 className="mb-2 text-base font-semibold">Summary</h2>
            <table>
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Domain</th>
                  <th>Total Test Cases</th>
                  <th>Approved</th>
                  <th>Draft</th>
                  <th>Ready for Review</th>
                  <th>Open Defects</th>
                  <th>Critical Defects</th>
                  <th>Requirement Coverage</th>
                  <th>SLA Breached</th>
                </tr>
              </thead>
              <tbody>
                {report.projects.map((p) => (
                  <tr key={p.project_id}>
                    <td>{p.name}</td>
                    <td>{p.domain}</td>
                    <td>{p.total_test_cases}</td>
                    <td>{p.approved_test_cases}</td>
                    <td>{p.draft_test_cases}</td>
                    <td>{p.ready_for_review_test_cases}</td>
                    <td>{p.open_defects}</td>
                    <td>{p.critical_defects}</td>
                    <td>
                      {p.requirement_covered}/{p.requirement_total} ({p.requirement_coverage_percentage}%)
                    </td>
                    <td>{p.defect_aging.total_breached}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {report.trend && (
            <section className="mb-6">
              <h2 className="mb-2 text-base font-semibold">Period-over-Period Trend</h2>
              <table>
                <thead>
                  <tr>
                    <th></th>
                    <th>Current Period</th>
                    <th>Prior Period</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Test Cases Created</td>
                    <td>{report.trend.test_cases_created_current}</td>
                    <td>{report.trend.test_cases_created_prior}</td>
                  </tr>
                  <tr>
                    <td>Defects Opened</td>
                    <td>{report.trend.defects_opened_current}</td>
                    <td>{report.trend.defects_opened_prior}</td>
                  </tr>
                  <tr>
                    <td>Defects Closed</td>
                    <td>{report.trend.defects_closed_current}</td>
                    <td>{report.trend.defects_closed_prior}</td>
                  </tr>
                </tbody>
              </table>
            </section>
          )}

          {report.projects.map((p) => (
            <section key={p.project_id} className="mb-6">
              <h2 className="mb-2 text-base font-semibold">
                {p.name} ({p.domain})
              </h2>

              <h3 className="mb-1 text-sm font-semibold">Defect Aging by Severity</h3>
              <table className="mb-4">
                <thead>
                  <tr>
                    <th>Severity</th>
                    <th>Open</th>
                    <th>SLA Breached</th>
                  </tr>
                </thead>
                <tbody>
                  {p.defect_aging.buckets.map((b) => (
                    <tr key={b.severity}>
                      <td>{b.severity}</td>
                      <td>{b.open_count}</td>
                      <td>{b.breached_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <h3 className="mb-1 text-sm font-semibold">Test Cases</h3>
              <table className="mb-4">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Title</th>
                    <th>Status</th>
                    <th>Priority</th>
                  </tr>
                </thead>
                <tbody>
                  {p.test_cases.map((tc) => (
                    <tr key={tc.id}>
                      <td>{tc.id}</td>
                      <td>{tc.title}</td>
                      <td>
                        {STATUS_DISPLAY[tc.status as keyof typeof STATUS_DISPLAY]?.label ?? tc.status}
                      </td>
                      <td>{tc.priority}</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <h3 className="mb-1 text-sm font-semibold">Defects</h3>
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Title</th>
                    <th>Severity</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {p.defects.map((d) => (
                    <tr key={d.id}>
                      <td>{d.id}</td>
                      <td>{d.title}</td>
                      <td>{d.severity}</td>
                      <td>{d.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ))}
        </>
      )}
    </main>
  )
}
