import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { createEnvironment, deleteEnvironment, listEnvironments } from '@/api/testAssets'
import { ErrorState } from '@/components/ui/empty-state'
import { LoadingBlock } from '@/components/ui/skeleton'
import { Button } from '@/components/ui/button'
import { useConfirm } from '@/components/ui/useConfirm'
import { PageHeader } from '@/components/ui/PageHeader'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { useToast } from '@/lib/toast'
import { FormError, FormField } from '@/components/ui/form-field'

// Tier 2 (PV-8.1): tenant-wide Environments (Staging/Production/etc.),
// shared across projects -- distinct from project-scoped Builds/Releases,
// which are managed on each project's own detail page.
export function Environments() {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const environmentsQuery = useQuery({ queryKey: ['environments'], queryFn: listEnvironments })

  const createMutation = useMutation({
    mutationFn: () => createEnvironment({ name, description: description || undefined }),
    onSuccess: () => {
      setName('')
      setDescription('')
      queryClient.invalidateQueries({ queryKey: ['environments'] })
      showToast('success', 'Environment added')
    },
    // No onError toast -- `createError` below already renders this inline.
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteEnvironment(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['environments'] })
      showToast('success', 'Environment removed')
    },
    onError: () => showToast('error', 'Could not remove that environment'),
  })

  const createError = createMutation.error instanceof ApiError ? createMutation.error.message : null

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Environments" description="The environments your test runs can target." />
      {confirmDialog}
      <Card>
        <CardHeader>
          <CardTitle>Test Environments</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <ul className="flex flex-col gap-2 text-sm">
            {environmentsQuery.isError ? (
              <ErrorState error={environmentsQuery.error} onRetry={() => environmentsQuery.refetch()} />
            ) : environmentsQuery.isLoading ? (
              <LoadingBlock label="Loading environments" />
            ) : (environmentsQuery.data ?? []).length === 0 && (
              <li className="text-[var(--muted-foreground)]">No environments defined yet.</li>
            )}
            {environmentsQuery.data?.map((env) => (
              <li
                key={env.id}
                className="flex items-center justify-between border-b border-[var(--border)] pb-2 last:border-0"
              >
                <div>
                  <p className="font-medium">{env.name}</p>
                  {env.description && (
                    <p className="text-xs text-[var(--muted-foreground)]">{env.description}</p>
                  )}
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() =>
                    ask({
                      title: `Remove environment “${env.name}”?`,
                      description:
                        'Test runs that already used this environment keep their history, but it can no longer be chosen for new runs.',
                      confirmLabel: 'Remove environment',
                      run: () => deleteMutation.mutateAsync(env.id),
                    })
                  }
                  disabled={deleteMutation.isPending}
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>

          <form
            className="flex flex-col gap-3 border-t border-[var(--border)] pt-4 sm:flex-row sm:items-end"
            onSubmit={(e) => {
              e.preventDefault()
              createMutation.mutate()
            }}
          >
            <FormField id="env-name" label="Name" required className="flex-1">
              {(field) => (
                <Input {...field} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Staging" />
              )}
            </FormField>
            <FormField id="env-description" label="Description" className="flex-1">
              {(field) => (
                <Input
                  {...field}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Optional"
                />
              )}
            </FormField>
            <Button type="submit" size="sm" disabled={!name || createMutation.isPending}>
              Add Environment
            </Button>
          </form>
          <FormError>{createError}</FormError>
        </CardContent>
      </Card>
    </div>
  )
}
