import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import {
  fetchDefectAgingSummary,
  fetchDefectTrend,
  fetchDomainDistribution,
  fetchExecutionTrend,
  complianceExportCsvPath,
  complianceExportPdfPath,
  complianceExportXlsxPath,
} from '@/api/reporting'
import { listProjects } from '@/api/projects'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ChartPanel } from '@/components/ui/ChartPanel'
import { PageHeader } from '@/components/ui/PageHeader'
import { ReportTabs } from './ReportTabs'
import { parseReportView } from './reportViews'
import { ListFilterField, ListToolbar } from '@/components/list/ListToolbar'
import type { FilterChip } from '@/components/list/FilterChips'
import { DateRangePicker } from '@/components/ui/date-range-picker'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { Select } from '@/components/ui/select'
import { chartTooltipStyle } from './chartStyle'
import { ChartSkeleton } from '@/components/ui/skeleton'
import { useAuth } from '@/lib/auth'
import { hasPermission } from '@/api/auth'
import { fillDays } from '@/lib/trendDays'
import { cn } from '@/lib/utils'
import { usePrefersReducedMotion } from '@/lib/useMediaQuery'
import { useThemePreference } from '@/lib/useThemePreference'
import { categoricalColor, CATEGORICAL_DARK, SEQUENTIAL_BLUE_LIGHT } from './palette'
import { ExportMenu } from '@/components/ui/ExportMenu'
import { DefectLeakageCard } from './DefectLeakageCard'
import { QAManagerIntelligenceCard } from './QAManagerIntelligenceCard'
import { QualityMetricsCard } from './QualityMetricsCard'

export function Reporting() {
  const [searchParams] = useSearchParams()
  // The Aggregate view is now the Report builder's Chart mode; old links keep working.
  if (searchParams.get('view') === 'aggregate') {
    const project = searchParams.get('project')
    const query = new URLSearchParams({ mode: 'chart', ...(project && { project }) })
    return <Navigate to={`/reporting/builder?${query}`} replace />
  }
  return <ReportingViews />
}

