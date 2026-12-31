import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { listTestCases } from '@/api/testCases'
import { createTestSuite, deleteTestSuite, listTestSuites } from '@/api/testSuites'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { PageHeader } from '@/components/ui/PageHeader'
import { useConfirm } from '@/components/ui/useConfirm'
import { useToast } from '@/lib/toast'
import { useQuickAction } from '@/lib/useQuickAction'
import { NewTestRunDialog } from '@/routes/execution/NewTestRunDialog'

import { CreateFromListDialog } from './CreateFromListDialog'

const ABOUT = 'Reusable selections of test cases, to start a test run from.'

// Pass 5 item 3: a reusable, flat, cross-module selection of test cases --
// distinct from TestModule (where a case structurally lives). Meant to be
// repeatedly imported wholesale into new Test Runs.
export function TestSuitesCard({
  projectId,
  canManage,
  page = false,
}: {
  projectId: string
  canManage: boolean
  /** The card is the whole page (single-sidebar layout): the title and the create button go in the page header. */
  page?: boolean
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const [creating, setCreating] = useState(false)
  useQuickAction('new-suite', canManage, () => setCreating(true))

  const suitesQuery = useQuery({
    queryKey: ['test-suites', projectId],
    queryFn: () => listTestSuites(projectId),
  })
  const casesQuery = useQuery({
    queryKey: ['test-cases-for-suite', projectId],
    // Only the dialog needs them.
    enabled: creating,
    // The API caps page_size at 100, so walk the pages until every case is
    // loaded (the suite picker needs the full list).
    queryFn: async () => {
      const first = await listTestCases(projectId, { page: 1, page_size: 100 })
      const items = [...first.items]
      for (let page = 2; items.length < first.total && page <= 50; page += 1) {
        const next = await listTestCases(projectId, { page, page_size: 100 })
        if (next.items.length === 0) break
        items.push(...next.items)
      }
      return { ...first, items }
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteTestSuite(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-suites', projectId] })
      showToast('success', 'Test suite deleted')
    },
    onError: () => showToast('error', 'Could not delete that test suite'),
  })
  // "Create Run" opens the New Test Run form prefilled from the suite (name, cases), so the run can be named
  // and given an environment, build and due date before it exists.
  const [runSuite, setRunSuite] = useState<{ id: string; name: string; caseCount: number } | null>(null)

  const createButton = canManage && (
    <Button size={page ? 'default' : 'sm'} variant={page ? 'default' : 'outline'} className="shrink-0" onClick={() => setCreating(true)}>
      New Suite
    </Button>
  )
  const body = (
    <>
      {confirmDialog}
      <CreateFromListDialog
        open={creating}
        title="New test suite"
        description="A suite keeps a selection of test cases, from any module, so you can start runs from it again and again."
        nameLabel="Suite name"
        namePlaceholder="e.g. Regression - critical path"
        noun="test cases"
        choices={casesQuery.data?.items.map((c) => ({ id: c.id, label: c.title, detail: c.display_id }))}
        loadError={casesQuery.error}
        onRetry={() => void casesQuery.refetch()}
        submitLabel="Create suite"
        onCreate={async (name, ids) => {
          await createTestSuite(projectId, { name, test_case_ids: ids })
          void queryClient.invalidateQueries({ queryKey: ['test-suites', projectId] })
          showToast('success', 'Test suite created')
        }}
        onClose={() => setCreating(false)}
      />
      {runSuite && (
        <NewTestRunDialog key={runSuite.id} projectId={projectId} open suite={runSuite} onClose={() => setRunSuite(null)} />
      )}
      <ul className="flex flex-col gap-1.5">
        {(suitesQuery.data ?? []).length === 0 && (
          <li className="text-[var(--muted-foreground)]">No test suites yet.</li>
        )}
        {suitesQuery.data?.map((suite) => (
          <li key={suite.id} className="flex items-center justify-between gap-2">
            <span>
              {suite.name}{' '}
              <span className="text-xs text-[var(--muted-foreground)]">
                ({suite.test_case_ids.length} cases)
              </span>
            </span>
            <div className="flex gap-1">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setRunSuite({ id: suite.id, name: suite.name, caseCount: suite.test_case_ids.length })}
                disabled={suite.test_case_ids.length === 0}
              >
                Create Run
              </Button>
              {canManage && (
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={deleteMutation.isPending}
                  onClick={() =>
                    ask({
                      title: `Delete suite “${suite.name}”?`,
                      description:
                        'Only the suite (the saved selection) is deleted. The test cases in it, and runs already created from it, are not affected.',
                      confirmLabel: 'Delete suite',
                      run: () => deleteMutation.mutateAsync(suite.id),
                    })
                  }
                >
                  Delete
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </>
  )

  if (page) {
    return (
      <>
        <PageHeader title="Test Suites" description={ABOUT} actions={createButton} />
        <Card className="max-w-3xl">
          <CardContent className="flex flex-col gap-3 pt-4 text-sm">{body}</CardContent>
        </Card>
      </>
    )
  }
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div>
          <CardTitle>Test Suites</CardTitle>
          <p className="text-xs text-[var(--muted-foreground)]">{ABOUT}</p>
        </div>
        {createButton}
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">{body}</CardContent>
    </Card>
  )
}
