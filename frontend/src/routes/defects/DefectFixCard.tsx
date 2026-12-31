import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { updateDefect, type Defect } from '@/api/defects'
import { listBuilds, listReleases } from '@/api/testAssets'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Combobox } from '@/components/ui/combobox'
import { FormError, FormField } from '@/components/ui/form-field'
import { storeDefect } from '@/lib/storeDefect'
import { useToast } from '@/lib/toast'

const NONE = { value: '', label: 'None' }

/**
 * ADR-156: the release a fix is planned for, the build that has it and the release it shipped in.
 * Shown to everyone; changed by whoever may edit the defect.
 */
export function DefectFixCard({ defect, canEdit }: { defect: Defect; canEdit: boolean }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [editing, setEditing] = useState(false)
  const [target, setTarget] = useState(defect.target_release_id ?? '')
  const [build, setBuild] = useState(defect.fixed_in_build_id ?? '')
  const [released, setReleased] = useState(defect.fixed_in_release_id ?? '')
  const builds = useQuery({ queryKey: ['builds', defect.project_id], queryFn: () => listBuilds(defect.project_id), enabled: editing })
  const releases = useQuery({ queryKey: ['releases', defect.project_id], queryFn: () => listReleases(defect.project_id), enabled: editing })

  const save = useMutation({
    mutationFn: () =>
      updateDefect(defect.id, {
        target_release_id: target || null,
        fixed_in_build_id: build || null,
        fixed_in_release_id: released || null,
        expected_version: defect.row_version,
      }),
    onSuccess: (updated) => {
      storeDefect(queryClient, updated)
      void queryClient.invalidateQueries({ queryKey: ['defects'] })
      setEditing(false)
      showToast('success', 'Release and build saved')
    },
  })
  const error = save.error instanceof ApiError ? save.error : null
  const dash = 'Not recorded'
  const releaseOptions = [NONE, ...(releases.data ?? []).map((r) => ({ value: r.id, label: r.name }))]

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>Fix, release and build</CardTitle>
        {canEdit && !editing && (
          <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
            Edit
          </Button>
        )}
      </CardHeader>
      <CardContent className="text-sm">
        {!editing ? (
          <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-3">
            <div>
              <dt className="text-xs text-[var(--muted-foreground)]">Target release</dt>
              <dd>{defect.target_release_name ?? dash}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--muted-foreground)]">Fixed in build</dt>
              <dd>{defect.fixed_in_build_name ?? dash}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--muted-foreground)]">Fixed in release</dt>
              <dd>{defect.fixed_in_release_name ?? dash}</dd>
            </div>
          </dl>
        ) : (
          <form
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault()
              save.mutate()
            }}
          >
            <div className="grid gap-3 sm:grid-cols-3">
              <FormField id="defect-target-release" label="Target release" error={error?.fields?.target_release_id}>
                {(f) => (
                  <Combobox id={f.id} aria-label="Target release" searchable value={target} onChange={setTarget} placeholder="None" options={releaseOptions} />
                )}
              </FormField>
              <FormField id="defect-fixed-build" label="Fixed in build" error={error?.fields?.fixed_in_build_id}>
                {(f) => (
                  <Combobox
                    id={f.id}
                    aria-label="Fixed in build"
                    searchable
                    value={build}
                    onChange={setBuild}
                    placeholder="None"
                    options={[NONE, ...(builds.data ?? []).map((b) => ({ value: b.id, label: b.name }))]}
                  />
                )}
              </FormField>
              <FormField id="defect-fixed-release" label="Fixed in release" error={error?.fields?.fixed_in_release_id}>
                {(f) => (
                  <Combobox id={f.id} aria-label="Fixed in release" searchable value={released} onChange={setReleased} placeholder="None" options={releaseOptions} />
                )}
              </FormField>
            </div>
            <FormError>{error && !error.fields ? error.message : null}</FormError>
            <div className="flex gap-2">
              <Button type="submit" size="sm" loading={save.isPending}>
                Save
              </Button>
              <Button type="button" variant="outline" size="sm" onClick={() => setEditing(false)}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  )
}