function ReportingViews() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  // The app's own light/dark toggle, not the OS setting: with the toggle on
  // dark and the OS on light the charts used to draw the light palette on a
  // dark card.
  const [theme] = useThemePreference()
  const reduceMotion = usePrefersReducedMotion()
  const isDark = theme === 'dark'

  // Pass 4 (ADR-065): a deep link from Project Detail's "Release Readiness"
  // button (`?project=<id>`) should actually pre-select this project, not
  // just land on the page and make the user pick it again from the
  // dropdown -- the same one-directional-read pattern used elsewhere
  // (Pass C follow-up's ProjectsList/TestRunsOverview fix).
  // The address is the only copy of the choice, so the project switchers and this filter always agree.
  const [searchParams, setSearchParams] = useSearchParams()
  const projectId = searchParams.get('project') ?? ''
  const setProjectId = (id: string) =>
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (id) next.set('project', id)
        else next.delete('project')
        return next
      },
      { replace: true },
    )
  // ADR-191: the open view; a query is made only for the view that shows its data.
  const view = parseReportView(searchParams.get('view'))

  const projectsQuery = useQuery({ queryKey: ['projects', 'all'], queryFn: () => listProjects({ page_size: 100 }) })
  const domainQuery = useQuery({
    queryKey: ['dashboard', 'domain-distribution'],
    queryFn: fetchDomainDistribution,
    // It compares projects, so it has nothing to say about one: with a project chosen it is not shown.
    enabled: view === 'execution' && !projectId,
  })
  const trendQuery = useQuery({
    queryKey: ['reports', 'execution-trend', projectId],
    queryFn: () => fetchExecutionTrend(30, projectId || undefined),
    enabled: view === 'execution',
  })
  const defectTrendQuery = useQuery({
    queryKey: ['reports', 'defect-trend', projectId],
    queryFn: () => fetchDefectTrend(30, projectId || undefined),
    enabled: view === 'defects',
  })
  const defectAgingQuery = useQuery({
    queryKey: ['reports', 'defect-aging', projectId],
    queryFn: () => fetchDefectAgingSummary(projectId || undefined),
    enabled: view === 'defects',
  })
  // The compliance exports are all gated by report.compliance_export at the API.
  const canExport = hasPermission(user, 'report.compliance_export')
  const exportPeriod = {
    periodFrom: dateFrom ? new Date(dateFrom).toISOString() : undefined,
    periodTo: dateTo ? new Date(dateTo).toISOString() : undefined,
  }

  function clearFilters() {
    setProjectId('')
    setDateFrom('')
    setDateTo('')
  }
  const chips: FilterChip[] = [
    projectId && {
      key: 'project',
      label: 'Project',
      value: projectsQuery.data?.items.find((p) => p.id === projectId)?.name ?? 'Selected project',
    },
    (dateFrom || dateTo) && { key: 'date', label: 'Dates', value: `${dateFrom || 'any'} to ${dateTo || 'today'}` },
  ].filter((c): c is FilterChip => Boolean(c))
  function removeChip(key: string) {
    if (key === 'project') setProjectId('')
    else if (key === 'date') {
      setDateFrom('')
      setDateTo('')
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <ReportTabs />
      <PageHeader
        title="Reports"
        description="Release readiness, defect and execution analytics."
        actions={
          canExport && (
            <ExportMenu
              menuLabel="Export compliance report"
              items={[
                { label: 'PDF', path: complianceExportPdfPath(exportPeriod), fallbackName: 'compliance_report.pdf' },
                { label: 'CSV', path: complianceExportCsvPath(exportPeriod), fallbackName: 'compliance_export.csv' },
                { label: 'Excel', path: complianceExportXlsxPath(exportPeriod), fallbackName: 'compliance_summary.xlsx' },
                { label: 'Print', onSelect: () => navigate('/reporting/print') },
              ]}
            />
          )
        }
      />

      <ListToolbar
        activeCount={chips.length}
        onClearFilters={clearFilters}
        chips={chips}
        onRemoveChip={removeChip}
        filters={
          <>
            <ListFilterField label="Project">
              <Select aria-label="Project" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
                <option value="">All projects</option>
                {projectsQuery.data?.items.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Date range">
              <DateRangePicker
                idPrefix="reporting-date"
                fromValue={dateFrom}
                toValue={dateTo}
                onChange={(from, to) => {
                  setDateFrom(from)
                  setDateTo(to)
                }}
              />
            </ListFilterField>
          </>
        }
      />

      {view === 'execution' && (
        <div className={cn('grid grid-cols-1 gap-6 [&>*]:min-w-0', !projectId && 'lg:grid-cols-2')}>
      {!projectId && (
      <ChartPanel
        title="Project &amp; Test Case Distribution by Domain"
        bodyClassName="h-72"
        summary={
          domainQuery.data?.length
            ? `Bar chart of projects per domain: ${domainQuery.data.map((d) => `${d.domain} ${d.project_count}`).join(', ')}.`
            : undefined
        }
        table={
          domainQuery.data?.length
            ? {
                columns: ['Domain', 'Projects', 'Test cases', 'Approved %', 'Open defects', 'Step pass rate %'],
                rows: domainQuery.data.map((d) => [
                  d.domain,
                  d.project_count,
                  d.test_case_count,
                  Math.round(d.approved_percentage),
                  d.open_defect_count,
                  Math.round(d.pass_percentage),
                ]),
              }
            : undefined
        }
        footer={
          domainQuery.data?.length ? (
            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-2 2xl:grid-cols-3">
              {domainQuery.data.map((d) => (
                <div key={d.domain} className="rounded-[var(--radius-control)] border border-[var(--border)] p-3 text-sm">
                  <p className="font-medium">{d.domain}</p>
                  <p className="text-xs text-[var(--muted-foreground)]">
                    {d.test_case_count} test cases · {Math.round(d.approved_percentage)}% approved
                  </p>
                  <p className="text-xs text-[var(--muted-foreground)]">
                    {d.open_defect_count} open defects · {Math.round(d.pass_percentage)}% step pass rate
                  </p>
                </div>
              ))}
            </div>
          ) : undefined
        }
      >
        {domainQuery.isLoading ? (
          <ChartSkeleton />
        ) : domainQuery.isError ? (
          <ErrorState onRetry={() => domainQuery.refetch()} />
        ) : (domainQuery.data ?? []).length === 0 ? (
          <EmptyState title="No domain data yet" description="Create a project with a domain to see this breakdown." />
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart title="Test cases by domain" desc="Bars show test case counts per domain. The same numbers are in the data table view." data={domainQuery.data ?? []} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
              <XAxis
                dataKey="domain"
                tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
                axisLine={{ stroke: 'var(--chart-axis-line)' }}
                tickLine={false}
              />
              <YAxis
                allowDecimals={false}
                tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
                axisLine={false}
                tickLine={false}
                width={28}
              />
              <Tooltip contentStyle={chartTooltipStyle} />
              <Bar
                isAnimationActive={!reduceMotion}
                dataKey="project_count"
                name="Projects"
                fill={isDark ? CATEGORICAL_DARK[0] : SEQUENTIAL_BLUE_LIGHT}
                radius={[4, 4, 0, 0]}
                maxBarSize={48}
              />
            </BarChart>
          </ResponsiveContainer>
        )}
      </ChartPanel>
      )}

      <ChartPanel
        title="Execution Trends (last 30 days)"
        bodyClassName="h-72 overflow-y-auto"
        summary={trendQuery.data?.points.length ? `Bar chart of test step results over the last 30 days: ${trendQuery.data.points.reduce((a, p) => a + p.pass_count, 0)} passed, ${trendQuery.data.points.reduce((a, p) => a + p.fail_count, 0)} failed.` : undefined}
        table={trendQuery.data?.points.length ? { columns: ['Date', 'Pass', 'Fail', 'N/A'], rows: trendQuery.data.points.map((p) => [p.date, p.pass_count, p.fail_count, p.ignore_count]) } : undefined}
      >
          {trendQuery.isLoading ? (
            <ChartSkeleton />
          ) : trendQuery.isError ? (
            <ErrorState onRetry={() => trendQuery.refetch()} />
          ) : (trendQuery.data?.points.length ?? 0) === 0 ? (
            <EmptyState title="No execution activity in this period" description="Try widening the date range, or run a test to generate data." />
          ) : (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart title="Execution trend" desc="Passed, failed and N/A test results per day. The same numbers are in the data table view." data={fillDays(trendQuery.data?.points ?? [], { pass_count: 0, fail_count: 0, ignore_count: 0 })} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                  <XAxis
                    dataKey="date"
                    tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
                    axisLine={{ stroke: 'var(--chart-axis-line)' }}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
                    axisLine={false}
                    tickLine={false}
                    width={28}
                  />
                  <Tooltip
                    contentStyle={chartTooltipStyle}
                    cursor={{ fill: 'var(--chart-grid)', opacity: 0.5 }}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Bar isAnimationActive={!reduceMotion} stackId="results" dataKey="pass_count" name="Pass" fill={categoricalColor(2, isDark)} maxBarSize={28} />
                  <Bar isAnimationActive={!reduceMotion} stackId="results" dataKey="fail_count" name="Fail" fill={categoricalColor(7, isDark)} maxBarSize={28} />
                  <Bar isAnimationActive={!reduceMotion} stackId="results" dataKey="ignore_count" name="N/A" fill={categoricalColor(3, isDark)} maxBarSize={28} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
      </ChartPanel>

        </div>
      )}
      {view === 'defects' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2 [&>*]:min-w-0">
      <ChartPanel
        title="Defect Trend (last 30 days)"
        bodyClassName="h-72 overflow-y-auto"
        summary={defectTrendQuery.data?.points.length ? `Line chart of defects over the last 30 days: ${defectTrendQuery.data.points.reduce((a, p) => a + p.opened_count, 0)} opened, ${defectTrendQuery.data.points.reduce((a, p) => a + p.closed_count, 0)} closed.` : undefined}
        table={defectTrendQuery.data?.points.length ? { columns: ['Date', 'Opened', 'Closed'], rows: defectTrendQuery.data.points.map((p) => [p.date, p.opened_count, p.closed_count]) } : undefined}
      >
          {defectTrendQuery.isLoading ? (
            <ChartSkeleton />
          ) : defectTrendQuery.isError ? (
            <ErrorState onRetry={() => defectTrendQuery.refetch()} />
          ) : (defectTrendQuery.data?.points.length ?? 0) === 0 ? (
            <EmptyState title="No defect activity in this period" description="Try widening the date range, or report a defect to generate data." />
          ) : (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart title="Defect trend" desc="Defects opened and closed per day. The same numbers are in the data table view." data={fillDays(defectTrendQuery.data?.points ?? [], { opened_count: 0, closed_count: 0 })} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                  <XAxis
                    dataKey="date"
                    tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
                    axisLine={{ stroke: 'var(--chart-axis-line)' }}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
                    axisLine={false}
                    tickLine={false}
                    width={28}
                  />
                  <Tooltip
                    contentStyle={chartTooltipStyle}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Line isAnimationActive={!reduceMotion} type="linear" dataKey="opened_count" name="Opened" stroke={categoricalColor(7, isDark)} strokeWidth={2} dot={false} />
                  <Line isAnimationActive={!reduceMotion} type="linear" dataKey="closed_count" name="Closed" stroke={categoricalColor(2, isDark)} strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
      </ChartPanel>

      <Card>
        <CardHeader>
          <CardTitle>Defect Aging &amp; SLA</CardTitle>
        </CardHeader>
        <CardContent>
          {defectAgingQuery.isLoading ? (
            <div className="flex flex-col gap-2">
              <div className="h-4 w-40 animate-pulse rounded-[var(--radius-control)] bg-[var(--muted)]" />
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {Array.from({ length: 4 }).map((_, i) => (
                  <div key={i} className="h-16 animate-pulse rounded-[var(--radius-control)] bg-[var(--muted)]" />
                ))}
              </div>
            </div>
          ) : defectAgingQuery.isError ? (
            <ErrorState onRetry={() => defectAgingQuery.refetch()} />
          ) : !defectAgingQuery.data || defectAgingQuery.data.total_open === 0 ? (
            <EmptyState title="No open defects right now" description="Everything reported so far has been resolved." />
          ) : (
            <>
              <p className="mb-3 text-sm">
                {defectAgingQuery.data.total_open} open ·{' '}
                <span className={defectAgingQuery.data.total_breached > 0 ? 'text-[var(--destructive)]' : ''}>
                  {defectAgingQuery.data.total_breached} breaching SLA
                </span>
              </p>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {defectAgingQuery.data.buckets
                  .filter((b) => b.open_count > 0)
                  .map((b) => (
                    <div key={b.severity} className="rounded-[var(--radius-control)] border border-[var(--border)] p-3 text-sm">
                      <p className="font-medium">{b.severity}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {b.open_count} open ·{' '}
                        {b.breached_count > 0 ? (
                          <span className="text-[var(--destructive)]">{b.breached_count} breached</span>
                        ) : (
                          '0 breached'
                        )}
                      </p>
                    </div>
                  ))}
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <div className="lg:col-span-2">
        <DefectLeakageCard projectId={projectId || undefined} />
      </div>

        </div>
      )}
      {view === 'quality' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2 [&>*]:min-w-0">
      <div className="lg:col-span-2">
        <QualityMetricsCard projectId={projectId || undefined} />
      </div>

      {projectId ? (
        <div className="lg:col-span-2">
          <QAManagerIntelligenceCard projectId={projectId} />
        </div>
      ) : (
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>QA Manager Intelligence</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-[var(--muted-foreground)]">
              Select a project above to see release readiness, workload, and flaky-test trends.
            </p>
          </CardContent>
        </Card>
      )}

        </div>
      )}
    </div>
  )
}
