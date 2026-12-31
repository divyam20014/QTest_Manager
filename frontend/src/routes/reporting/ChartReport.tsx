import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { listFieldOptions } from '@/api/fieldCustomization'
import { NO_DOMAIN, listProjects } from '@/api/projects'
import { aggregateExportXlsxPath, fetchAggregateReport, type GroupBy, type Metric } from '@/api/reporting'
import { listUsers } from '@/api/users'
import type { FilterChip } from '@/components/list/FilterChips'
import { ListFilterField, ListToolbar } from '@/components/list/ListToolbar'
import { ChartPanel } from '@/components/ui/ChartPanel'
import { DateRangePicker } from '@/components/ui/date-range-picker'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { ExportButton } from '@/components/ui/ExportButton'
import { Select } from '@/components/ui/select'
import { ChartSkeleton } from '@/components/ui/skeleton'
import { useCanListUsers } from '@/lib/useCanListUsers'
import { usePrefersReducedMotion } from '@/lib/useMediaQuery'
import { useProjectDomains } from '@/lib/useProjectDomains'
import { useThemePreference } from '@/lib/useThemePreference'

import { pivotAggregateRows } from './aggregate'
import { valueColor } from './palette'
import { chartTooltipStyle } from './chartStyle'

const METRICS: { value: Metric; label: string }[] = [
  { value: 'run_status', label: 'Test Run Status' },
  { value: 'priority', label: 'Test Case Priority' },
  { value: 'test_case_status', label: 'Test Case Status' },
  { value: 'defect_severity', label: 'Defect Severity' },
  { value: 'defect_status', label: 'Defect Status' },
  { value: 'defect_root_cause', label: 'Defect Root Cause' },
]

const GROUP_BYS: { value: GroupBy; label: string }[] = [
  { value: 'project', label: 'Project' },
  { value: 'domain', label: 'Domain' },
  { value: 'assignee', label: 'Assignee' },
]

const PRIORITIES = ['Low', 'Medium', 'High', 'Critical']
const TEST_CASE_STATUSES = ['draft', 'ready_for_review', 'approved', 'deprecated']

// What "Assignee" means shifts with the metric: a test-run-status or test-case
// row groups by the test case's owning project member, while a defect row
// groups by whoever the defect itself is assigned to. Disclosed in the UI so
// the grouping isn't read as one consistent "assignee" concept.
const ASSIGNEE_HINTS: Record<Metric, string> = {
  run_status: "Groups by the test case's assigned owner.",
  priority: "Groups by the test case's assigned owner.",
  test_case_status: "Groups by the test case's assigned owner.",
  defect_severity: 'Groups by the defect’s assignee.',
  defect_status: 'Groups by the defect’s assignee.',
  defect_root_cause: 'Groups by the defect’s assignee.',
}

