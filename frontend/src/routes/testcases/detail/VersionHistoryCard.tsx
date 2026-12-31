import { VersionDiffView } from '../VersionDiffView'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronUp } from 'lucide-react'
import {} from '@/routes/defects/DefectActionDialogs'
import { compareTestCaseVersions, type TestCaseVersion } from '@/api/testCases'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { formatDay } from '@/lib/formatWhen'

export function VersionHistoryCard({
  testCaseId,
  versions,
  usersById,
}: {
  testCaseId: string
  versions: TestCaseVersion[]
  usersById: Map<string, string>
}) {
  const [expanded, setExpanded] = useState<number | null>(null)
  const [compareFrom, setCompareFrom] = useState('')
  const [compareTo, setCompareTo] = useState('')

  const compareQuery = useQuery({
    queryKey: ['test-cases', 'compare', testCaseId, compareFrom, compareTo],
    queryFn: () => compareTestCaseVersions(testCaseId, Number(compareFrom), Number(compareTo)),
    enabled: !!compareFrom && !!compareTo && compareFrom !== compareTo,
  })

  const sorted = [...versions].sort((a, b) => b.version_number - a.version_number)

  return (
    <Card>
      <CardHeader>
        <CardTitle>Version History</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <ul className="flex flex-col gap-2 text-sm">
          {sorted.map((v) => (
            <li key={v.version_number} className="border-b border-[var(--border)] pb-2 last:border-0">
              <button
                type="button"
                className="flex w-full items-center justify-between text-left max-md:min-h-11"
                onClick={() => setExpanded(expanded === v.version_number ? null : v.version_number)}
              >
                <span className="font-medium">v{v.version_number}</span>
                {expanded === v.version_number ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}
              </button>
              <p className="text-xs text-[var(--muted-foreground)]">
                By {usersById.get(v.created_by) ?? 'Unknown'} on {formatDay(v.created_at)}
                {v.approved_at && ` · Approved ${formatDay(v.approved_at)}`}
              </p>
              {expanded === v.version_number && (
                <div className="mt-2 rounded-[var(--radius-control)] bg-[var(--muted)] p-2 text-xs">
                  <p className="font-medium">{v.title}</p>
                  {v.description && <p className="mt-1 text-[var(--muted-foreground)]">{v.description}</p>}
                  <ol className="mt-2 flex flex-col gap-1">
                    {v.steps.map((s) => (
                      <li key={s.step_number}>
                        {s.step_number}. {s.action} → {s.expected}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </li>
          ))}
        </ul>

        {versions.length > 1 && (
          <div className="border-t border-[var(--border)] pt-3">
            <Label>Compare Versions</Label>
            <div className="mt-1.5 flex items-center gap-2">
              <Select
                aria-label="Compare from version"
                value={compareFrom}
                onChange={(e) => setCompareFrom(e.target.value)}
                className="w-24"
              >
                <option value="">From…</option>
                {versions.map((v) => (
                  <option key={v.version_number} value={v.version_number}>
                    v{v.version_number}
                  </option>
                ))}
              </Select>
              <span className="text-xs text-[var(--muted-foreground)]">to</span>
              <Select
                aria-label="Compare to version"
                value={compareTo}
                onChange={(e) => setCompareTo(e.target.value)}
                className="w-24"
              >
                <option value="">To…</option>
                {versions.map((v) => (
                  <option key={v.version_number} value={v.version_number}>
                    v{v.version_number}
                  </option>
                ))}
              </Select>
            </div>

            {compareQuery.data && <VersionDiffView compare={compareQuery.data} />}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
