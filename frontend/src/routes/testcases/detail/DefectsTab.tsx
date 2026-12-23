import { ResponsiveTable } from '@/components/table/ResponsiveTable'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Unlink } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError } from '@/api/client'
import { linkTestCase, listDefectsOfTestCase, unlinkTestCase } from '@/api/defects'
import { DefectStatusBadge } from '@/routes/defects/DefectStatusBadge'
import { DefectPicker } from '@/routes/defects/pickers'
import {} from '@/routes/defects/DefectActionDialogs'
import { useDefectPermissions } from '@/lib/useDefectPermissions'
import { IconButton } from '@/components/ui/icon-button'
import { type TestCase } from '@/api/testCases'
import { LoadingBlock } from '@/components/ui/skeleton'
import { Button } from '@/components/ui/button'
import { useConfirm } from '@/components/ui/useConfirm'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { useToast } from '@/lib/toast'
import { defectPath } from '@/lib/entityRoutes'
import { defectNewPath } from '@/lib/entityRoutes'

/**
 * The Defects tab (ADR-118 / ADR-119): every defect linked to this case through either link model, from
 * the same source the defect's own Linked Test Cases tab reads. Defects can be reported from here (the
 * form opens with this case already linked), linked from the project's defects, or unlinked.
 */
export function DefectsTab({ testCase }: { testCase: TestCase }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const { show: showToast } = useToast()
  const { ask, dialog } = useConfirm()
  const perms = useDefectPermissions()
  const query = useQuery({
    queryKey: ['defects', 'of-test-case', testCase.id],
    queryFn: () => listDefectsOfTestCase(testCase.id),
  })
  const defects = query.data ?? []
  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ['defects'] })
    void queryClient.invalidateQueries({ queryKey: ['test-cases'] })
  }
  const link = useMutation({
    mutationFn: (defectId: string) => linkTestCase(defectId, testCase.id),
    onSuccess: () => {
      refresh()
      showToast('success', 'Defect linked')
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not link the defect'),
  })
  const unlink = useMutation({
    mutationFn: (defectId: string) => unlinkTestCase(defectId, testCase.id),
    onSuccess: () => {
      refresh()
      showToast('success', 'Defect unlinked')
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not unlink the defect'),
  })
  const busy = link.isPending || unlink.isPending

  return (
    <Card>
      <CardHeader>
        <CardTitle>Defects {defects.length > 0 && `(${defects.length})`}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-xs text-[var(--muted-foreground)]">
          The defects found by this test case or linked to it. The same links show on each defect's Linked Test Cases
          tab.
        </p>
        <div className="flex flex-wrap items-end gap-3">
          {perms.canEdit && (
            <div className="min-w-[16rem] max-w-xl flex-1">
              <DefectPicker
                id="case-link-defect"
                projectId={testCase.project_id}
                excludeIds={defects.map((d) => d.id)}
                label="Link an existing defect"
                disabled={busy}
                onPick={(item) => link.mutate(item.id)}
              />
            </div>
          )}
          {perms.canCreate && (
            <Button
              variant="outline"
              onClick={() =>
                navigate(defectNewPath(testCase.project_id), {
                  state: {
                    prefill: {
                      project_id: testCase.project_id,
                      test_case_ids: [testCase.id],
                      module_id: testCase.module_id ?? '',
                    },
                    caseInfo: [{ id: testCase.id, display_id: testCase.display_id, title: testCase.title }],
                  },
                })
              }
            >
              Report defect
            </Button>
          )}
        </div>
        {query.isLoading ? (
          <LoadingBlock label="Loading defects…" />
        ) : defects.length === 0 ? (
          <p className="text-sm text-[var(--muted-foreground)]">No defects linked to this test case.</p>
        ) : (
          <ResponsiveTable
            label="Linked defects"
            rows={defects}
            rowKey={(d) => d.id}
            columns={[
              {
                key: 'c0',
                header: 'Defect ID',
                tdClassName: 'whitespace-nowrap',
                cell: (d) => (
                  <>
                    <Link
                      to={defectPath(testCase.project_id, d.id)}
                      className="font-mono text-xs underline-offset-2 hover:underline"
                    >
                      {d.display_id ?? d.id.slice(0, 8)}
                    </Link>
                  </>
                ),
              },
              { key: 'c1', header: 'Title', card: 'title', cell: (d) => d.title },
              {
                key: 'c2',
                header: 'Status',
                cell: (d) => (
                  <>
                    <DefectStatusBadge status={d.status} />
                  </>
                ),
              },
              { key: 'c3', header: 'Severity', cell: (d) => d.severity },
              { key: 'c4', header: 'Priority', cell: (d) => d.priority },
              { key: 'c5', header: 'Assignee', cell: (d) => d.assigned_to_name ?? 'Unassigned' },
            ]}
            rowActions={(d) => (
              <>
                {perms.canEdit && (
                  <IconButton
                    aria-label={`Unlink ${d.display_id ?? d.title}`}
                    disabled={busy}
                    onClick={() =>
                      ask({
                        title: `Unlink ${d.display_id ?? 'this defect'}?`,
                        description:
                          'The defect and this test case stay as they are; only the link between them is removed.',
                        confirmLabel: 'Unlink defect',
                        run: () => unlink.mutateAsync(d.id),
                      })
                    }
                  >
                    <Unlink aria-hidden="true" />
                  </IconButton>
                )}
              </>
            )}
          />
        )}
      </CardContent>
      {dialog}
    </Card>
  )
}