/** The Report builder's Chart mode: a metric grouped by project, domain or assignee, as a bar, pie or line chart. */
export function ChartReport() {
  const [searchParams] = useSearchParams()
  const [metric, setMetric] = useState<Metric>('run_status')
  const [groupBy, setGroupBy] = useState<GroupBy>('project')
  const [chartType, setChartType] = useState<'bar' | 'pie' | 'line'>('bar')
  const [projectId, setProjectId] = useState(() => searchParams.get('project') ?? '')
  const [domain, setDomain] = useState('')
  const projectDomains = useProjectDomains()
  const [assigneeId, setAssigneeId] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [priority, setPriority] = useState('')
  const [status, setStatus] = useState('')
  const [theme] = useThemePreference()
  const reduceMotion = usePrefersReducedMotion()
  const isDark = theme === 'dark'

  const projectsQuery = useQuery({ queryKey: ['projects', 'all'], queryFn: () => listProjects({ page_size: 100 }) })
  const canListUsers = useCanListUsers()
  const usersQuery = useQuery({ queryKey: ['users', 'all'], queryFn: listUsers, enabled: canListUsers })
  // ADR-057: the same tenant-configured priorities the test case list and form use.
  const priorityOptionsQuery = useQuery({
    queryKey: ['field-options', 'test_case_priority'],
    queryFn: () => listFieldOptions('test_case_priority'),
  })
  const priorityFilterOptions: { code: string; label: string }[] = priorityOptionsQuery.data?.length
    ? priorityOptionsQuery.data.map((o) => ({ code: o.code, label: o.label }))
    : PRIORITIES.map((p) => ({ code: p, label: p }))

  const filters = useMemo(
    () => ({
      projectId: projectId || undefined,
      domain: domain || undefined,
      assigneeId: assigneeId || undefined,
      dateFrom: dateFrom ? new Date(dateFrom).toISOString() : undefined,
      dateTo: dateTo ? new Date(dateTo).toISOString() : undefined,
      priority: priority || undefined,
      status: status || undefined,
    }),
    [projectId, domain, assigneeId, dateFrom, dateTo, priority, status],
  )
  const aggregateQuery = useQuery({
    queryKey: ['reports', 'aggregate', metric, groupBy, filters],
    queryFn: () => fetchAggregateReport(metric, groupBy, filters),
  })

  const { data: aggregateData, valueOrder } = pivotAggregateRows(aggregateQuery.data?.rows ?? [])
  const pieData = valueOrder.map((value) => ({
    value,
    count: aggregateData.reduce((sum, row) => sum + (Number(row[value]) || 0), 0),
  }))

  function clearFilters() {
    setProjectId('')
    setDomain('')
    setAssigneeId('')
    setPriority('')
    setStatus('')
    setDateFrom('')
    setDateTo('')
  }
  const chips: FilterChip[] = [
    projectId && {
      key: 'project',
      label: 'Project',
      value: projectsQuery.data?.items.find((p) => p.id === projectId)?.name ?? 'Selected project',
    },
    domain && { key: 'domain', label: 'Domain', value: domain },
    assigneeId && {
      key: 'assignee',
      label: 'Assignee',
      value: usersQuery.data?.find((u) => u.id === assigneeId)?.name ?? 'Selected assignee',
    },
    priority && {
      key: 'priority',
      label: 'Priority',
      value: priorityFilterOptions.find((o) => o.code === priority)?.label ?? priority,
    },
    status && { key: 'status', label: 'Status', value: status.replace(/_/g, ' ') },
    (dateFrom || dateTo) && { key: 'date', label: 'Dates', value: `${dateFrom || 'any'} to ${dateTo || 'today'}` },
  ].filter((c): c is FilterChip => Boolean(c))
  function removeChip(key: string) {
    if (key === 'project') setProjectId('')
    else if (key === 'domain') setDomain('')
    else if (key === 'assignee') setAssigneeId('')
    else if (key === 'priority') setPriority('')
    else if (key === 'status') setStatus('')
    else if (key === 'date') {
      setDateFrom('')
      setDateTo('')
    }
  }

  return (
    <div className="flex flex-col gap-6">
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
            <ListFilterField label="Domain">
              <Select aria-label="Domain" value={domain} onChange={(e) => setDomain(e.target.value)}>
                <option value="">All domains</option>
                {[...projectDomains, NO_DOMAIN].map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Assignee">
              <Select aria-label="Assignee" value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)}>
                <option value="">All assignees</option>
                {usersQuery.data?.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Priority">
              <Select aria-label="Priority" value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="">All priorities</option>
                {priorityFilterOptions.map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.label}
                  </option>
                ))}
              </Select>
            </ListFilterField>
            <ListFilterField label="Status">
              <Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">All statuses</option>
                {TEST_CASE_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s.replace(/_/g, ' ')}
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

      <ChartPanel
        title="Chart report"
        bodyClassName="h-80"
        actions={
          <ExportButton
            path={aggregateExportXlsxPath(metric, groupBy, filters)}
            fallbackName={`report_${metric}.xlsx`}
            ariaLabel="aggregate report"
            disabled={aggregateData.length === 0}
          />
        }
        summary={
          aggregateData.length
            ? `${chartType} chart of ${METRICS.find((m) => m.value === metric)?.label ?? metric} grouped by ${groupBy}, ${aggregateData.length} groups.`
            : undefined
        }
        table={
          aggregateData.length
            ? {
                columns: ['Group', ...valueOrder],
                rows: aggregateData.map((row) => [
                  String(row.group_label),
                  ...valueOrder.map((v) => Number(row[v]) || 0),
                ]),
              }
            : undefined
        }
        controls={
          <>
            <div className="mb-2 flex flex-wrap gap-3">
            <Select
              aria-label="Metric"
              value={metric}
              onChange={(e) => setMetric(e.target.value as Metric)}
              className="w-52 max-md:w-full"
            >
              {METRICS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </Select>
            <Select
              aria-label="Group by"
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value as GroupBy)}
              className="w-40 max-md:w-full"
            >
              {GROUP_BYS.map((g) => (
                <option key={g.value} value={g.value}>
                  By {g.label}
                </option>
              ))}
            </Select>
            <Select
              aria-label="Chart type"
              value={chartType}
              onChange={(e) => setChartType(e.target.value as 'bar' | 'pie' | 'line')}
              className="w-32 max-md:w-full"
            >
              <option value="bar">Bar chart</option>
              <option value="pie">Pie / donut</option>
              <option value="line">Line chart</option>
            </Select>
            </div>
            {groupBy === 'assignee' && (
            <p className="mb-4 text-xs text-[var(--muted-foreground)]">{ASSIGNEE_HINTS[metric]}</p>
            )}

          </>
        }
      >
        {aggregateQuery.isLoading ? (
          <ChartSkeleton />
        ) : aggregateQuery.isError ? (
          <ErrorState onRetry={() => aggregateQuery.refetch()} />
        ) : aggregateData.length === 0 ? (
          <EmptyState title="No data for this combination" description="Try a different metric, group-by, or widen the date range." />
          ) : chartType === 'bar' ? (
            <div className="h-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart title="Bar chart of the report" desc="Bars show the selected metric for each group. The same numbers are in the data table view." data={aggregateData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                  <XAxis
                    dataKey="group_label"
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
                  {valueOrder.map((value, i) => (
                    <Bar
                      isAnimationActive={!reduceMotion}
                      key={value}
                      dataKey={value}
                      name={value}
                      stackId="agg"
                      fill={valueColor(valueOrder, i, isDark)}
                      radius={i === valueOrder.length - 1 ? [4, 4, 0, 0] : undefined}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : chartType === 'pie' ? (
            <div className="h-full">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart title="Donut chart of the report" desc="Slices show each group's share of the selected metric. The same numbers are in the data table view.">
                  <Tooltip
                    contentStyle={chartTooltipStyle}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Pie isAnimationActive={!reduceMotion} data={pieData} dataKey="count" nameKey="value" innerRadius={60} outerRadius={110} paddingAngle={2}>
                    {pieData.map((entry, i) => (
                      <Cell key={entry.value} fill={valueColor(pieData.map((d) => d.value), i, isDark)} stroke="var(--surface-raised)" />
                    ))}
                  </Pie>
                </PieChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart title="Line chart of the report" desc="One point per group for the selected metric. The same numbers are in the data table view." data={aggregateData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                  <XAxis
                    dataKey="group_label"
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
                  {valueOrder.map((value, i) => (
                    <Line
                      isAnimationActive={!reduceMotion}
                      key={value}
                      type="linear"
                      dataKey={value}
                      name={value}
                      stroke={valueColor(valueOrder, i, isDark)}
                      strokeWidth={2}
                      dot={{ r: 3 }}
                    />
                  ))}
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
      </ChartPanel>
    </div>
  )
}
