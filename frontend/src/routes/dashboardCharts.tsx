import { useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { fillDays } from '@/lib/trendDays'
import { chartTooltipStyle, longDay, shortDay } from '@/routes/dashboardFormat'

// The Recharts-backed pieces of the Dashboard live here so the heavy chart
// library is a separate, lazily loaded chunk: the headline gauge, KPI tiles and
// activity list render first, and the charts stream in below them.

export interface StatusSlice {
  key: string
  status: string
  count: number
  color: string
}

export interface TrendPoint {
  date: string
  pass_count: number
  fail_count: number
}

export function StatusDonutChart({ data, reduceMotion }: { data: StatusSlice[]; reduceMotion: boolean }) {
  const [activePieIndex, setActivePieIndex] = useState<number | null>(null)
  const statusPieData = data
  return (
    <ResponsiveContainer width="100%" height="100%">
      <PieChart title="Test cases by status" desc="Slices show the share of test cases in each status. The same numbers are in the data table view.">
        <Tooltip
          contentStyle={chartTooltipStyle}
          formatter={(value, name) => [`${value} test case${value === 1 ? '' : 's'}`, name]}
        />
        <Pie
          data={statusPieData}
          dataKey="count"
          nameKey="status"
          innerRadius="58%"
          outerRadius="92%"
          paddingAngle={2}
          cornerRadius={3}
          stroke="var(--surface)"
          strokeWidth={2}
          isAnimationActive={!reduceMotion}
          animationDuration={500}
          onMouseEnter={(_, i) => setActivePieIndex(i)}
          onMouseLeave={() => setActivePieIndex(null)}
        >
          {statusPieData.map((entry, i) => (
            <Cell
              key={entry.key}
              fill={entry.color}
              stroke={activePieIndex === i ? 'var(--foreground)' : 'var(--surface)'}
            />
          ))}
        </Pie>
      </PieChart>
    </ResponsiveContainer>
  )
}

/**
 * Test steps per day, as bars: each day is its own count, so a day without runs is a gap. (A line
 * through those days fell to zero and climbed back, which read as testing collapsing.)
 */
export function TrendBarChart({
  points,
  passColor,
  failColor,
  reduceMotion,
}: {
  points: TrendPoint[]
  passColor: string
  failColor: string
  reduceMotion: boolean
}) {
  const trendPoints = fillDays(points, { pass_count: 0, fail_count: 0 })
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart title="Execution trend" desc="Passed and failed test steps per day. The same numbers are in the data table view." data={trendPoints} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
        <XAxis
          dataKey="date"
          minTickGap={32}
          tickFormatter={shortDay}
          tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
          axisLine={{ stroke: 'var(--chart-axis-line)' }}
          tickLine={false}
        />
        <YAxis
          allowDecimals={false}
          tick={{ fontSize: 12, fill: 'var(--chart-axis-text)' }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip
          contentStyle={chartTooltipStyle}
          labelFormatter={(label) => longDay(String(label))}
          cursor={{ fill: 'var(--chart-grid)', opacity: 0.5 }}
        />
        <Bar
          stackId="steps"
          dataKey="pass_count"
          name="Pass"
          fill={passColor}
          maxBarSize={28}
          isAnimationActive={!reduceMotion}
          animationDuration={500}
        />
        <Bar
          stackId="steps"
          dataKey="fail_count"
          name="Fail"
          fill={failColor}
          maxBarSize={28}
          isAnimationActive={!reduceMotion}
          animationDuration={500}
        />
      </BarChart>
    </ResponsiveContainer>
  )
}
